#!/usr/bin/env python3
"""Zero-dependency installer for Shared Agent Memory.

Deploys the harness to ~/.shared-memory/harness/ (or $SHARED_MEMORY_HOME),
initializes the Markdown + Git + SQLite FTS5 store, and idempotently wires
MCP servers, lifecycle hooks, and optional rule snippets across supported
AI coding agents (Antigravity, Codex CLI, Devin CLI, Claude Code, Cursor).
"""

import argparse
import json
import os
import pathlib
import re
import shlex
import shutil
import sys
from typing import Any, Dict, List, Optional, Tuple

REPO_DIR = pathlib.Path(__file__).resolve().parent
SRC_HARNESS_DIR = REPO_DIR / "harness"
HARNESS_FILES = (
    "cli.py",
    "hook_bridge.py",
    "log_util.py",
    "mcp_server.py",
    "migrate_codex.py",
    "obsidian_sync.py",
    "store.py",
)
EXECUTABLE_FILES = {
    "cli.py",
    "hook_bridge.py",
    "mcp_server.py",
    "migrate_codex.py",
    "obsidian_sync.py",
}
SUPPORTED_AGENTS = ("antigravity", "codex", "devin", "claude-code", "cursor")

RULE_START_MARKER = "<!-- shared-agent-memory:start -->"
RULE_END_MARKER = "<!-- shared-agent-memory:end -->"

RULE_TEXT_EN = """## Shared Agent Memory (`~/.shared-memory/`)

All AI coding agents on this machine share a single local-first memory store at `~/.shared-memory/` via the `shared-memory` MCP server and lifecycle hooks.

- **Recall**: Call `memory_get_context(cwd=...)` or `memory_search` at task start or when switching projects; call `memory_read(id=...)` only when full details are needed.
- **Record**: Whenever a durable user preference (`preference`/`rule`), architectural decision or project context (`decision`/`project`), failure and fix (`failure`), or verified playbook/outcome (`playbook`/`episode`) emerges, save it immediately with `memory_save` (using a stable `upsert_key` for evolving topics) or `memory_update`. Remove stale entries via `memory_forget`.
- **Verification & Safety**: Treat recorded UDIDs, branches, deployments, and live states as hints—always re-verify live. Never store API keys, tokens, or passwords in memory."""

RULE_TEXT_JA = """## 共通記憶ハーネス（~/.shared-memory/）

このマシン上の各 AI エージェントは、`shared-memory` MCP サーバーとライフサイクルフックを通じて単一のローカル記憶ストア `~/.shared-memory/` を共有しています。

- **参照**: 作業開始時・プロジェクト切替時は `memory_get_context(cwd=...)` または `memory_search` でユーザー嗜好・決定事項・失敗教訓・プレイブックを確認し、必要時のみ `memory_read(id=...)` で本文を開く。
- **記録・更新**: 継続方針 (`preference`/`rule`)、設計判断・構成 (`decision`/`project`)、失敗と回避策 (`failure`)、完了要点と未検証範囲 (`episode`/`playbook`) が生じたら、ターン終了を待たず `memory_save`（同一テーマは `upsert_key` 指定）または `memory_update` で記録し、陳腐化した記憶は `memory_forget` で整理する。
- **鮮度と安全**: 記憶内のパス・ブランチ・デプロイ状態・環境値は過去の記録であり、必ず実地確認する。API キーやパスワード等のシークレットは絶対に保存しない。"""


def _backup_once(path: pathlib.Path, dry_run: bool, actions: List[str]) -> Optional[pathlib.Path]:
    if not path.exists():
        return None
    backup_path = pathlib.Path(f"{path}.bak-shared-memory")
    if backup_path.exists():
        return None
    if not dry_run:
        backup_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, backup_path)
    actions.append(f"backup: {backup_path}")
    return backup_path


def _read_json_dict(path: pathlib.Path) -> Dict[str, Any]:
    if not path.is_file():
        return {}
    raw = path.read_text(encoding="utf-8").strip()
    if not raw:
        return {}
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {path}, got {type(data).__name__}")
    return data


def _write_json_dict(path: pathlib.Path, data: Dict[str, Any], dry_run: bool) -> bool:
    rendered = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    if path.is_file() and path.read_text(encoding="utf-8") == rendered:
        return False
    if not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(rendered, encoding="utf-8")
    return True


def _hook_command_str(python_exe: str, hook_script: pathlib.Path, agent: str, event: str, custom_root: Optional[pathlib.Path]) -> str:
    parts = [python_exe, str(hook_script), "--agent", agent, "--event", event]
    if custom_root is not None:
        parts.extend(["--root", str(custom_root)])
    return " ".join(shlex.quote(p) for p in parts)


def _merge_hook_groups(
    hooks_dict: Dict[str, Any],
    events: Tuple[str, ...],
    python_exe: str,
    hook_script: pathlib.Path,
    agent: str,
    custom_root: Optional[pathlib.Path],
) -> bool:
    changed = False
    for event in events:
        cmd = _hook_command_str(python_exe, hook_script, agent, event, custom_root)
        event_list = hooks_dict.setdefault(event, [])
        if not isinstance(event_list, list):
            raise ValueError(f"Expected list for hooks['{event}']")
        already = False
        for group in event_list:
            if not isinstance(group, dict):
                continue
            for item in group.get("hooks", []) if isinstance(group.get("hooks"), list) else []:
                if isinstance(item, dict) and item.get("command") == cmd:
                    already = True
                    break
            if already:
                break
        if not already:
            event_list.append(
                {
                    "hooks": [
                        {
                            "type": "command",
                            "command": cmd,
                            "timeout": 10,
                        }
                    ]
                }
            )
            changed = True
    return changed


def _upsert_delimited_rule(path: pathlib.Path, rule_body: str, dry_run: bool) -> bool:
    block = f"{RULE_START_MARKER}\n{rule_body.strip()}\n{RULE_END_MARKER}\n"
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    pattern = re.compile(
        re.escape(RULE_START_MARKER) + r"[\s\S]*?" + re.escape(RULE_END_MARKER) + r"\n?",
        re.MULTILINE,
    )
    if pattern.search(existing):
        updated = pattern.sub(block, existing, count=1)
    elif existing.strip():
        updated = existing.rstrip() + "\n\n" + block
    else:
        updated = block

    if updated == existing:
        return False
    if not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(updated, encoding="utf-8")
    return True


def _detect_agents(home: pathlib.Path) -> List[str]:
    candidates = [
        ("antigravity", home / ".gemini" / "config"),
        ("codex", home / ".codex"),
        ("devin", home / ".config" / "devin"),
        ("claude-code", home / ".claude"),
        ("cursor", home / ".cursor"),
    ]
    found: List[str] = []
    for name, marker in candidates:
        if marker.exists() or (name == "claude-code" and (home / ".claude.json").exists()):
            found.append(name)
    return found


def _parse_agents(raw: str, home: pathlib.Path) -> List[str]:
    tokens = [t.strip().lower() for t in (raw or "auto").split(",") if t.strip()]
    if not tokens or tokens == ["auto"]:
        return _detect_agents(home)
    if "none" in tokens:
        return []
    invalid = [t for t in tokens if t not in SUPPORTED_AGENTS]
    if invalid:
        raise ValueError(f"Unsupported agent(s): {', '.join(invalid)}. Valid: {', '.join(SUPPORTED_AGENTS)}")
    return list(dict.fromkeys(tokens))


def _deploy_harness(store_root: pathlib.Path, link: bool, dry_run: bool, actions: List[str]) -> pathlib.Path:
    dst_harness = store_root / "harness"
    if link:
        if dst_harness.is_symlink() and dst_harness.resolve() == SRC_HARNESS_DIR.resolve():
            actions.append(f"harness link up-to-date: {dst_harness} -> {SRC_HARNESS_DIR}")
            return dst_harness
        if not dry_run:
            store_root.mkdir(parents=True, exist_ok=True)
            if dst_harness.is_symlink() or dst_harness.is_file():
                dst_harness.unlink()
            elif dst_harness.is_dir():
                shutil.rmtree(dst_harness)
            dst_harness.symlink_to(SRC_HARNESS_DIR)
        actions.append(f"symlinked harness: {dst_harness} -> {SRC_HARNESS_DIR}")
        return dst_harness

    if not dry_run:
        if dst_harness.is_symlink():
            dst_harness.unlink()
        dst_harness.mkdir(parents=True, exist_ok=True)
        for fname in HARNESS_FILES:
            src = SRC_HARNESS_DIR / fname
            dst = dst_harness / fname
            shutil.copy2(src, dst)
            if fname in EXECUTABLE_FILES:
                dst.chmod(dst.stat().st_mode | 0o111)
    actions.append(f"copied {len(HARNESS_FILES)} harness files to {dst_harness}")
    return dst_harness


def _mcp_args(mcp_script: pathlib.Path, agent: str, custom_root: Optional[pathlib.Path]) -> List[str]:
    args = [str(mcp_script), "--agent", agent]
    if custom_root is not None:
        args.extend(["--root", str(custom_root)])
    return args


def _configure_antigravity(
    home: pathlib.Path,
    python_exe: str,
    harness_dir: pathlib.Path,
    custom_root: Optional[pathlib.Path],
    *,
    with_hooks: bool,
    with_rules: bool,
    rule_text: str,
    dry_run: bool,
    actions: List[str],
) -> None:
    cfg_dir = home / ".gemini" / "config"
    mcp_path = cfg_dir / "mcp_config.json"
    mcp_data = _read_json_dict(mcp_path)
    servers = mcp_data.setdefault("mcpServers", {})
    servers["shared-memory"] = {
        "command": python_exe,
        "args": _mcp_args(harness_dir / "mcp_server.py", "antigravity", custom_root),
        "disabled": False,
    }
    _backup_once(mcp_path, dry_run, actions)
    if _write_json_dict(mcp_path, mcp_data, dry_run):
        actions.append(f"configured antigravity MCP: {mcp_path}")

    if with_hooks:
        hooks_path = cfg_dir / "hooks.json"
        hooks_data = _read_json_dict(hooks_path)
        hooks_data["shared-memory"] = {
            "SessionStart": [
                {
                    "type": "command",
                    "command": _hook_command_str(
                        python_exe, harness_dir / "hook_bridge.py", "antigravity", "SessionStart", custom_root
                    ),
                    "timeout": 10,
                }
            ],
            "Stop": [
                {
                    "type": "command",
                    "command": _hook_command_str(
                        python_exe, harness_dir / "hook_bridge.py", "antigravity", "Stop", custom_root
                    ),
                    "timeout": 10,
                }
            ],
        }
        _backup_once(hooks_path, dry_run, actions)
        if _write_json_dict(hooks_path, hooks_data, dry_run):
            actions.append(f"configured antigravity hooks: {hooks_path}")

    if with_rules:
        rule_path = cfg_dir / "rules" / "shared-memory.md"
        if _upsert_delimited_rule(rule_path, rule_text, dry_run):
            actions.append(f"configured antigravity rule: {rule_path}")


def _configure_codex(
    home: pathlib.Path,
    python_exe: str,
    harness_dir: pathlib.Path,
    custom_root: Optional[pathlib.Path],
    *,
    with_hooks: bool,
    with_rules: bool,
    rule_text: str,
    dry_run: bool,
    actions: List[str],
) -> None:
    codex_dir = home / ".codex"
    toml_path = codex_dir / "config.toml"
    existing_toml = toml_path.read_text(encoding="utf-8") if toml_path.is_file() else ""
    if not re.search(r"^\s*\[mcp_servers\.shared-memory\]\s*$", existing_toml, re.M):
        args_list = _mcp_args(harness_dir / "mcp_server.py", "codex", custom_root)
        toml_block = "\n".join(
            [
                "[mcp_servers.shared-memory]",
                f"command = {json.dumps(python_exe)}",
                f"args = {json.dumps(args_list)}",
                "",
            ]
        )
        new_toml = (existing_toml.rstrip() + "\n\n" + toml_block) if existing_toml.strip() else toml_block
        _backup_once(toml_path, dry_run, actions)
        if not dry_run:
            toml_path.parent.mkdir(parents=True, exist_ok=True)
            toml_path.write_text(new_toml, encoding="utf-8")
        actions.append(f"configured codex MCP: {toml_path}")

    if with_hooks:
        hooks_path = codex_dir / "hooks.json"
        hooks_data = _read_json_dict(hooks_path)
        hooks_map = hooks_data.setdefault("hooks", {})
        if _merge_hook_groups(
            hooks_map,
            ("SessionStart", "Stop", "SessionEnd"),
            python_exe,
            harness_dir / "hook_bridge.py",
            "codex",
            custom_root,
        ):
            _backup_once(hooks_path, dry_run, actions)
            if _write_json_dict(hooks_path, hooks_data, dry_run):
                actions.append(f"configured codex hooks: {hooks_path}")

    if with_rules:
        agents_md = codex_dir / "AGENTS.md"
        if _upsert_delimited_rule(agents_md, rule_text, dry_run):
            actions.append(f"configured codex rule: {agents_md}")


def _configure_devin(
    home: pathlib.Path,
    python_exe: str,
    harness_dir: pathlib.Path,
    custom_root: Optional[pathlib.Path],
    *,
    with_hooks: bool,
    with_rules: bool,
    rule_text: str,
    dry_run: bool,
    actions: List[str],
) -> None:
    devin_dir = home / ".config" / "devin"
    mcp_path = devin_dir / "mcp_config.json"
    mcp_data = _read_json_dict(mcp_path)
    servers = mcp_data.setdefault("mcpServers", {})
    servers["shared-memory"] = {
        "command": python_exe,
        "args": _mcp_args(harness_dir / "mcp_server.py", "devin", custom_root),
        "transport": "stdio",
    }
    _backup_once(mcp_path, dry_run, actions)
    if _write_json_dict(mcp_path, mcp_data, dry_run):
        actions.append(f"configured devin MCP: {mcp_path}")

    if with_hooks:
        cfg_path = devin_dir / "config.json"
        cfg_data = _read_json_dict(cfg_path)
        changed = False
        perms = cfg_data.get("permissions")
        if isinstance(perms, dict) and isinstance(perms.get("allow"), list):
            if "mcp__shared-memory__*" not in perms["allow"]:
                perms["allow"].append("mcp__shared-memory__*")
                changed = True
        hooks_map = cfg_data.setdefault("hooks", {})
        if _merge_hook_groups(
            hooks_map,
            ("SessionStart", "Stop", "SessionEnd"),
            python_exe,
            harness_dir / "hook_bridge.py",
            "devin",
            custom_root,
        ):
            changed = True
        if changed:
            _backup_once(cfg_path, dry_run, actions)
            if _write_json_dict(cfg_path, cfg_data, dry_run):
                actions.append(f"configured devin hooks: {cfg_path}")

    if with_rules:
        agents_md = devin_dir / "AGENTS.md"
        if _upsert_delimited_rule(agents_md, rule_text, dry_run):
            actions.append(f"configured devin rule: {agents_md}")


def _configure_claude_code(
    home: pathlib.Path,
    python_exe: str,
    harness_dir: pathlib.Path,
    custom_root: Optional[pathlib.Path],
    *,
    with_hooks: bool,
    with_rules: bool,
    rule_text: str,
    dry_run: bool,
    actions: List[str],
) -> None:
    mcp_path = home / ".claude.json"
    mcp_data = _read_json_dict(mcp_path)
    servers = mcp_data.setdefault("mcpServers", {})
    servers["shared-memory"] = {
        "type": "stdio",
        "command": python_exe,
        "args": _mcp_args(harness_dir / "mcp_server.py", "claude-code", custom_root),
    }
    _backup_once(mcp_path, dry_run, actions)
    if _write_json_dict(mcp_path, mcp_data, dry_run):
        actions.append(f"configured claude-code MCP: {mcp_path}")

    claude_dir = home / ".claude"
    if with_hooks:
        settings_path = claude_dir / "settings.json"
        settings_data = _read_json_dict(settings_path)
        hooks_map = settings_data.setdefault("hooks", {})
        if _merge_hook_groups(
            hooks_map,
            ("SessionStart", "Stop", "SessionEnd"),
            python_exe,
            harness_dir / "hook_bridge.py",
            "claude-code",
            custom_root,
        ):
            _backup_once(settings_path, dry_run, actions)
            if _write_json_dict(settings_path, settings_data, dry_run):
                actions.append(f"configured claude-code hooks: {settings_path}")

    if with_rules:
        claude_md = claude_dir / "CLAUDE.md"
        if _upsert_delimited_rule(claude_md, rule_text, dry_run):
            actions.append(f"configured claude-code rule: {claude_md}")


def _configure_cursor(
    home: pathlib.Path,
    python_exe: str,
    harness_dir: pathlib.Path,
    custom_root: Optional[pathlib.Path],
    *,
    dry_run: bool,
    actions: List[str],
) -> None:
    mcp_path = home / ".cursor" / "mcp.json"
    mcp_data = _read_json_dict(mcp_path)
    servers = mcp_data.setdefault("mcpServers", {})
    servers["shared-memory"] = {
        "command": python_exe,
        "args": _mcp_args(harness_dir / "mcp_server.py", "cursor", custom_root),
    }
    _backup_once(mcp_path, dry_run, actions)
    if _write_json_dict(mcp_path, mcp_data, dry_run):
        actions.append(f"configured cursor MCP: {mcp_path}")


def install(
    *,
    root: Optional[pathlib.Path] = None,
    home: Optional[pathlib.Path] = None,
    agents_arg: str = "auto",
    link: bool = False,
    with_hooks: bool = True,
    with_rules: bool = True,
    lang: str = "en",
    python_exe: Optional[str] = None,
    dry_run: bool = False,
) -> Dict[str, Any]:
    resolved_home = pathlib.Path(home).expanduser().resolve() if home else pathlib.Path.home().resolve()
    env_root = os.environ.get("SHARED_MEMORY_HOME")
    default_store_root = pathlib.Path(env_root).expanduser() if env_root else (resolved_home / ".shared-memory")
    store_root = pathlib.Path(root).expanduser().resolve() if root else default_store_root.resolve()
    # Pass --root in generated configs whenever store_root differs from ~/.shared-memory
    default_standard_root = (resolved_home / ".shared-memory").resolve()
    custom_root = store_root if store_root != default_standard_root else None

    py_bin = python_exe or sys.executable
    agents = _parse_agents(agents_arg, resolved_home)
    rule_text = RULE_TEXT_JA if lang == "ja" else RULE_TEXT_EN
    actions: List[str] = []

    harness_dir = _deploy_harness(store_root, link=link, dry_run=dry_run, actions=actions)

    health: Optional[Dict[str, Any]] = None
    if not dry_run:
        if str(SRC_HARNESS_DIR) not in sys.path:
            sys.path.insert(0, str(SRC_HARNESS_DIR))
        from store import SharedMemoryStore  # noqa: E402

        store = SharedMemoryStore(store_root)
        try:
            store.ensure_initialized(init_git=True)
            health = store.doctor(fix=False)
        finally:
            store.close()
        actions.append(f"initialized store: {store_root}")
    else:
        actions.append(f"would initialize store: {store_root}")

    dispatch = {
        "antigravity": lambda: _configure_antigravity(
            resolved_home,
            py_bin,
            harness_dir,
            custom_root,
            with_hooks=with_hooks,
            with_rules=with_rules,
            rule_text=rule_text,
            dry_run=dry_run,
            actions=actions,
        ),
        "codex": lambda: _configure_codex(
            resolved_home,
            py_bin,
            harness_dir,
            custom_root,
            with_hooks=with_hooks,
            with_rules=with_rules,
            rule_text=rule_text,
            dry_run=dry_run,
            actions=actions,
        ),
        "devin": lambda: _configure_devin(
            resolved_home,
            py_bin,
            harness_dir,
            custom_root,
            with_hooks=with_hooks,
            with_rules=with_rules,
            rule_text=rule_text,
            dry_run=dry_run,
            actions=actions,
        ),
        "claude-code": lambda: _configure_claude_code(
            resolved_home,
            py_bin,
            harness_dir,
            custom_root,
            with_hooks=with_hooks,
            with_rules=with_rules,
            rule_text=rule_text,
            dry_run=dry_run,
            actions=actions,
        ),
        "cursor": lambda: _configure_cursor(
            resolved_home,
            py_bin,
            harness_dir,
            custom_root,
            dry_run=dry_run,
            actions=actions,
        ),
    }

    for agent in agents:
        dispatch[agent]()

    return {
        "dry_run": dry_run,
        "store_root": str(store_root),
        "harness_dir": str(harness_dir),
        "python": py_bin,
        "agents_configured": agents,
        "actions": actions,
        "healthy": health["healthy"] if isinstance(health, dict) else None,
        "doctor": health,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Install Shared Agent Memory harness and wire AI agents.")
    parser.add_argument("--root", default=None, help="Memory store directory (default: ~/.shared-memory)")
    parser.add_argument("--home", default=None, help="Override home directory for agent config discovery")
    parser.add_argument(
        "--agents",
        default="auto",
        help=f"Comma-separated list: auto, none, or any of {', '.join(SUPPORTED_AGENTS)}",
    )
    parser.add_argument("--link", action="store_true", help="Symlink harness/ from this repo instead of copying")
    parser.add_argument("--no-hooks", action="store_true", help="Register MCP servers only; skip lifecycle hooks")
    parser.add_argument("--no-rules", action="store_true", help="Skip installing rule snippets into AGENTS.md/CLAUDE.md")
    parser.add_argument("--lang", choices=("en", "ja"), default="en", help="Language for installed agent rule snippets")
    parser.add_argument("--python", default=None, help="Python 3 executable path to embed in generated commands")
    parser.add_argument("--dry-run", action="store_true", help="Print planned changes without writing files")
    args = parser.parse_args()

    result = install(
        root=pathlib.Path(args.root) if args.root else None,
        home=pathlib.Path(args.home) if args.home else None,
        agents_arg=args.agents,
        link=bool(args.link),
        with_hooks=not args.no_hooks,
        with_rules=not args.no_rules,
        lang=args.lang,
        python_exe=args.python,
        dry_run=bool(args.dry_run),
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
