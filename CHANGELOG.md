# Changelog

All notable changes to this project will be documented in this file.

## [0.1.0] - 2026-12-06

### Added
- **Local-first Markdown + Git + SQLite FTS5 store** (`harness/store.py`) with zero external dependencies (Python 3.9+ standard library only).
- **CJK-aware full-text search** with Japanese character bigram indexing, `cwd` proximity boost, kind weighting, and safe `LIKE` fallback.
- **Token-budgeted `core.md` compiler** (`CORE_MAX_BYTES = 11,500`) for fast session startup without context bloat.
- **Dual-framing stdio MCP Server** (`harness/mcp_server.py`) supporting both NDJSON and `Content-Length` framing, hot-reloading of store/log modules, and 7 MCP tools (`memory_get_context`, `memory_search`, `memory_read`, `memory_save`, `memory_update`, `memory_forget`, `memory_status`) plus the `memory://core` resource.
- **Non-blocking Lifecycle Hook Bridge** (`harness/hook_bridge.py`) for `SessionStart`, `Stop`, and `SessionEnd` across Antigravity, Codex CLI, Devin CLI, Claude Code, and generic agents, with detached async capture workers and `fcntl` file locking.
- **Built-in secret redaction & structured JSONL logging** (`harness/log_util.py`) scrubbing private keys, API tokens, JWTs, Bearer tokens, and inline credentials before writing memories or logs.
- **Unified CLI & self-healing doctor** (`harness/cli.py`: `status`, `search`, `read`, `context`, `save`, `update`, `forget`, `rebuild`, `doctor --fix`, `logs`, `migrate-codex`, `sync-obsidian`).
- **One-way differential Obsidian Vault mirror** (`harness/obsidian_sync.py`) with iCloud/custom target support and bilingual `00_Home.md` (`en` / `ja`).
- **Zero-dependency installer** (`install.py`) supporting `antigravity`, `codex`, `devin`, `claude-code`, and `cursor` with one-time backups and idempotent re-runs.
- **Bilingual documentation** (`README.md` & `README.ja.md`) with copy-paste one-shot agent setup prompts and competitor comparisons.
