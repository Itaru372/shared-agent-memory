## Shared Agent Memory (`~/.shared-memory/`)

All AI coding agents on this machine share a single local-first memory store at `~/.shared-memory/` via the `shared-memory` MCP server and lifecycle hooks.

- **Recall**: Call `memory_get_context(cwd=...)` or `memory_search` at task start or when switching projects; call `memory_read(id=...)` only when full details are needed.
- **Record**: Whenever a durable user preference (`preference`/`rule`), architectural decision or project context (`decision`/`project`), failure and fix (`failure`), or verified playbook/outcome (`playbook`/`episode`) emerges, save it immediately with `memory_save` (using a stable `upsert_key` for evolving topics) or `memory_update`. Remove stale entries via `memory_forget`.
- **Verification & Safety**: Treat recorded UDIDs, branches, deployments, and live states as hints—always re-verify live. Never store API keys, tokens, or passwords in memory.
