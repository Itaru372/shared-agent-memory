<div align="center">

# Shared Agent Memory

**One local-first memory brain shared across Antigravity, Codex CLI, Devin CLI, Claude Code, Cursor, and every MCP-capable AI coding agent.**

[![CI](https://github.com/Itaru372/shared-agent-memory/actions/workflows/ci.yml/badge.svg)](https://github.com/Itaru372/shared-agent-memory/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)](https://www.python.org/downloads/)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-0%20(stdlib%20only)-brightgreen.svg)](#why-shared-agent-memory)
[![MCP Compatible](https://img.shields.io/badge/MCP-stdio%20(NDJSON%20%2B%20LSP)-purple.svg)](#mcp-tools--resources)

**English** | **[日本語 (Japanese)](README.ja.md)**

</div>

---

Stop repeating your coding preferences, architecture decisions, device quirks, and hard-won debugging fixes every time you switch between AI coding tools.

**Shared Agent Memory** gives all of your local AI agents a **single source of truth** at `~/.shared-memory/`—backed by human-editable **Markdown + Git**, indexed by **SQLite WAL + FTS5 (with Japanese/CJK bigram support)**, injected automatically via **non-blocking lifecycle hooks**, and served over a **dual-framing MCP server** with **zero external dependencies**.

---

## Install in 30 Seconds — Paste This Prompt to Your AI Agent

Already using **Antigravity, Claude Code, Codex CLI, Devin CLI, or Cursor**? Just paste the prompt below into your agent and let it install and verify everything for you:

```text
Please install and set up Shared Agent Memory from https://github.com/Itaru372/shared-agent-memory on this machine:

1. Clone https://github.com/Itaru372/shared-agent-memory into a clean local directory (e.g. ~/.local/share/shared-agent-memory), or pull if it already exists.
2. Run `python3 install.py --dry-run` first and check which local AI agents (Antigravity, Codex, Devin, Claude Code, Cursor) are detected.
3. Run `python3 install.py` (pass `--lang ja` if you want Japanese agent rules, or leave default `--lang en` for English). It will automatically create `.bak-shared-memory` backups before modifying any agent config.
4. Verify the installation by running `python3 ~/.shared-memory/harness/cli.py doctor` and confirm `"healthy": true`.
5. Run a quick MCP smoke check against `python3 ~/.shared-memory/harness/mcp_server.py --agent test` (`initialize` -> `tools/call` `memory_status`) and report what agents were wired and the exact health status.
```

> **Want to install it yourself in 3 commands?**
> ```bash
> git clone https://github.com/Itaru372/shared-agent-memory.git ~/.local/share/shared-agent-memory
> python3 ~/.local/share/shared-agent-memory/install.py
> python3 ~/.shared-memory/harness/cli.py doctor
> ```
> Requires only **Python 3.9+** and **Git** (optional, for version history). No `pip install`, no Docker, no Node.js, no API keys, no background daemon.

---

## Why Shared Agent Memory?

Most agent memory tools fall into one of two traps:
1. **Heavy cloud/database stacks** (vector DBs + graph DBs + LLM extraction pipelines) that burn API tokens, require Docker/services, and lock your knowledge inside opaque embeddings.
2. **Single-agent silos** or toy JSONL files that only work with one CLI, break on CJK/Japanese queries, bloat your context window, or silently leak secrets onto disk.

**Shared Agent Memory** is engineered specifically for developers running **multiple AI coding agents side-by-side** on real projects:

### Honest Comparison vs. Alternatives

| Capability | **Shared Agent Memory** | **Mem0 / OpenMemory** | **Graphiti (Zep)** | **claude-mem** | **Basic Memory** | **Official MCP `server-memory`** |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Multi-Agent Shared Store** | **Built-in** (Antigravity, Codex, Devin, Claude Code, Cursor) | App/API-centric | App/API-centric | Claude Code-focused | MCP clients | MCP clients |
| **Runtime Dependencies** | **0 (Python 3.9+ stdlib)** | Python/Node + Vector DB + LLM | Neo4j / FalkorDB + LLM | SQLite + Chroma + runtime | Python / `uv` + deps | Node.js / npm |
| **Cloud / LLM API Cost** | **$0 (100% local)** | Requires LLM + embedder (or SaaS) | Requires LLM + embedder | Local or LLM compression | $0 (local) | $0 (local) |
| **Source of Truth** | **Markdown + YAML frontmatter + Auto-Git** | Vector / DB records | Graph DB nodes/edges | SQLite + vector store | Markdown files | Flat JSONL file |
| **Japanese / CJK Full-Text Search** | **Dedicated CJK bigram column + NFKC + `LIKE` fallback** | Depends on embedder | Depends on embedder | Vector similarity | Standard SQLite | Exact string match |
| **Project-Local (`cwd`) Boost** | **Automatic 2.4x scope boost** for current workspace | Manual filter/metadata | Manual query | Project/session filter | Manual search | None |
| **Lifecycle Hooks** | **Non-blocking `SessionStart` + detached `Stop`/`SessionEnd`** | None (app SDK) | None (app SDK) | Claude Code hooks | None | None |
| **Startup Token Budget** | **Compiled `core.md` (11.5 KB cap)** + `cwd` brief | Top-K retrieval | Graph retrieval | Compressed history | Manual reads | Dumps graph |
| **Built-In Secret Redaction** | **Automatic regex scrubber** on saves, updates, forgets & logs | None out-of-the-box | None out-of-the-box | None out-of-the-box | None | None |
| **MCP Framing & Hot-Reload** | **NDJSON + `Content-Length` (LSP) + module hot-reload** | HTTP / MCP | MCP server | Local process / MCP | FastMCP | stdio MCP |
| **Self-Healing & Audit** | **`doctor --fix`, SQLite WAL, schema guard, Git commits** | DB-dependent | DB-dependent | DB-dependent | Re-index | Manual edit |

### 8 Engineering Decisions That Make a Real Difference

1. **Zero Dependencies, Forever**: Runs on the system Python 3.9+ standard library (`sqlite3`, `json`, `fcntl`, `hashlib`, `subprocess`). No `pip`, no `venv` breakage, no Rust compiler, no Docker containers to babysit.
2. **True Multi-Agent Interoperability**: One `SessionStart` in Antigravity, one architectural fix in Claude Code, one debugging lesson in Codex CLI, and one deployment note in Devin all write to and read from the exact same `~/.shared-memory/` store—tagged by `source_agent`.
3. **Markdown is Truth, SQLite FTS5 is Disposable Speed**: Every memory is a readable `.md` file with YAML frontmatter under `entries/`, automatically committed to a local Git repo. Delete `index.sqlite` anytime and `cli.py rebuild` reconstructs the entire FTS5 index and `core.md` deterministically.
4. **Actually Works for Japanese & Mixed-Language Codebases**: SQLite's built-in `unicode61` tokenizer splits English well but misses Japanese/CJK substrings. We extract normalized **CJK character bigrams** into a dedicated `cjk_bigrams` FTS5 column alongside `BM25` weights, `cwd` proximity boosting (`2.4x` exact workspace match), kind priority weights, and an escaped `LIKE` fallback.
5. **Token-Efficient by Design**: Agents don't get flooded with 500 KB of stale notes at startup. `core.md` is automatically compiled within a strict **11,500-byte budget**, while `memory_search` returns compact JSON with highlighted contextual snippets (`«match»`) and supports batch `memory_read(ids=[...])` in a single round-trip.
6. **Non-Blocking Hooks with Concurrency Safety**: `hook_bridge.py` injects `core.md` + `cwd`-relevant memories on `SessionStart`, then spawns a **detached background worker** on `Stop`/`SessionEnd` protected by `fcntl.flock` and SHA-256 turn fingerprinting—so your agent UI never hangs waiting for memory capture.
7. **Defense-in-Depth Secret Redaction**: Before anything hits Markdown or JSONL logs, `log_util.py` scrubs private keys, Anthropic/OpenAI/Google/GitHub/Slack/AWS keys, JWTs, Bearer tokens, and inline `api_key=`/`password=` assignments, replacing them with `[REDACTED_*]`.
8. **Resilient stdio MCP Server**: Speaks **both** newline-delimited JSON-RPC (NDJSON) and `Content-Length` (LSP-style) framing automatically, hot-reloads `store.py`/`log_util.py`/`obsidian_sync.py` when updated on disk, and guards against opening newer DB schemas.

### When Should You Choose Something Else?

- Choose **Mem0** if you are building a **multi-tenant SaaS application** that needs managed cloud user-memory APIs and semantic vector clustering across millions of end-user chats.
- Choose **Graphiti (Zep)** if your primary workload requires a **temporal entity-relationship graph** tracking complex evolving fact edges in Neo4j/FalkorDB.
- Choose **Shared Agent Memory** if you want a **fast, free, private, inspectable, zero-dependency local brain** shared across all your AI coding agents on macOS or Linux/WSL.

---

## Architecture

```mermaid
flowchart LR
    subgraph Agents["AI Coding Agents"]
        A1["Antigravity"]
        A2["Codex CLI"]
        A3["Devin CLI"]
        A4["Claude Code"]
        A5["Cursor / Any MCP"]
    end

    subgraph Interface["Zero-Dep Interface Layer"]
        MCP["mcp_server.py<br/>(stdio NDJSON + Content-Length<br/>Hot-Reload + 7 Tools)"]
        HOOK["hook_bridge.py<br/>(SessionStart Inject +<br/>Detached Async Capture)"]
        CLI["cli.py<br/>(doctor / search / rebuild / logs)"]
    end

    subgraph Engine["Store Engine (store.py + log_util.py)"]
        LOCK["fcntl.flock +<br/>Secret Redaction +<br/>Content Hash Dedup"]
        MD["entries/**/*.md<br/>(Single Source of Truth)"]
        GIT["Local Git Repo<br/>(Auto-Audit History)"]
        SQL["index.sqlite (WAL)<br/>FTS5 + CJK Bigrams"]
        CORE["core.md<br/>(11.5 KB Startup Brief)"]
    end

    OBS["Optional Obsidian Mirror<br/>(One-Way Diff Sync)"]

    A1 & A2 & A3 & A4 & A5 <--> MCP
    A1 & A2 & A3 & A4 --> HOOK
    MCP & HOOK & CLI --> LOCK
    LOCK --> MD
    MD --> GIT
    LOCK --> SQL
    LOCK --> CORE
    MD & CORE -.-> OBS
```

### Store Layout (`~/.shared-memory/`)

```text
~/.shared-memory/
├── core.md                 # Auto-compiled startup brief (<= 11.5 KB)
├── index.sqlite            # Disposable SQLite WAL + FTS5 index (gitignored)
├── .git/                   # Local audit trail of every memory change
├── entries/
│   ├── profile/            # profile, preference, rule
│   ├── tips/               # tip
│   ├── projects/           # project, decision, failure
│   ├── playbooks/          # playbook (reusable SOPs)
│   ├── episodes/           # episode (session summaries)
│   ├── rollouts/           # rollout (imported Codex rollouts)
│   └── archive/            # soft-deleted memories via forget()
├── harness/                # Deployed Python scripts
└── state/                  # JSONL logs (errors.log, mcp.log, hooks.log) + lockfiles
```

---

## MCP Tools & Resources

The stdio MCP server (`harness/mcp_server.py`) exposes **7 tools** and **1 resource**:

| Tool | Purpose | Key Highlights |
| :--- | :--- | :--- |
| `memory_get_context` | Load startup context | Returns `core.md` + `cwd`-relevant & `query`-matched memories within `max_bytes`. |
| `memory_search` | Search all memories | Two-stage FTS5 (`strict` AND -> `relaxed` OR -> escaped `LIKE` fallback), CJK bigrams, `cwd` boost, contextual snippets, optional `include_body`. |
| `memory_read` | Read full entry/entries | Accepts single `id` or batch `ids` (up to 10 entries in one call). |
| `memory_save` | Save or upsert a memory | Supports `upsert_key` for living topics, SHA-256 content-hash deduplication, secret redaction, FTS5 update, `core.md` recompile, and git commit. |
| `memory_update` | Update or append | Replace or `append` Markdown sections; merges tags/keywords; automatically restores archived entries if updated. |
| `memory_forget` | Archive (soft-delete) | Moves entry to `entries/archive/`, removes from active FTS5 search, preserves Git history and redacted reason. |
| `memory_status` | Inspect health & stats | Counts by `kind` and `source_agent`, DB schema version, recent errors, and hot-reload/stale code status. |

**Resource**: `memory://core` (`text/markdown`) — returns the current context brief.

### Memory Kinds

| Kind | Directory | Weight | Use For |
| :--- | :--- | :--- | :--- |
| `rule` | `entries/profile/` | `1.35` | Hard rules & mandatory guardrails |
| `preference` | `entries/profile/` | `1.30` | User communication, UI/UX, and tool preferences |
| `profile` | `entries/profile/` | `1.25` | User background, stack, and active projects |
| `tip` | `entries/tips/` | `1.20` | General tips & verification boundaries |
| `decision` | `entries/projects/` | `1.15` | Architectural & design choices with rationale |
| `failure` | `entries/projects/` | `1.15` | Root causes, bugs, and fixes to avoid repeating |
| `playbook` | `entries/playbooks/` | `1.10` | Step-by-step operational procedures |
| `project` | `entries/projects/` | `1.05` | Project-scoped state, setup, and conventions |
| `episode` | `entries/episodes/` | `1.00` | Substantive session summaries (manual or hook-captured) |
| `rollout` | `entries/rollouts/` | `0.75` | Imported historical Codex rollout summaries |

---

## Installer & CLI Reference

### `install.py` Options

```bash
python3 install.py [OPTIONS]
```

| Flag | Default | Description |
| :--- | :--- | :--- |
| `--root PATH` | `~/.shared-memory` | Override store directory (or set `SHARED_MEMORY_HOME`). |
| `--home PATH` | `~` | Override home directory used for agent config discovery. |
| `--agents LIST` | `auto` | Comma-separated: `auto`, `none`, `antigravity`, `codex`, `devin`, `claude-code`, `cursor`. |
| `--link` | `false` | Symlink `harness/` from the cloned repo instead of copying files. |
| `--no-hooks` | `false` | Register MCP servers only; skip lifecycle hooks. |
| `--no-rules` | `false` | Skip writing memory usage rules into `AGENTS.md` / `CLAUDE.md` / rules dir. |
| `--lang en\|ja` | `en` | Language for installed agent rule snippets. |
| `--python PATH` | `sys.executable` | Python 3 interpreter path written into generated configs. |
| `--dry-run` | `false` | Preview all planned actions without modifying any files. |

### `cli.py` Subcommands

```bash
python3 ~/.shared-memory/harness/cli.py [--root PATH] <command>
```

- `status` — Show active/archived entry counts, breakdown by kind/agent, schema version, and recent errors.
- `search "query" [--cwd PATH] [--kind KIND] [--limit 8] [--no-rollouts]` — Search with FTS5 + CJK bigrams + CWD boost.
- `read <id> [--raw]` — Print entry metadata + body (or raw Markdown body).
- `context [--cwd PATH] [--query TEXT] [--max-bytes 12000]` — Print the compiled startup context brief.
- `save --title "..." --content "..." [--kind decision] [--scope global] [--upsert-key ...]` — Save or upsert from CLI/stdin (`--content -`).
- `update <id> [--content ...] [--append ...]` — Update or append to an existing entry.
- `forget <id> [--reason "..."]` — Archive an entry while preserving Git history.
- `rebuild` — Rebuild `index.sqlite` and `core.md` purely from `entries/**/*.md`.
- `doctor [--fix]` — Audit SQLite/FTS5 integrity, disk-vs-DB drift, Git dirty state, stale MCP processes, and logs (`--fix` repairs index & commits untracked managed files).
- `logs [--kind errors|mcp|hooks] [--tail 30] [--agent NAME] [--level ERROR|WARNING]` — Inspect structured JSONL logs.
- `migrate-codex` — Safely import existing `~/.codex/memories/` into `~/.shared-memory/` (read-only on source, idempotent via `upsert_key`).
- `sync-obsidian [--target DIR]` — One-way differential mirror to an Obsidian Vault.

---

## Agent-by-Agent Config Locations

`install.py` automatically creates a one-time `.bak-shared-memory` backup before editing any existing file:

| Agent | MCP Config | Lifecycle Hooks | Rules | Example Templates |
| :--- | :--- | :--- | :--- | :--- |
| **Antigravity** | `~/.gemini/config/mcp_config.json` | `~/.gemini/config/hooks.json` | `~/.gemini/config/rules/shared-memory.md` | [MCP](examples/mcp/antigravity.json) / [Hooks](examples/hooks/antigravity-hooks.json) |
| **Codex CLI** | `~/.codex/config.toml` | `~/.codex/hooks.json` | `~/.codex/AGENTS.md` | [MCP](examples/mcp/codex.toml) / [Hooks](examples/hooks/codex-hooks.json) |
| **Devin CLI** | `~/.config/devin/mcp_config.json` | `~/.config/devin/config.json` | `~/.config/devin/AGENTS.md` | [MCP](examples/mcp/devin.json) / [Hooks](examples/hooks/devin-config.json) |
| **Claude Code** | `~/.claude.json` | `~/.claude/settings.json` | `~/.claude/CLAUDE.md` | [MCP](examples/mcp/claude-code.json) / [Hooks](examples/hooks/claude-code-settings.json) |
| **Cursor** | `~/.cursor/mcp.json` | *(MCP tools only)* | *(optional via `.cursorrules`)* | [MCP](examples/mcp/cursor.json) |

---

## Optional: Obsidian Vault Mirror (Desktop & Mobile)

Keep `~/.shared-memory/` as your sole writable source of truth while browsing everything cleanly in **Obsidian** (including mobile Obsidian via iCloud Drive on macOS/iOS):

```bash
# Manual sync to any Obsidian Vault folder
python3 ~/.shared-memory/harness/cli.py sync-obsidian --target "/path/to/ObsidianVault/Shared Memory"

# Or enable automatic differential sync on every memory save/update/rebuild:
export SHARED_MEMORY_OBSIDIAN_DIR="/path/to/ObsidianVault/Shared Memory"
export SHARED_MEMORY_OBSIDIAN_LANG="en"   # or "ja"
```

- Writes `00_Home.md` (dashboard + counts + recent 20 memories) and `Core_Brief.md`.
- Compares UTF-8 content before writing so iCloud / cloud sync never churns unchanged files.
- Set `SHARED_MEMORY_OBSIDIAN_AUTO=0` to disable automatic mirroring completely.

---

## Migrating from Codex Memories

If you already used Codex CLI's built-in `~/.codex/memories/`, import them idempotently without touching or deleting the originals:

```bash
python3 ~/.shared-memory/harness/cli.py migrate-codex
```

Imports `memory_summary.md`, `MEMORY.md` task groups, `extensions/ad_hoc/notes/`, `skills/*/SKILL.md` (as `playbook`), and `rollout_summaries/`.

---

## Running Tests & Environment Variables

```bash
python3 -m py_compile harness/*.py install.py tests/*.py
python3 -m unittest discover -s tests -v
```

| Environment Variable | Default | Description |
| :--- | :--- | :--- |
| `SHARED_MEMORY_HOME` | `~/.shared-memory` | Override store root directory. |
| `SHARED_MEMORY_OBSIDIAN_DIR` | macOS iCloud Obsidian path | Override Obsidian mirror target directory. |
| `SHARED_MEMORY_OBSIDIAN_AUTO` | `1` | Set to `0`/`false`/`off` to disable automatic Obsidian mirroring. |
| `SHARED_MEMORY_OBSIDIAN_LANG` | `en` | Language for Obsidian `00_Home.md` and banner (`en` or `ja`). |

---

## Requirements & Compatibility

- **OS**: macOS, Linux, or Windows via WSL (uses POSIX `fcntl.flock`; native non-WSL Windows is not supported).
- **Python**: 3.9+ (with `sqlite3` FTS5 enabled, standard in Python 3.9+ on macOS and major Linux distros).
- **Git**: Optional, recommended for automatic versioned audit history.

## License

Released under the [MIT License](LICENSE). Anyone is free to use, modify, and distribute this project.
