#!/usr/bin/env python3
"""Shared Memory stdio MCP Server for AI coding agents.

Supports both newline-delimited JSON-RPC (NDJSON) and Content-Length framed stdio
so every MCP client (Antigravity, Codex, Devin, Claude Code, Cursor, etc.)
connects reliably with zero external dependencies.
Includes hot-reload for store/log modules, structured error logging, and input validation.
"""

import argparse
import importlib
import json
import os
import pathlib
import sys
import time
from typing import Any, Dict, Optional, Tuple

HARNESS_DIR = pathlib.Path(__file__).resolve().parent
if str(HARNESS_DIR) not in sys.path:
    sys.path.insert(0, str(HARNESS_DIR))

import log_util  # noqa: E402
import store as store_module  # noqa: E402
from store import SharedMemoryStore, VALID_KINDS  # noqa: E402

SERVER_NAME = "shared-memory"
SERVER_VERSION = "0.1.0"
MAX_CONTENT_LENGTH = 16 * 1024 * 1024

TOOLS = [
    {
        "name": "memory_get_context",
        "description": (
            "Load the compact core memory brief plus memories relevant to the current working "
            "directory (cwd) and optional query. Call at the start of a task or when switching projects."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "cwd": {"type": "string", "description": "Current workspace or project directory path."},
                "query": {"type": "string", "description": "Optional task topic or keywords to prioritize."},
                "max_bytes": {"type": "integer", "description": "Byte budget (default 12000)."},
            },
        },
    },
    {
        "name": "memory_search",
        "description": (
            "Search the unified shared memory store across AI agents (Antigravity, Codex, Devin, "
            "Claude Code, Cursor, and any MCP client) using SQLite FTS5 with Japanese/CJK bigram "
            "support and CWD proximity boost. Returns compact results with contextual snippets by "
            "default; pass include_body=true to retrieve full bodies in one call."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Japanese or English search keywords."},
                "cwd": {"type": "string", "description": "Optional current directory to boost project-local memories."},
                "kind": {
                    "type": "string",
                    "enum": list(VALID_KINDS),
                    "description": "Optional filter by memory kind.",
                },
                "limit": {"type": "integer", "description": "Max results (1-30, default 8)."},
                "include_rollouts": {
                    "type": "boolean",
                    "description": "Include historical Codex rollout summaries (default true).",
                },
                "include_body": {
                    "type": "boolean",
                    "description": "Fetch full Markdown body for top matches in one round-trip (default false).",
                },
                "compact": {
                    "type": "boolean",
                    "description": "Return token-efficient compact JSON (default true).",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "memory_read",
        "description": "Read the full Markdown body and metadata of one entry (id) or multiple entries (ids, up to 10) in one call.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "Single memory entry ID."},
                "ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Batch-read up to 10 memory entry IDs in a single call.",
                },
            },
        },
    },
    {
        "name": "memory_save",
        "description": (
            "Save or upsert a durable memory into ~/.shared-memory/ (single source of truth across "
            "AI agents such as Antigravity, Codex, Devin, Claude Code, and Cursor). Automatically "
            "redacts secrets, deduplicates, updates FTS5, recompiles core.md, and commits to local git."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "Concise descriptive title."},
                "content": {"type": "string", "description": "Structured Markdown body (facts, rules, decisions, learnings)."},
                "kind": {
                    "type": "string",
                    "enum": list(VALID_KINDS),
                    "description": "Category: preference, rule, tip, project, decision, failure, playbook, or episode.",
                },
                "scope": {"type": "string", "description": "'global' or absolute project/cwd path."},
                "tags": {"type": "array", "items": {"type": "string"}, "description": "Search tags."},
                "keywords": {"type": "array", "items": {"type": "string"}, "description": "Key identifiers, symbols, or filenames."},
                "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
                "verified_state": {
                    "type": "string",
                    "description": "e.g. verified, partial, unverified, recheck_live, recorded.",
                },
                "upsert_key": {
                    "type": "string",
                    "description": "Stable key to update an existing memory on the same topic instead of duplicating.",
                },
                "source_agent": {"type": "string", "description": "Optional agent identifier override."},
            },
            "required": ["title", "content"],
        },
    },
    {
        "name": "memory_update",
        "description": "Update or append new learnings to an existing memory entry by ID.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "Existing memory ID."},
                "content": {"type": "string", "description": "Replacement Markdown body (omit to keep existing)."},
                "append": {"type": "string", "description": "Markdown block to append to the existing body."},
                "title": {"type": "string"},
                "scope": {"type": "string"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "keywords": {"type": "array", "items": {"type": "string"}},
                "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
                "verified_state": {"type": "string"},
            },
            "required": ["id"],
        },
    },
    {
        "name": "memory_forget",
        "description": "Archive (soft-delete) an outdated or incorrect memory entry while preserving Git audit history.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "Memory ID to archive."},
                "reason": {"type": "string", "description": "Why this memory is being archived."},
            },
            "required": ["id"],
        },
    },
    {
        "name": "memory_status",
        "description": "Return shared memory store statistics, entry counts by kind/agent, and latest updates.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def _as_bool(val: Any, default: bool) -> bool:
    if val is None:
        return default
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return bool(val)
    if isinstance(val, str):
        low = val.strip().lower()
        if low in ("false", "0", "no", "off", ""):
            return False
        if low in ("true", "1", "yes", "on"):
            return True
    return default


def _as_int(val: Any, default: int, min_v: int, max_v: int) -> int:
    if val is None or val == "":
        return default
    try:
        parsed = int(val)
    except (TypeError, ValueError):
        return default
    return max(min_v, min(parsed, max_v))


class _HotReloadManager:
    """Watches store/log/obsidian modules and reloads them when updated on disk."""

    def __init__(self) -> None:
        self._watched = {
            "log_util": HARNESS_DIR / "log_util.py",
            "obsidian_sync": HARNESS_DIR / "obsidian_sync.py",
            "store": HARNESS_DIR / "store.py",
        }
        self._mtimes: Dict[str, int] = self._snapshot_mtimes()
        self._server_path = pathlib.Path(__file__).resolve()
        self._server_start_mtime_ns = self._get_mtime_ns(self._server_path)
        self.started_at = log_util.now_iso()
        self.pid = os.getpid()

    @staticmethod
    def _get_mtime_ns(path: pathlib.Path) -> int:
        try:
            return path.stat().st_mtime_ns
        except OSError:
            return 0

    def _snapshot_mtimes(self) -> Dict[str, int]:
        return {name: self._get_mtime_ns(path) for name, path in self._watched.items()}

    def is_server_code_stale(self) -> bool:
        cur = self._get_mtime_ns(self._server_path)
        return bool(cur and self._server_start_mtime_ns and cur != self._server_start_mtime_ns)

    def maybe_reload(
        self,
        current_store: SharedMemoryStore,
        root: Optional[pathlib.Path],
        agent: str,
    ) -> SharedMemoryStore:
        latest = self._snapshot_mtimes()
        changed = [name for name, mtime in latest.items() if mtime and mtime != self._mtimes.get(name)]
        if not changed:
            return current_store

        old_state_dir = current_store.state_dir
        try:
            current_store.close()
            for mod_name in ("log_util", "obsidian_sync", "store"):
                if mod_name in sys.modules:
                    importlib.reload(sys.modules[mod_name])
            new_store_mod = sys.modules["store"]
            new_store = new_store_mod.SharedMemoryStore(root)
            new_store.ensure_initialized(init_git=True)
            self._mtimes = latest
            log_util.log_event(
                new_store.state_dir,
                log_util.MCP_LOG,
                {
                    "agent": agent,
                    "event": "hot_reload",
                    "changed_modules": changed,
                },
            )
            return new_store
        except Exception as exc:
            log_util.log_error(
                old_state_dir,
                component="mcp_server",
                agent=agent,
                message="Hot-reload failed; continuing with previous module state",
                exc=exc,
                context={"changed_modules": changed},
            )
            return current_store


class SharedMemoryMCPServer:
    def __init__(
        self,
        store: SharedMemoryStore,
        default_agent: str = "mcp",
        root: Optional[pathlib.Path] = None,
        reloader: Optional[_HotReloadManager] = None,
    ):
        self.store = store
        self.default_agent = default_agent
        self.root = root
        self.reloader = reloader or _HotReloadManager()

    def _check_reload(self) -> None:
        self.store = self.reloader.maybe_reload(self.store, self.root, self.default_agent)

    def handle_request(self, req: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        method = req.get("method")
        req_id = req.get("id")
        params = req.get("params")
        if not isinstance(params, dict):
            params = {}

        if req_id is None:
            return None

        try:
            if method == "initialize":
                proto = params.get("protocolVersion") or "2024-11-05"
                return self._ok(
                    req_id,
                    {
                        "protocolVersion": proto,
                        "capabilities": {
                            "tools": {"listChanged": False},
                            "resources": {"subscribe": False, "listChanged": False},
                        },
                        "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                    },
                )
            if method == "ping":
                return self._ok(req_id, {})
            if method == "tools/list":
                return self._ok(req_id, {"tools": TOOLS})
            if method == "tools/call":
                self._check_reload()
                name = params.get("name")
                args = params.get("arguments")
                if args is None:
                    args = {}
                if not isinstance(args, dict):
                    err_txt = json.dumps({"error": "Tool 'arguments' must be an object."}, ensure_ascii=False)
                    log_util.log_error(
                        self.store.state_dir,
                        component="mcp_server",
                        agent=self.default_agent,
                        message="Invalid tool arguments type",
                        context={"tool": name, "args_type": type(args).__name__},
                        level="WARNING",
                    )
                    return self._ok(req_id, {"content": [{"type": "text", "text": err_txt}], "isError": True})

                result_text, is_error = self._call_tool(str(name or ""), args)
                return self._ok(
                    req_id,
                    {
                        "content": [{"type": "text", "text": result_text}],
                        "isError": is_error,
                    },
                )
            if method == "resources/list":
                return self._ok(
                    req_id,
                    {
                        "resources": [
                            {
                                "uri": "memory://core",
                                "name": "Shared Memory Core Brief",
                                "description": "Compact always-fresh summary of user profile, preferences, tips, and recent memories.",
                                "mimeType": "text/markdown",
                            }
                        ]
                    },
                )
            if method == "resources/read":
                self._check_reload()
                uri = params.get("uri")
                if uri == "memory://core":
                    text = self.store.get_context()
                    return self._ok(
                        req_id,
                        {"contents": [{"uri": uri, "mimeType": "text/markdown", "text": text}]},
                    )
                return self._err(req_id, -32602, f"Unknown resource URI: {uri}")

            return self._err(req_id, -32601, f"Method not found: {method}")
        except Exception as exc:
            log_util.log_error(
                self.store.state_dir,
                component="mcp_server",
                agent=self.default_agent,
                message=f"JSON-RPC method '{method}' failed",
                exc=exc,
                context={"method": method},
            )
            return self._err(req_id, -32000, f"{type(exc).__name__}: {exc}")

    def _call_tool(self, name: str, args: Dict[str, Any]) -> Tuple[str, bool]:
        started = time.monotonic()
        ok = True
        err_type: Optional[str] = None
        try:
            if name == "memory_get_context":
                text = self.store.get_context(
                    cwd=args.get("cwd"),
                    query=args.get("query"),
                    max_bytes=_as_int(args.get("max_bytes"), 12_000, 512, 64_000),
                )
                return text, False

            if name == "memory_search":
                include_body = _as_bool(args.get("include_body"), False)
                compact = _as_bool(args.get("compact"), True)
                include_rollouts = _as_bool(args.get("include_rollouts"), True)
                rows = self.store.search(
                    query=str(args.get("query") or ""),
                    cwd=args.get("cwd"),
                    kind=args.get("kind"),
                    limit=_as_int(args.get("limit"), 8, 1, 30),
                    include_rollouts=include_rollouts,
                    include_body=include_body,
                )
                if compact:
                    slim = []
                    for r in rows:
                        item: Dict[str, Any] = {
                            "id": r["id"],
                            "title": r["title"],
                            "kind": r["kind"],
                            "scope": r["scope"],
                            "updated": (r.get("updated_at") or "")[:10],
                            "score": r.get("score"),
                            "snippet": r.get("snippet") or r.get("preview") or "",
                        }
                        if r.get("keywords"):
                            item["keywords"] = r["keywords"][:8]
                        if r.get("tags"):
                            item["tags"] = r["tags"]
                        if include_body:
                            item["body"] = r.get("body", "")
                        slim.append(item)
                    return json.dumps(slim, ensure_ascii=False, separators=(",", ":")), False
                return json.dumps(rows, ensure_ascii=False, indent=2), False

            if name == "memory_read":
                ids = args.get("ids")
                if isinstance(ids, list) and ids:
                    entries = self.store.read_many([str(x) for x in ids[:10]])
                    if not entries:
                        ok = False
                        err_type = "NotFound"
                        log_util.log_error(
                            self.store.state_dir,
                            component="mcp_server",
                            agent=self.default_agent,
                            message="memory_read(ids) found no matching entries",
                            context={"ids": ids[:10]},
                            level="WARNING",
                        )
                        return json.dumps({"error": "No matching memories found."}, ensure_ascii=False), True
                    return json.dumps(entries, ensure_ascii=False, separators=(",", ":")), False
                entry_id = args.get("id")
                if not entry_id:
                    ok = False
                    err_type = "ValidationError"
                    log_util.log_error(
                        self.store.state_dir,
                        component="mcp_server",
                        agent=self.default_agent,
                        message="memory_read called without 'id' or 'ids'",
                        level="WARNING",
                    )
                    return json.dumps({"error": "Provide 'id' or 'ids'."}, ensure_ascii=False), True
                entry = self.store.read(str(entry_id))
                if not entry:
                    ok = False
                    err_type = "NotFound"
                    log_util.log_error(
                        self.store.state_dir,
                        component="mcp_server",
                        agent=self.default_agent,
                        message=f"memory_read entry not found: {entry_id}",
                        context={"id": entry_id},
                        level="WARNING",
                    )
                    return json.dumps({"error": f"Memory not found: {entry_id}"}, ensure_ascii=False), True
                return json.dumps(entry, ensure_ascii=False, indent=2), False

            if name == "memory_save":
                title = args.get("title")
                content = args.get("content")
                if not isinstance(title, str) or not title.strip() or not isinstance(content, str) or not content.strip():
                    ok = False
                    err_type = "ValidationError"
                    log_util.log_error(
                        self.store.state_dir,
                        component="mcp_server",
                        agent=self.default_agent,
                        message="memory_save requires non-empty string 'title' and 'content'",
                        context={"args": args},
                        level="WARNING",
                    )
                    return json.dumps({"error": "Both 'title' and 'content' must be non-empty strings."}, ensure_ascii=False), True
                res = self.store.save(
                    title=title,
                    content=content,
                    kind=str(args.get("kind") or "episode"),
                    scope=str(args.get("scope") or "global"),
                    source_agent=str(args.get("source_agent") or self.default_agent),
                    tags=args.get("tags") or [],
                    keywords=args.get("keywords") or [],
                    confidence=str(args.get("confidence") or "medium"),
                    verified_state=str(args.get("verified_state") or "recorded"),
                    upsert_key=args.get("upsert_key"),
                )
                return json.dumps(res, ensure_ascii=False, indent=2), False

            if name == "memory_update":
                entry_id = args.get("id")
                if not isinstance(entry_id, str) or not entry_id.strip():
                    ok = False
                    err_type = "ValidationError"
                    log_util.log_error(
                        self.store.state_dir,
                        component="mcp_server",
                        agent=self.default_agent,
                        message="memory_update requires non-empty string 'id'",
                        context={"args": args},
                        level="WARNING",
                    )
                    return json.dumps({"error": "Provide non-empty string 'id'."}, ensure_ascii=False), True
                res = self.store.update(
                    entry_id=entry_id,
                    content=args.get("content"),
                    append=args.get("append"),
                    title=args.get("title"),
                    scope=args.get("scope"),
                    tags=args.get("tags"),
                    keywords=args.get("keywords"),
                    confidence=args.get("confidence"),
                    verified_state=args.get("verified_state"),
                    source_agent=self.default_agent,
                )
                return json.dumps(res, ensure_ascii=False, indent=2), False

            if name == "memory_forget":
                entry_id = args.get("id")
                if not isinstance(entry_id, str) or not entry_id.strip():
                    ok = False
                    err_type = "ValidationError"
                    log_util.log_error(
                        self.store.state_dir,
                        component="mcp_server",
                        agent=self.default_agent,
                        message="memory_forget requires non-empty string 'id'",
                        context={"args": args},
                        level="WARNING",
                    )
                    return json.dumps({"error": "Provide non-empty string 'id'."}, ensure_ascii=False), True
                res = self.store.forget(
                    entry_id=entry_id,
                    reason=str(args.get("reason") or ""),
                    source_agent=self.default_agent,
                )
                return json.dumps(res, ensure_ascii=False, indent=2), False

            if name == "memory_status":
                st = self.store.status()
                st["server_pid"] = self.reloader.pid
                st["server_agent"] = self.default_agent
                st["server_started_at"] = self.reloader.started_at
                st["server_code_stale"] = self.reloader.is_server_code_stale()
                return json.dumps(st, ensure_ascii=False, indent=2), False

            ok = False
            err_type = "UnknownTool"
            log_util.log_error(
                self.store.state_dir,
                component="mcp_server",
                agent=self.default_agent,
                message=f"Unknown tool requested: {name}",
                context={"tool": name},
                level="WARNING",
            )
            return json.dumps({"error": f"Unknown tool: {name}"}, ensure_ascii=False), True
        except Exception as exc:
            ok = False
            err_type = type(exc).__name__
            log_util.log_error(
                self.store.state_dir,
                component="mcp_server",
                agent=self.default_agent,
                message=f"Tool '{name}' failed",
                exc=exc,
                context={"tool": name, "args": args},
            )
            return json.dumps({"error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False), True
        finally:
            duration_ms = round((time.monotonic() - started) * 1000.0, 2)
            event_rec: Dict[str, Any] = {
                "agent": self.default_agent,
                "tool": name,
                "ok": ok,
                "duration_ms": duration_ms,
            }
            if err_type:
                event_rec["error_type"] = err_type
            log_util.log_event(self.store.state_dir, log_util.MCP_LOG, event_rec)

    @staticmethod
    def _ok(req_id: Any, result: Dict[str, Any]) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    @staticmethod
    def _err(req_id: Any, code: int, message: str) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def read_message(
    stdin_buf,
    state_dir: Optional[pathlib.Path] = None,
    agent: str = "mcp",
) -> Tuple[Optional[Dict[str, Any]], str]:
    """Read either a Content-Length framed message or a single NDJSON line."""
    while True:
        line = stdin_buf.readline()
        if not line:
            return None, "ndjson"
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.lower().startswith(b"content-length:"):
            raw_len = stripped.split(b":", 1)[1].strip()
            try:
                length = int(raw_len)
            except ValueError as exc:
                if state_dir:
                    log_util.log_error(
                        state_dir,
                        component="mcp_server",
                        agent=agent,
                        message="Invalid Content-Length header",
                        exc=exc,
                        context={"header": raw_len.decode("utf-8", errors="replace")},
                        level="WARNING",
                    )
                # Drain header block safely
                while True:
                    hdr = stdin_buf.readline()
                    if not hdr or hdr in (b"\r\n", b"\n"):
                        break
                continue

            while True:
                hdr = stdin_buf.readline()
                if not hdr or hdr in (b"\r\n", b"\n"):
                    break

            if length < 0 or length > MAX_CONTENT_LENGTH:
                if state_dir:
                    log_util.log_error(
                        state_dir,
                        component="mcp_server",
                        agent=agent,
                        message=f"Out-of-bounds Content-Length: {length}",
                        level="WARNING",
                    )
                continue

            body = stdin_buf.read(length)
            if not body:
                return None, "lsp"
            try:
                return json.loads(body.decode("utf-8")), "lsp"
            except (UnicodeDecodeError, ValueError) as exc:
                if state_dir:
                    log_util.log_error(
                        state_dir,
                        component="mcp_server",
                        agent=agent,
                        message="Failed to decode LSP JSON payload",
                        exc=exc,
                        level="WARNING",
                    )
                continue
        try:
            return json.loads(stripped.decode("utf-8")), "ndjson"
        except (UnicodeDecodeError, ValueError) as exc:
            if state_dir:
                log_util.log_error(
                    state_dir,
                    component="mcp_server",
                    agent=agent,
                    message="Failed to decode NDJSON line",
                    exc=exc,
                    context={"line_preview": stripped[:120].decode("utf-8", errors="replace")},
                    level="WARNING",
                )
            continue


def write_message(stdout_buf, msg: Dict[str, Any], framing: str) -> None:
    payload = json.dumps(msg, ensure_ascii=False).encode("utf-8")
    if framing == "lsp":
        header = f"Content-Length: {len(payload)}\r\n\r\n".encode("ascii")
        stdout_buf.write(header + payload)
    else:
        stdout_buf.write(payload + b"\n")
    stdout_buf.flush()


def main() -> None:
    parser = argparse.ArgumentParser(description="Shared Memory MCP Server")
    parser.add_argument(
        "--agent",
        default="mcp",
        help="Default source agent tag (e.g. antigravity, codex, devin, claude-code, cursor)",
    )
    parser.add_argument("--root", default=None, help="Optional override for memory store root")
    args = parser.parse_args()

    root_path = pathlib.Path(args.root) if args.root else None
    store = SharedMemoryStore(root_path)
    store.ensure_initialized(init_git=True)
    reloader = _HotReloadManager()
    server = SharedMemoryMCPServer(store, default_agent=args.agent, root=root_path, reloader=reloader)

    log_util.log_event(
        store.state_dir,
        log_util.MCP_LOG,
        {"agent": args.agent, "event": "server_start", "version": SERVER_VERSION},
    )

    stdin_buf = sys.stdin.buffer
    stdout_buf = sys.stdout.buffer

    try:
        while True:
            req, framing = read_message(stdin_buf, state_dir=server.store.state_dir, agent=args.agent)
            if req is None:
                break
            if not isinstance(req, dict):
                continue
            reply = server.handle_request(req)
            if reply is not None:
                write_message(stdout_buf, reply, framing)
    except BrokenPipeError:
        pass
    except Exception as exc:
        log_util.log_error(
            server.store.state_dir,
            component="mcp_server",
            agent=args.agent,
            message="Fatal error in MCP server loop",
            exc=exc,
            mirror_stderr=True,
        )
        raise
    finally:
        log_util.log_event(
            server.store.state_dir,
            log_util.MCP_LOG,
            {"agent": args.agent, "event": "server_stop"},
        )
        server.store.close()


if __name__ == "__main__":
    main()
