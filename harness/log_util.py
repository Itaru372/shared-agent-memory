#!/usr/bin/env python3
"""Structured JSONL logging with secret redaction, locking, and rotation for Shared Memory."""

import datetime
import fcntl
import json
import os
import pathlib
import re
import sys
import traceback
from typing import Any, Dict, List, Optional, Tuple

MAX_LOG_BYTES = 2 * 1024 * 1024
MAX_LOG_BACKUPS = 3
ERRORS_LOG = "errors.log"
MCP_LOG = "mcp.log"
HOOKS_LOG = "hooks.log"

_OMIT_LONG_KEYS = {"content", "body", "append"}

SECRET_PATTERNS = [
    (
        re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"),
        "[REDACTED_PRIVATE_KEY]",
    ),
    (re.compile(r"\bsk-ant-[A-Za-z0-9_-]{20,}\b"), "[REDACTED_ANTHROPIC_KEY]"),
    (re.compile(r"\bsk-(?:proj-|live-|test-)?[A-Za-z0-9_-]{20,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bAIza[0-9A-Za-z\-_]{30,}\b"), "[REDACTED_GOOGLE_API_KEY]"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{30,}\b"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{30,}\b"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{16,}\b"), "[REDACTED_SLACK_TOKEN]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"\beyJ[A-Za-z0-9_-]{15,}\.eyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{15,}\b"), "[REDACTED_JWT]"),
    (re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._~+/-]{24,}=*"), r"\1[REDACTED_TOKEN]"),
    (
        re.compile(
            r"(?i)\b(api[_-]?key|secret[_-]?key|access[_-]?token|refresh[_-]?token|client[_-]?secret|password|passwd)\b(\s*[:=]\s*['\"]?)([^'\"\s,;]{8,})(['\"]?)"
        ),
        r"\1\2[REDACTED_SECRET]\4",
    ),
]


def now_iso() -> str:
    return datetime.datetime.now().astimezone().isoformat(timespec="seconds")


def redact_secrets(text: str) -> Tuple[str, int]:
    """Redact credentials/secrets before writing to disk. Returns (cleaned, count)."""
    if not text:
        return "", 0
    cleaned = text
    total = 0
    for pattern, repl in SECRET_PATTERNS:
        cleaned, count = pattern.subn(repl, cleaned)
        total += count
    return cleaned, total


def _sanitize_str(text: str, max_len: int = 300) -> str:
    cleaned, _ = redact_secrets(text)
    if len(cleaned) > max_len:
        return cleaned[:max_len] + f"...<{len(cleaned) - max_len} chars truncated>"
    return cleaned


def _sanitize_value(val: Any, max_len: int = 300, depth: int = 0) -> Any:
    if depth >= 4:
        return _sanitize_str(str(val), max_len=max_len)
    if val is None or isinstance(val, (bool, int, float)):
        return val
    if isinstance(val, str):
        return _sanitize_str(val, max_len=max_len)
    if isinstance(val, pathlib.Path):
        return _sanitize_str(str(val), max_len=max_len)
    if isinstance(val, dict):
        out: Dict[str, Any] = {}
        for idx, (k, v) in enumerate(val.items()):
            if idx >= 40:
                out["..."] = f"<{len(val) - 40} more keys>"
                break
            ks = str(k)
            if ks.lower() in _OMIT_LONG_KEYS and isinstance(v, str):
                out[ks] = f"<omitted: {len(v)} chars>"
            else:
                out[ks] = _sanitize_value(v, max_len=max_len, depth=depth + 1)
        return out
    if isinstance(val, (list, tuple, set)):
        seq = list(val)
        out_list = [_sanitize_value(item, max_len=max_len, depth=depth + 1) for item in seq[:30]]
        if len(seq) > 30:
            out_list.append(f"<{len(seq) - 30} more items>")
        return out_list
    return _sanitize_str(str(val), max_len=max_len)


def _rotate_if_needed(log_path: pathlib.Path) -> None:
    try:
        if not log_path.exists() or log_path.stat().st_size < MAX_LOG_BYTES:
            return
    except OSError:
        return

    oldest = log_path.parent / f"{log_path.name}.{MAX_LOG_BACKUPS}"
    if oldest.exists():
        try:
            oldest.unlink()
        except OSError:
            pass
    for idx in range(MAX_LOG_BACKUPS - 1, 0, -1):
        src = log_path.parent / f"{log_path.name}.{idx}"
        dst = log_path.parent / f"{log_path.name}.{idx + 1}"
        if src.exists():
            try:
                os.replace(src, dst)
            except OSError:
                pass
    first_backup = log_path.parent / f"{log_path.name}.1"
    try:
        os.replace(log_path, first_backup)
    except OSError:
        pass


def _append_jsonl_locked(state_dir: pathlib.Path, filename: str, record: Dict[str, Any]) -> None:
    try:
        state_dir.mkdir(parents=True, exist_ok=True)
        lock_path = state_dir / ".log.lock"
        log_path = state_dir / filename
        line = json.dumps(record, ensure_ascii=False) + "\n"
        with open(lock_path, "a+", encoding="utf-8") as lf:
            fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
            try:
                _rotate_if_needed(log_path)
                with open(log_path, "a", encoding="utf-8") as f:
                    f.write(line)
                    f.flush()
            finally:
                fcntl.flock(lf.fileno(), fcntl.LOCK_UN)
    except Exception as exc:
        try:
            sys.stderr.write(
                f"[shared-memory][log_fallback] {filename}: {type(exc).__name__}: {exc} | "
                f"{json.dumps(record, ensure_ascii=False)}\n"
            )
        except Exception:
            pass


def log_error(
    state_dir: pathlib.Path,
    *,
    component: str,
    agent: str = "unknown",
    message: str,
    exc: Optional[BaseException] = None,
    context: Optional[Dict[str, Any]] = None,
    level: str = "ERROR",
    mirror_stderr: bool = False,
) -> None:
    tb_str: Optional[str] = None
    err_type: Optional[str] = None
    err_msg: Optional[str] = None
    if exc is not None:
        err_type = type(exc).__name__
        err_msg = _sanitize_str(str(exc), max_len=1000)
        raw_tb = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        tb_cleaned, _ = redact_secrets(raw_tb)
        if len(tb_cleaned) > 4000:
            tb_cleaned = tb_cleaned[-4000:]
        tb_str = tb_cleaned

    record: Dict[str, Any] = {
        "ts": now_iso(),
        "level": str(level or "ERROR").upper(),
        "pid": os.getpid(),
        "component": str(component),
        "agent": str(agent or "unknown"),
        "message": _sanitize_str(message, max_len=1000),
    }
    if err_type:
        record["error_type"] = err_type
    if err_msg is not None:
        record["error"] = err_msg
    if tb_str:
        record["traceback"] = tb_str
    if context is not None:
        record["context"] = _sanitize_value(context, max_len=300)

    _append_jsonl_locked(state_dir, ERRORS_LOG, record)
    if mirror_stderr:
        try:
            sys.stderr.write(
                f"[shared-memory][{record['level']}][{record['component']}] {record['message']}"
                + (f" ({err_type}: {err_msg})" if err_type else "")
                + "\n"
            )
        except Exception:
            pass


def log_event(state_dir: pathlib.Path, filename: str, data: Dict[str, Any]) -> None:
    sanitized = _sanitize_value(data, max_len=500)
    if not isinstance(sanitized, dict):
        sanitized = {"data": sanitized}
    record: Dict[str, Any] = {
        "ts": now_iso(),
        "pid": os.getpid(),
        **sanitized,
    }
    _append_jsonl_locked(state_dir, filename, record)


def _read_tail_lines(path: pathlib.Path, max_bytes: int = 512 * 1024) -> List[str]:
    if not path.is_file():
        return []
    try:
        size = path.stat().st_size
        with open(path, "rb") as f:
            if size > max_bytes:
                f.seek(size - max_bytes)
                chunk = f.read()
                nl = chunk.find(b"\n")
                if nl != -1:
                    chunk = chunk[nl + 1 :]
            else:
                chunk = f.read()
        return chunk.decode("utf-8", errors="ignore").splitlines()
    except OSError:
        return []


def read_recent_logs(
    state_dir: pathlib.Path,
    filename: str = ERRORS_LOG,
    tail: int = 30,
    agent: Optional[str] = None,
    level: Optional[str] = None,
) -> List[Dict[str, Any]]:
    tail = max(1, min(int(tail or 30), 500))
    log_path = state_dir / filename
    lines = _read_tail_lines(log_path)
    out: List[Dict[str, Any]] = []
    target_level = level.upper() if level else None
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        if agent and obj.get("agent") != agent:
            continue
        if target_level and str(obj.get("level") or "").upper() != target_level:
            continue
        out.append(obj)
    return out[-tail:]


def summarize_recent_errors(state_dir: pathlib.Path, hours: int = 24) -> Dict[str, Any]:
    log_path = state_dir / ERRORS_LOG
    cutoff = datetime.datetime.now().astimezone() - datetime.timedelta(hours=hours)
    errors_cnt = 0
    warnings_cnt = 0
    last_error: Optional[Dict[str, Any]] = None

    for line in _read_tail_lines(log_path, max_bytes=1024 * 1024):
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if not isinstance(obj, dict):
            continue
        ts_raw = obj.get("ts")
        in_window = True
        if isinstance(ts_raw, str) and ts_raw:
            try:
                dt = datetime.datetime.fromisoformat(ts_raw)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=cutoff.tzinfo)
                in_window = dt >= cutoff
            except ValueError:
                in_window = True
        if not in_window:
            continue
        lvl = str(obj.get("level") or "ERROR").upper()
        if lvl == "WARNING":
            warnings_cnt += 1
        else:
            errors_cnt += 1
        last_error = {
            "ts": obj.get("ts"),
            "level": lvl,
            "component": obj.get("component"),
            "agent": obj.get("agent"),
            "message": obj.get("message"),
            "error_type": obj.get("error_type"),
            "error": obj.get("error"),
        }

    return {
        "errors_24h": errors_cnt,
        "warnings_24h": warnings_cnt,
        "last_error": last_error,
        "errors_log_path": str(log_path),
    }
