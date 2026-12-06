#!/usr/bin/env python3
"""Unified CLI for ~/.shared-memory (for humans, scripts, and agent hooks)."""

import argparse
import json
import pathlib
import sys

HARNESS_DIR = pathlib.Path(__file__).resolve().parent
if str(HARNESS_DIR) not in sys.path:
    sys.path.insert(0, str(HARNESS_DIR))

from log_util import ERRORS_LOG, HOOKS_LOG, MCP_LOG, log_error, read_recent_logs  # noqa: E402
from store import DEFAULT_ROOT, SharedMemoryStore, VALID_KINDS  # noqa: E402


def cmd_status(args, store: SharedMemoryStore):
    print(json.dumps(store.status(), ensure_ascii=False, indent=2))


def cmd_search(args, store: SharedMemoryStore):
    res = store.search(
        query=args.query or "",
        cwd=args.cwd,
        kind=args.kind,
        limit=args.limit,
        include_rollouts=not args.no_rollouts,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))


def cmd_read(args, store: SharedMemoryStore):
    entry = store.read(args.id)
    if not entry:
        print(json.dumps({"error": f"Not found: {args.id}"}, ensure_ascii=False), file=sys.stderr)
        sys.exit(1)
    if args.raw:
        print(entry["body"])
    else:
        print(json.dumps(entry, ensure_ascii=False, indent=2))


def cmd_context(args, store: SharedMemoryStore):
    print(store.get_context(cwd=args.cwd, query=args.query, max_bytes=args.max_bytes))


def cmd_save(args, store: SharedMemoryStore):
    content = args.content
    if content == "-":
        content = sys.stdin.read()
    res = store.save(
        title=args.title,
        content=content,
        kind=args.kind,
        scope=args.scope,
        source_agent=args.agent,
        tags=[t for t in (args.tags or "").split(",") if t.strip()],
        keywords=[k for k in (args.keywords or "").split(",") if k.strip()],
        confidence=args.confidence,
        verified_state=args.verified,
        upsert_key=args.upsert_key,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))


def cmd_update(args, store: SharedMemoryStore):
    res = store.update(
        entry_id=args.id,
        content=args.content,
        append=args.append,
        title=args.title,
        scope=args.scope,
        tags=[t for t in args.tags.split(",") if t.strip()] if args.tags else None,
        keywords=[k for k in args.keywords.split(",") if k.strip()] if args.keywords else None,
        confidence=args.confidence,
        verified_state=args.verified,
        source_agent=args.agent,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))


def cmd_forget(args, store: SharedMemoryStore):
    res = store.forget(entry_id=args.id, reason=args.reason or "", source_agent=args.agent)
    print(json.dumps(res, ensure_ascii=False, indent=2))


def cmd_rebuild(args, store: SharedMemoryStore):
    res = store.rebuild_index(compile_core=True)
    print(json.dumps(res, ensure_ascii=False, indent=2))


def cmd_doctor(args, store: SharedMemoryStore):
    res = store.doctor(fix=bool(args.fix))
    print(json.dumps(res, ensure_ascii=False, indent=2))


def cmd_logs(args, store: SharedMemoryStore):
    kind_map = {
        "errors": ERRORS_LOG,
        "mcp": MCP_LOG,
        "hooks": HOOKS_LOG,
    }
    filename = kind_map[args.kind]
    rows = read_recent_logs(
        store.state_dir,
        filename=filename,
        tail=args.tail,
        agent=args.agent,
        level=args.level,
    )
    print(json.dumps(rows, ensure_ascii=False, indent=2))


def cmd_migrate_codex(args, store: SharedMemoryStore):
    from migrate_codex import run_migration

    res = run_migration(store_root=store.root)
    print(json.dumps(res, ensure_ascii=False, indent=2))


def cmd_sync_obsidian(args, store: SharedMemoryStore):
    from obsidian_sync import sync_to_obsidian

    res = sync_to_obsidian(store.root, target_dir=pathlib.Path(args.target) if args.target else None)
    print(json.dumps(res, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(prog="shared-memory", description="Shared Memory Harness CLI")
    parser.add_argument("--root", help="Override memory store root directory")
    sub = parser.add_subparsers(dest="command", required=True)

    p_status = sub.add_parser("status", help="Show memory store statistics")
    p_status.set_defaults(func=cmd_status)

    p_search = sub.add_parser("search", help="Search memories (FTS5 + Japanese bigram + CWD boost)")
    p_search.add_argument("query", nargs="?", default="")
    p_search.add_argument("--cwd", default=None)
    p_search.add_argument("--kind", choices=VALID_KINDS, default=None)
    p_search.add_argument("--limit", type=int, default=8)
    p_search.add_argument("--no-rollouts", action="store_true")
    p_search.set_defaults(func=cmd_search)

    p_read = sub.add_parser("read", help="Read full entry by id")
    p_read.add_argument("id")
    p_read.add_argument("--raw", action="store_true")
    p_read.set_defaults(func=cmd_read)

    p_ctx = sub.add_parser("context", help="Generate startup context brief")
    p_ctx.add_argument("--cwd", default=None)
    p_ctx.add_argument("--query", default=None)
    p_ctx.add_argument("--max-bytes", type=int, default=12000)
    p_ctx.set_defaults(func=cmd_context)

    p_save = sub.add_parser("save", help="Save or upsert a memory entry")
    p_save.add_argument("--title", required=True)
    p_save.add_argument("--content", required=True, help="Markdown text or '-' for stdin")
    p_save.add_argument("--kind", choices=VALID_KINDS, default="episode")
    p_save.add_argument("--scope", default="global")
    p_save.add_argument("--agent", default="cli")
    p_save.add_argument("--tags", default="")
    p_save.add_argument("--keywords", default="")
    p_save.add_argument("--confidence", choices=("high", "medium", "low"), default="medium")
    p_save.add_argument("--verified", default="recorded")
    p_save.add_argument("--upsert-key", default=None)
    p_save.set_defaults(func=cmd_save)

    p_upd = sub.add_parser("update", help="Update or append to an existing entry")
    p_upd.add_argument("id")
    p_upd.add_argument("--content", default=None)
    p_upd.add_argument("--append", default=None)
    p_upd.add_argument("--title", default=None)
    p_upd.add_argument("--scope", default=None)
    p_upd.add_argument("--tags", default=None)
    p_upd.add_argument("--keywords", default=None)
    p_upd.add_argument("--confidence", choices=("high", "medium", "low"), default=None)
    p_upd.add_argument("--verified", default=None)
    p_upd.add_argument("--agent", default="cli")
    p_upd.set_defaults(func=cmd_update)

    p_fgt = sub.add_parser("forget", help="Archive (soft-delete) a memory entry")
    p_fgt.add_argument("id")
    p_fgt.add_argument("--reason", default="")
    p_fgt.add_argument("--agent", default="cli")
    p_fgt.set_defaults(func=cmd_forget)

    p_reb = sub.add_parser("rebuild", help="Rebuild SQLite FTS5 index and core.md from Markdown files")
    p_reb.set_defaults(func=cmd_rebuild)

    p_doc = sub.add_parser("doctor", help="Check DB/FTS5/disk/git/MCP health and optionally repair")
    p_doc.add_argument("--fix", action="store_true", help="Rebuild index and git-commit untracked managed files")
    p_doc.set_defaults(func=cmd_doctor)

    p_logs = sub.add_parser("logs", help="Inspect structured shared-memory logs")
    p_logs.add_argument("--kind", choices=("errors", "mcp", "hooks"), default="errors")
    p_logs.add_argument("--tail", type=int, default=30)
    p_logs.add_argument("--agent", default=None)
    p_logs.add_argument("--level", choices=("ERROR", "WARNING"), default=None)
    p_logs.set_defaults(func=cmd_logs)

    p_mig = sub.add_parser("migrate-codex", help="Import existing ~/.codex/memories into ~/.shared-memory")
    p_mig.set_defaults(func=cmd_migrate_codex)

    p_obs = sub.add_parser("sync-obsidian", help="Mirror memories to an Obsidian Vault (iCloud or custom --target)")
    p_obs.add_argument("--target", default=None, help="Override Obsidian vault directory")
    p_obs.set_defaults(func=cmd_sync_obsidian)

    args = parser.parse_args()
    root_path = pathlib.Path(args.root).expanduser().resolve() if args.root else DEFAULT_ROOT.expanduser().resolve()
    store = SharedMemoryStore(root_path)
    try:
        args.func(args, store)
    except Exception as exc:
        log_error(
            store.state_dir,
            component="cli",
            agent=getattr(args, "agent", "cli") or "cli",
            message=f"CLI command '{args.command}' failed",
            exc=exc,
            context={"command": args.command},
        )
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False), file=sys.stderr)
        sys.exit(1)
    finally:
        store.close()


if __name__ == "__main__":
    main()
