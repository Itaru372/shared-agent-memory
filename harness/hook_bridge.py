#!/usr/bin/env python3
"""Lifecycle Hook Bridge for Antigravity, Codex, Devin, Claude Code, and other MCP agents.

Handles:
1. SessionStart -> Injects ~/.shared-memory/core.md + CWD-relevant memories.
2. Stop / SessionEnd -> Spawns a detached fast background worker that inspects
   the turn/transcript, extracts durable preferences or session learnings,
   deduplicates/redacts secrets, updates ~/.shared-memory/, and recompiles core.md.

Always exits fast and never blocks agent termination on error, while logging
every failure into state/errors.log.
"""

import argparse
import fcntl
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
from typing import Any, Dict, List, Optional, Tuple

HARNESS_DIR = pathlib.Path(__file__).resolve().parent
if str(HARNESS_DIR) not in sys.path:
    sys.path.insert(0, str(HARNESS_DIR))

from log_util import HOOKS_LOG, log_error, log_event, now_iso, redact_secrets  # noqa: E402
from store import DEFAULT_ROOT, SharedMemoryStore, _atomic_write, slugify  # noqa: E402

TRANSCRIPT_TAIL_BYTES = 512 * 1024

PREFERENCE_PATTERNS = [
    re.compile(r"(覚えておいて|記憶して|忘れないで|今後(は|も)|これからは|常に|毎回|デフォルト(は|で)|優先して|禁止|しないで|使わないで|必ず.{1,40}(して|使う|確認))"),
    re.compile(r"(?i)\b(always remember|from now on|never do|prefer using|default to|must always|do not ever)\b"),
]

SUBSTANTIVE_HINTS = [
    re.compile(r"(完了|実装|修正|追加|作成|移行|設定|構築|検証|テスト|確認|ビルド|インストール|エラー|原因|解決|未確認|未検証)"),
    re.compile(r"(?i)\b(implemented|fixed|added|created|migrated|configured|verified|tested|built|installed|resolved|root cause|unverified)\b"),
]

NOISE_ONLY_RE = re.compile(
    r"^(こんにちは|おはよう|こんばんは|ありがとう|了解|わかった|ok|okay|yes|no|はい|いいえ|テスト|test|hi|hello|thanks)[!！。.?？\s]*$",
    re.I,
)

_ERROR_INDICATORS_RE = re.compile(
    r'("isError"\s*:\s*true|"is_error"\s*:\s*true|OperationalError:|Encountered error in tool execution|"\s*error\s*"\s*:)',
    re.I,
)
_SUCCESS_WRITE_RE = re.compile(r'"status"\s*:\s*"(created|updated|deduplicated)"')


def _resolve_state_dir(root: Optional[str]) -> pathlib.Path:
    base = pathlib.Path(root).expanduser().resolve() if root else DEFAULT_ROOT.expanduser().resolve()
    return base / "state"


def _log_hook_event(store: SharedMemoryStore, data: Dict[str, Any]) -> None:
    log_event(store.state_dir, HOOKS_LOG, data)


def extract_cwd(payload: Dict[str, Any]) -> Optional[str]:
    for key in ("cwd", "working_dir", "workingDir"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    ws = payload.get("workspacePaths") or payload.get("workspace_roots")
    if isinstance(ws, list) and ws and isinstance(ws[0], str):
        return ws[0].strip()
    return None


def extract_session_id(payload: Dict[str, Any]) -> str:
    for key in ("conversationId", "session_id", "sessionId", "thread_id", "threadId"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return "unknown-session"


def extract_transcript_path(payload: Dict[str, Any]) -> Optional[pathlib.Path]:
    for key in ("transcriptPath", "transcript_path", "rollout_path", "rolloutPath"):
        val = payload.get(key)
        if isinstance(val, str) and val.strip():
            p = pathlib.Path(val).expanduser()
            if p.is_file():
                return p
    return None


def read_recent_transcript(
    path: pathlib.Path,
    max_lines: int = 80,
    state_dir: Optional[pathlib.Path] = None,
    agent: str = "unknown",
) -> Tuple[List[str], List[str], bool]:
    """Parse tail of JSONL transcript for recent user/assistant messages.

    Reads at most TRANSCRIPT_TAIL_BYTES from EOF so huge transcripts never blow memory.
    Returns (user_messages, assistant_messages, already_called_memory_save_successfully).
    """
    user_msgs: List[str] = []
    asst_msgs: List[str] = []
    confirmed_write = False
    pending_write = False
    pending_countdown = 0

    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            if size > TRANSCRIPT_TAIL_BYTES:
                f.seek(size - TRANSCRIPT_TAIL_BYTES)
                raw_bytes = f.read()
                nl = raw_bytes.find(b"\n")
                if nl != -1:
                    raw_bytes = raw_bytes[nl + 1 :]
            else:
                raw_bytes = f.read()
        lines = raw_bytes.decode("utf-8", errors="ignore").splitlines()[-max_lines:]
    except OSError as exc:
        if state_dir:
            log_error(
                state_dir,
                component="hook_bridge",
                agent=agent,
                message="Failed to read transcript file",
                exc=exc,
                context={"transcript": str(path)},
                level="WARNING",
            )
        return user_msgs, asst_msgs, False

    for line in lines:
        line = line.strip()
        if not line:
            continue

        has_write_ref = "memory_save" in line or "memory_update" in line
        has_err = bool(_ERROR_INDICATORS_RE.search(line))
        has_success = bool(_SUCCESS_WRITE_RE.search(line))

        if has_write_ref:
            if has_err:
                pending_write = False
                pending_countdown = 0
            elif has_success:
                confirmed_write = True
                pending_write = False
                pending_countdown = 0
            else:
                pending_write = True
                pending_countdown = 3
        elif pending_write:
            if has_err:
                pending_write = False
                pending_countdown = 0
            elif has_success:
                confirmed_write = True
                pending_write = False
                pending_countdown = 0
            else:
                pending_countdown -= 1
                if pending_countdown <= 0:
                    confirmed_write = True
                    pending_write = False

        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue

        role = str(obj.get("role") or obj.get("type") or "").lower()
        text = ""

        for k in ("text", "message", "content", "userMessage", "assistantMessage"):
            v = obj.get(k)
            if isinstance(v, str) and v.strip():
                text = v.strip()
                break
            if isinstance(v, list):
                parts = []
                for item in v:
                    if isinstance(item, dict) and isinstance(item.get("text"), str):
                        parts.append(item["text"])
                    elif isinstance(item, str):
                        parts.append(item)
                if parts:
                    text = "\n".join(parts).strip()
                    break

        inner = obj.get("payload") or obj.get("item") or obj.get("step")
        if not text and isinstance(inner, dict):
            role = str(inner.get("role") or inner.get("type") or role).lower()
            for k in ("text", "message", "content", "response", "userInput"):
                v = inner.get(k)
                if isinstance(v, str) and v.strip():
                    text = v.strip()
                    break
                if isinstance(v, list):
                    parts = [
                        item.get("text", "")
                        for item in v
                        if isinstance(item, dict) and isinstance(item.get("text"), str)
                    ]
                    if parts:
                        text = "\n".join(p for p in parts if p).strip()
                        break

        if not text:
            continue
        if "user" in role:
            user_msgs.append(text)
        elif "assistant" in role or "model" in role or "agent" in role or "planner" in role:
            asst_msgs.append(text)

    if pending_write:
        confirmed_write = True

    return user_msgs[-5:], asst_msgs[-5:], confirmed_write


def detect_preference_lines(user_texts: List[str]) -> List[str]:
    hits: List[str] = []
    for text in user_texts:
        if len(text) > 1500:
            continue
        for raw_line in re.split(r"[\n。！？!?]+", text):
            s = raw_line.strip(" -*・\t\r")
            if len(s) < 8 or len(s) > 220:
                continue
            if any(p.search(s) for p in PREFERENCE_PATTERNS):
                hits.append(s)
    return list(dict.fromkeys(hits))[:5]


def extract_keywords_from_text(text: str) -> List[str]:
    bt = re.findall(r"`([^`\n]{2,50})`", text)
    kws = [x.strip() for x in bt if not x.strip().startswith("http")]
    return list(dict.fromkeys(kws))[:15]


def _load_capture_state(store: SharedMemoryStore, agent: str = "unknown") -> Dict[str, Any]:
    path = store.state_dir / "capture-state.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception as exc:
        log_error(
            store.state_dir,
            component="hook_bridge",
            agent=agent,
            message="Failed to parse capture-state.json; resetting",
            exc=exc,
            level="WARNING",
        )
        return {}


def _save_capture_state(store: SharedMemoryStore, state: Dict[str, Any]) -> None:
    store.state_dir.mkdir(parents=True, exist_ok=True)
    path = store.state_dir / "capture-state.json"
    if len(state) > 300:
        keys = list(state.keys())[-300:]
        state = {k: state[k] for k in keys}
    _atomic_write(path, json.dumps(state, ensure_ascii=False, indent=2))


def run_capture_worker(agent: str, event: str, payload: Dict[str, Any], root: Optional[str] = None) -> None:
    store = SharedMemoryStore(pathlib.Path(root) if root else None)
    store.ensure_initialized(init_git=True)
    capture_lock = store.state_dir / ".capture.lock"
    store.state_dir.mkdir(parents=True, exist_ok=True)

    with open(capture_lock, "a+", encoding="utf-8") as lf:
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
        try:
            _run_capture_worker_locked(store, agent, event, payload)
        finally:
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)


def _run_capture_worker_locked(store: SharedMemoryStore, agent: str, event: str, payload: Dict[str, Any]) -> None:
    cwd = extract_cwd(payload) or "global"
    session_id = extract_session_id(payload)
    transcript = extract_transcript_path(payload)

    user_msgs: List[str] = []
    asst_msgs: List[str] = []
    already_saved = False

    if transcript:
        user_msgs, asst_msgs, already_saved = read_recent_transcript(
            transcript, state_dir=store.state_dir, agent=agent
        )

    last_user = payload.get("lastUserInput") or payload.get("last_user_message") or payload.get("prompt")
    if isinstance(last_user, str) and last_user.strip():
        if not user_msgs or user_msgs[-1] != last_user.strip():
            user_msgs.append(last_user.strip())

    last_asst = payload.get("last_assistant_message") or payload.get("lastAssistantMessage")
    if isinstance(last_asst, str) and last_asst.strip():
        if not asst_msgs or asst_msgs[-1] != last_asst.strip():
            asst_msgs.append(last_asst.strip())

    if not user_msgs and not asst_msgs:
        _log_hook_event(store, {"agent": agent, "event": event, "action": "skip", "reason": "no_messages"})
        return

    latest_user = user_msgs[-1] if user_msgs else ""
    latest_asst = asst_msgs[-1] if asst_msgs else ""
    fingerprint = hashlib.sha256(f"{session_id}\n{latest_user}\n{latest_asst}".encode("utf-8")).hexdigest()[:16]

    state = _load_capture_state(store, agent=agent)
    state_key = f"{agent}:{session_id}"
    if state.get(state_key) == fingerprint:
        _log_hook_event(store, {"agent": agent, "event": event, "action": "skip", "reason": "already_captured_turn"})
        return

    saved_actions: List[str] = []

    pref_lines = detect_preference_lines(user_msgs[-2:])
    if pref_lines:
        clean_lines = [redact_secrets(l)[0] for l in pref_lines]
        date_str = now_iso()[:10]
        bullets = "\n".join(f"- [{date_str} / {agent} / {cwd}] {line}" for line in clean_lines)
        existing_pref = store.read("preference-auto-captured")
        if existing_pref:
            new_bullets = [b for b in bullets.splitlines() if b.split("] ", 1)[-1] not in existing_pref["body"]]
            if new_bullets:
                store.update(
                    entry_id="preference-auto-captured",
                    append="\n".join(new_bullets),
                    source_agent=f"hook-{agent}",
                )
                saved_actions.append(f"appended_{len(new_bullets)}_prefs")
        else:
            store.save(
                title="Auto-Captured User Preferences",
                content=bullets,
                kind="preference",
                scope="global",
                source_agent=f"hook-{agent}",
                tags=["auto-captured", "preference", agent],
                keywords=extract_keywords_from_text(bullets),
                confidence="medium",
                verified_state="recorded",
                upsert_key="auto:captured-preferences",
                entry_id="preference-auto-captured",
            )
            saved_actions.append(f"created_{len(clean_lines)}_prefs")

    is_noise = bool(NOISE_ONLY_RE.match(latest_user.strip())) and len(latest_asst) < 200
    is_substantive = len(latest_asst) >= 220 or any(p.search(latest_asst) for p in SUBSTANTIVE_HINTS)

    if is_substantive and not is_noise and not already_saved:
        user_summary = redact_secrets(latest_user[:400])[0].replace("\n", " ").strip()
        asst_summary = redact_secrets(latest_asst[:1800])[0].strip()
        scope_label = pathlib.Path(cwd).name if cwd.startswith("/") else cwd
        title = f"[{agent}] {scope_label}: {user_summary[:64]}" if user_summary else f"[{agent}] Session summary ({scope_label})"
        body_block = "\n".join(
            [
                f"### Captured Turn ({now_iso()}, agent=`{agent}`, event=`{event}`)",
                f"- **Scope / CWD**: `{cwd}`",
                f"- **User Request**: {user_summary or '(not provided)'}",
                "",
                "**Outcome / Notes**:",
                asst_summary,
            ]
        )
        safe_sid = slugify(session_id, max_len=16)
        ep_id = f"episode-{agent}-{now_iso()[:10]}-{safe_sid}"
        upsert_key = f"episode:{agent}:{safe_sid}"
        existing_ep = store.find_by_upsert_key(upsert_key) or store.read(ep_id)
        if existing_ep:
            if len(existing_ep["body"]) < 8000:
                store.update(
                    entry_id=existing_ep["id"],
                    append=body_block,
                    keywords=extract_keywords_from_text(body_block),
                    source_agent=f"hook-{agent}",
                )
                saved_actions.append("updated_episode")
        else:
            store.save(
                title=title,
                content=body_block,
                kind="episode",
                scope=cwd,
                source_agent=f"hook-{agent}",
                tags=["auto-captured", "episode", agent],
                keywords=extract_keywords_from_text(f"{user_summary}\n{asst_summary}"),
                confidence="medium",
                verified_state="recheck_live",
                upsert_key=upsert_key,
                entry_id=ep_id,
            )
            saved_actions.append("created_episode")

    state[state_key] = fingerprint
    _save_capture_state(store, state)
    _log_hook_event(
        store,
        {
            "agent": agent,
            "event": event,
            "session_id": session_id,
            "cwd": cwd,
            "already_saved_via_mcp": already_saved,
            "actions": saved_actions or ["noop"],
        },
    )


def _format_display_root(root_path: pathlib.Path) -> str:
    home = pathlib.Path.home().resolve()
    try:
        rel = root_path.resolve().relative_to(home)
        return f"~/{rel.as_posix()}/"
    except ValueError:
        return f"{root_path.resolve()}/"


def _normalize_agent_name(agent: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_-]+", "-", (agent or "").strip().lower()).strip("-")
    return cleaned or "generic"


def handle_session_start(agent: str, payload: Dict[str, Any], root: Optional[str]) -> Dict[str, Any]:
    store = SharedMemoryStore(pathlib.Path(root) if root else None)
    cwd = extract_cwd(payload)
    context = store.get_context(cwd=cwd, max_bytes=11_500)
    display_root = _format_display_root(store.root)
    header = (
        f"[Shared Agent Memory Active — Single Source of Truth: {display_root}]\n"
        "Use MCP `shared-memory` (`memory_search`, `memory_read`, `memory_save`, `memory_update`) "
        "to recall details or record new durable preferences, decisions, failures, and progress.\n\n"
    )
    full_ctx = header + context
    _log_hook_event(store, {"agent": agent, "event": "SessionStart", "cwd": cwd, "bytes": len(full_ctx.encode("utf-8"))})

    if agent == "antigravity":
        return {"injectSteps": [{"systemMessage": {"systemMessage": full_ctx}}]}
    return {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": full_ctx,
        }
    }


def handle_capture_trigger(agent: str, event: str, payload: Dict[str, Any], root: Optional[str], sync: bool = False) -> Dict[str, Any]:
    if payload.get("continuationActive") or payload.get("stop_hook_active"):
        return {"decision": "allow"} if agent == "antigravity" else {}

    if sync:
        run_capture_worker(agent, event, payload, root=root)
    else:
        tmp_path: Optional[str] = None
        try:
            fd, tmp_path = tempfile.mkstemp(prefix="shared-mem-hook-", suffix=".json")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"agent": agent, "event": event, "payload": payload, "root": root}, f, ensure_ascii=False)
            cmd = [sys.executable, str(pathlib.Path(__file__).resolve()), "--worker", tmp_path]
            subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
                close_fds=True,
            )
        except Exception as exc:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
            log_error(
                _resolve_state_dir(root),
                component="hook_bridge",
                agent=agent,
                message=f"Failed to spawn background capture worker for {event}",
                exc=exc,
                context={"event": event},
            )

    if agent == "antigravity" and event == "Stop":
        return {"decision": "allow"}
    return {}


def main() -> None:
    parser = argparse.ArgumentParser(description="Shared Memory Lifecycle Hook Bridge")
    parser.add_argument(
        "--agent",
        default="generic",
        help="Agent identifier (e.g. antigravity, codex, devin, claude-code, cursor, opencode)",
    )
    parser.add_argument("--event", choices=("SessionStart", "Stop", "SessionEnd"), default="SessionStart")
    parser.add_argument("--root", default=None)
    parser.add_argument("--sync", action="store_true", help="Run capture synchronously (for testing)")
    parser.add_argument("--worker", default=None, help="Internal: run background capture from temp payload file")
    args = parser.parse_args()
    agent_name = _normalize_agent_name(args.agent)

    if args.worker:
        tmp = pathlib.Path(args.worker)
        worker_agent = agent_name
        worker_root = args.root
        try:
            data = json.loads(tmp.read_text(encoding="utf-8"))
            worker_agent = _normalize_agent_name(str(data.get("agent") or worker_agent))
            worker_root = data.get("root") or worker_root
            run_capture_worker(
                agent=worker_agent,
                event=str(data.get("event") or "Stop"),
                payload=data.get("payload") if isinstance(data.get("payload"), dict) else {},
                root=worker_root,
            )
        except Exception as exc:
            log_error(
                _resolve_state_dir(worker_root),
                component="hook_worker",
                agent=worker_agent,
                message="Background capture worker failed",
                exc=exc,
                context={"worker_file": str(tmp)},
            )
        finally:
            try:
                tmp.unlink()
            except OSError:
                pass
        return

    raw = sys.stdin.read().strip() if not sys.stdin.isatty() else "{}"
    try:
        payload = json.loads(raw) if raw else {}
    except ValueError as exc:
        log_error(
            _resolve_state_dir(args.root),
            component="hook_bridge",
            agent=agent_name,
            message="Invalid JSON payload received on hook stdin",
            exc=exc,
            context={"event": args.event, "raw_preview": raw[:150]},
            level="WARNING",
        )
        payload = {}
    if not isinstance(payload, dict):
        payload = {}

    try:
        if args.event == "SessionStart":
            out = handle_session_start(agent_name, payload, args.root)
        else:
            out = handle_capture_trigger(agent_name, args.event, payload, args.root, sync=args.sync)
    except Exception as exc:
        log_error(
            _resolve_state_dir(args.root),
            component="hook_bridge",
            agent=agent_name,
            message=f"Hook handler failed for {args.event}",
            exc=exc,
            context={"event": args.event},
        )
        out = {"decision": "allow"} if (agent_name == "antigravity" and args.event == "Stop") else {}

    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
