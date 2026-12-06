<div align="center">

# Shared Agent Memory

**One local-first memory brain for every AI coding agent.**  
*Record once in any agent. Recall everywhere in milliseconds — zero dependencies, zero API cost, 100% human-owned.*

[![CI](https://github.com/Itaru372/shared-agent-memory/actions/workflows/ci.yml/badge.svg)](https://github.com/Itaru372/shared-agent-memory/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)](https://www.python.org/downloads/)
[![Zero Dependencies](https://img.shields.io/badge/dependencies-stdlib%20only-brightgreen.svg)](#why-shared-agent-memory)
[![MCP](https://img.shields.io/badge/MCP-stdio%20NDJSON%20%2B%20LSP-purple.svg)](#mcp-tools-and-resources)

**English** · [日本語](README.ja.md)

[Quick Start](#quick-start) · [Why Shared Agent Memory](#why-shared-agent-memory) · [Comparison](#comparison) · [Architecture](#architecture) · [MCP Tools](#mcp-tools-and-resources) · [CLI](#installer-and-cli-reference)

</div>

---

## Why Shared Agent Memory

Modern engineering workflows rarely rely on a single AI tool. You might prototype in **Antigravity**, refactor in **Claude Code**, run terminal tasks in **Codex CLI**, delegate background work to **Devin CLI**, and edit in **Cursor**—yet every agent starts with amnesia about what the others already learned.

Existing memory layers force an unnecessary compromise: either **heavy infrastructure** (vector databases, graph engines, Docker containers, recurring LLM API bills, opaque embeddings) or **single-agent silos** that break on non-English queries and bloat your context window.

**Shared Agent Memory** takes a different approach:

- **One Brain Across All Agents**: A single `~/.shared-memory/` store shared seamlessly over MCP and lifecycle hooks. A root cause discovered in Codex CLI is immediately known to Claude Code and Antigravity on the next session start.
- **Zero Infrastructure, Zero Cost**: Written purely in the Python 3.9+ standard library. No `pip install`, no Docker, no vector DB, no background daemon, and no external API keys.
- **Markdown as Truth, SQLite for Speed**: Every memory lives as a readable, Git-versioned Markdown file with YAML frontmatter. SQLite WAL + FTS5 accelerates retrieval—and can be deterministically rebuilt from Markdown at any time.
- **Engineered for Real Daily Coding**: Dedicated Japanese/CJK bigram search, automatic `2.4x` workspace (`cwd`) relevance boosting, a strict `11.5 KB` startup context cap, non-blocking async hooks, and built-in secret redaction.

---

## Quick Start

### Option 1: Agent-Assisted Setup

Paste the following prompt into any MCP-capable coding agent (**Antigravity**, **Claude Code**, **Codex CLI**, **Devin CLI**, or **Cursor**) to clone, configure, and verify the installation automatically:

```text
Install and configure Shared Agent Memory from https://github.com/Itaru372/shared-agent-memory on this machine:

1. Clone https://github.com/Itaru372/shared-agent-memory to ~/.local/share/shared-agent-memory (or run `git pull` if it already exists).
2. Run `python3 ~/.local/share/shared-agent-memory/install.py --dry-run` to inspect detected agents and planned configuration changes.
3. Run `python3 ~/.local/share/shared-agent-memory/install.py` (add `--lang ja` for Japanese rule snippets). Existing configuration files are backed up with a `.bak-shared-memory` suffix before modification.
4. Run `python3 ~/.shared-memory/harness/cli.py doctor` and confirm `"healthy": true`.
5. Run a stdio MCP smoke test (`initialize` -> `tools/call` `memory_status`) against `python3 ~/.shared-memory/harness/mcp_server.py --agent test`, then report the configured agents and health status.
```

### Option 2: Manual Setup

```bash
git clone https://github.com/Itaru372/shared-agent-memory.git ~/.local/share/shared-agent-memory
python3 ~/.local/share/shared-agent-memory/install.py
python3 ~/.shared-memory/harness/cli.py doctor
```

---

## Key Features

- **Cross-Agent Single Source of Truth**: Antigravity, Codex CLI, Devin CLI, Claude Code, Cursor, and custom MCP clients read and write the same `~/.shared-memory/` store with per-entry `source_agent` provenance.
- **Zero External Dependencies**: Runs on Python 3.9+ standard library only (`sqlite3`, `fcntl`, `hashlib`, `json`, `subprocess`). No `pip`, virtualenvs, Docker, Node.js, or external API keys required.
- **Markdown-First Storage & Git Audit Trail**: Every memory is stored as a human-readable `.md` file with YAML frontmatter and committed automatically to a local Git repository. `index.sqlite` is a disposable cache rebuildable via `cli.py rebuild`.
- **CJK-Aware Hybrid Search**: Combines SQLite FTS5 (`unicode61`) with NFKC normalization, a dedicated `cjk_bigrams` column for Japanese/CJK recall, BM25 field weighting, `cwd` scope boosting (`2.4x` for exact workspace match), kind priority weights, and an escaped `LIKE` fallback.
- **Token-Budgeted Startup Context**: Automatically compiles `core.md` within a strict `11,500`-byte cap (`profile`, `rule`, `preference`, `tip`, `playbook`, and recent index). Search results return compact JSON with highlighted contextual snippets (`«match»`) and support batch reads (`memory_read(ids=[...])`).
- **Non-Blocking Lifecycle Hooks**: `hook_bridge.py` handles `SessionStart`, `Stop`, and `SessionEnd` across agent-specific JSON envelopes, spawning a detached worker guarded by `fcntl.flock` and SHA-256 turn fingerprinting so agent sessions never stall.
- **Built-In Secret Redaction**: Automatically scrubs private keys, Anthropic/OpenAI/Google/GitHub/Slack/AWS tokens, JWTs, Bearer headers, and inline `api_key`/`password` assignments into `[REDACTED_*]` placeholders before writing entries or JSONL logs.
- **Dual-Framing MCP Server with Hot-Reload**: Auto-detects NDJSON and LSP-style `Content-Length` framing on stdio, reloads `store.py` / `log_util.py` / `obsidian_sync.py` on disk changes without restarting long-lived sessions, and refuses to open newer DB schema versions.

---

## Comparison

| Dimension | **Shared Agent Memory** | **Mem0 / OpenMemory** | **Graphiti (Zep)** | **claude-mem** | **Basic Memory** | **MCP `server-memory`** |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Target Scope** | Multi-agent local coding workflows | Application & SaaS memory APIs | Temporal knowledge graphs | Claude Code local sessions | Personal Markdown knowledge base | Reference MCP graph implementation |
| **Runtime Dependencies** | Python 3.9+ stdlib only | Vector DB + LLM / SaaS | Neo4j / FalkorDB + LLM | SQLite + Chroma + runtime | Python / `uv` + packages | Node.js / npm |
| **External API Cost** | None (100% local) | LLM + embedding APIs | LLM + embedding APIs | Local or LLM compression | None (local) | None (local) |
| **Source of Truth** | Markdown + YAML + local Git | Vector / relational DB | Graph DB | SQLite + vector store | Markdown files | Single JSONL file |
| **CJK / Japanese Search** | Dedicated CJK bigram index + NFKC + `LIKE` fallback | Embedding-dependent | Embedding-dependent | Embedding-dependent | Standard SQLite | Exact substring |
| **Workspace (`cwd`) Boost** | Automatic (`2.4x` scope boost) | Manual metadata filter | Manual query | Project / session scope | Manual query | None |
| **Lifecycle Hooks** | `SessionStart` + detached async `Stop`/`SessionEnd` | None (SDK-driven) | None (SDK-driven) | Claude Code hooks | None | None |
| **Startup Context Cap** | Compiled `core.md` (`11.5 KB` cap) | Top-K retrieval | Graph retrieval | Compressed summaries | Manual reads | Full graph dump |
| **Secret Redaction** | Built-in regex scrubber (entries + logs) | Not built-in | Not built-in | Not built-in | None | None |
| **MCP Transport & Reload** | stdio (NDJSON + `Content-Length`), hot-reload | HTTP / MCP | MCP server | Local process / MCP | FastMCP | stdio MCP |
| **Integrity & Diagnostics** | `doctor --fix`, SQLite WAL, schema guard | DB-managed | DB-managed | DB-managed | Re-index | Manual |

### Design Trade-Offs and Scope

- **Use Mem0** when building multi-tenant end-user applications that require managed cloud storage, semantic vector clustering, and hosted memory APIs.
- **Use Graphiti (Zep)** when your domain requires bi-temporal entity-relationship graphs backed by a dedicated graph database.
- **Use Shared Agent Memory** when you need a local, zero-cost, inspectable, cross-agent memory layer for CLI/IDE coding agents on macOS, Linux, or WSL.

---

## Architecture

```mermaid
flowchart LR
    subgraph Agents["AI Coding Agents"]
        A1["Antigravity"]
        A2["Codex CLI"]
        A3["Devin CLI"]
        A4["Claude Code"]
        A5["Cursor / MCP Clients"]
    end

    subgraph Interface["Interface Layer (stdlib only)"]
        MCP["mcp_server.py<br/>stdio (NDJSON + Content-Length)<br/>Hot-Reload / 7 Tools"]
        HOOK["hook_bridge.py<br/>SessionStart Context +<br/>Detached Async Capture"]
        CLI["cli.py<br/>doctor / search / rebuild / logs"]
    end

    subgraph Engine["Store Engine (store.py + log_util.py)"]
        LOCK["fcntl.flock +<br/>Secret Redaction +<br/>SHA-256 Dedup"]
        MD["entries/**/*.md<br/>Canonical Source of Truth"]
        GIT["Local Git Repository<br/>Versioned Audit Trail"]
        SQL["index.sqlite (WAL)<br/>FTS5 + CJK Bigrams"]
        CORE["core.md<br/>Compiled 11.5 KB Brief"]
    end

    OBS["Obsidian Vault Mirror<br/>(Optional, One-Way Diff)"]

    A1 & A2 & A3 & A4 & A5 <--> MCP
    A1 & A2 & A3 & A4 --> HOOK
    MCP & HOOK & CLI --> LOCK
    LOCK --> MD
    MD --> GIT
    LOCK --> SQL
    LOCK --> CORE
    MD & CORE -.-> OBS
```

### Store Layout

```text
~/.shared-memory/
├── core.md                 # Compiled startup brief (<= 11.5 KB)
├── index.sqlite            # Disposable SQLite WAL + FTS5 index (gitignored)
├── .git/                   # Automatic commit history of all memory changes
├── entries/
│   ├── profile/            # profile, preference, rule
│   ├── tips/               # tip
│   ├── projects/           # project, decision, failure
│   ├── playbooks/          # playbook
│   ├── episodes/           # episode
│   ├── rollouts/           # rollout (imported Codex rollouts)
│   └── archive/            # soft-deleted entries via forget()
├── harness/                # Deployed Python modules
└── state/                  # Rotating JSONL logs (errors.log, mcp.log, hooks.log) and locks
```

### Memory Kinds

| Kind | Directory | Search Weight | Intended Content |
| :--- | :--- | :---: | :--- |
| `rule` | `entries/profile/` | `1.35` | Mandatory constraints and operating rules |
| `preference` | `entries/profile/` | `1.30` | Communication, UI/UX, and workflow preferences |
| `profile` | `entries/profile/` | `1.25` | Developer background, stack, and active workspace overview |
| `tip` | `entries/tips/` | `1.20` | General tips and verification boundaries |
| `decision` | `entries/projects/` | `1.15` | Architectural and design decisions with rationale |
| `failure` | `entries/projects/` | `1.15` | Root causes, incidents, and validated fixes |
| `playbook` | `entries/playbooks/` | `1.10` | Reusable step-by-step operational procedures |
| `project` | `entries/projects/` | `1.05` | Project-scoped configuration, conventions, and state |
| `episode` | `entries/episodes/` | `1.00` | Substantive session summaries (manual or hook-captured) |
| `rollout` | `entries/rollouts/` | `0.75` | Imported historical Codex rollout summaries |

---

## MCP Tools and Resources

`harness/mcp_server.py` exposes **7 tools** and **1 resource** (`memory://core`, `text/markdown`):

| Tool | Description |
| :--- | :--- |
| `memory_get_context` | Returns `core.md` plus memories matched to `cwd` and optional `query` within `max_bytes`. |
| `memory_search` | Runs two-stage FTS5 (`strict` AND -> `relaxed` OR -> escaped `LIKE` fallback) with CJK bigrams, `cwd` boost, compact JSON snippets, and optional `include_body`. |
| `memory_read` | Reads full metadata and Markdown body for a single `id` or a batch of up to 10 `ids`. |
| `memory_save` | Saves or upserts an entry (via `upsert_key`), applies secret redaction and SHA-256 deduplication, updates FTS5, recompiles `core.md`, and commits to Git. |
| `memory_update` | Replaces or appends Markdown content, merges tags/keywords, and reactivates archived entries if updated. |
| `memory_forget` | Soft-deletes an entry by moving it to `entries/archive/`, removing it from active FTS5 search while preserving Git history. |
| `memory_status` | Reports counts by kind and source agent, schema version, recent error summary, and hot-reload status. |

---

## Installer and CLI Reference

### Installer (`install.py`)

```bash
python3 install.py [OPTIONS]
```

| Option | Default | Description |
| :--- | :--- | :--- |
| `--root PATH` | `~/.shared-memory` | Override store root directory (also configurable via `SHARED_MEMORY_HOME`). |
| `--home PATH` | `~` | Override home directory for agent configuration discovery. |
| `--agents LIST` | `auto` | Comma-separated targets: `auto`, `none`, or any of `antigravity`, `codex`, `devin`, `claude-code`, `cursor`. |
| `--link` | `false` | Symlink `harness/` from the cloned repository instead of copying files. |
| `--no-hooks` | `false` | Configure MCP servers only; skip lifecycle hooks. |
| `--no-rules` | `false` | Skip writing agent rule snippets. |
| `--lang en\|ja` | `en` | Language for installed rule snippets. |
| `--python PATH` | `sys.executable` | Python 3 interpreter path written into generated commands. |
| `--dry-run` | `false` | Output planned actions as JSON without modifying files. |

### CLI (`harness/cli.py`)

```bash
python3 ~/.shared-memory/harness/cli.py [--root PATH] <subcommand>
```

| Subcommand | Description |
| :--- | :--- |
| `status` | Display store statistics, schema version, and 24h error summary. |
| `search <query>` | Search entries (`--cwd`, `--kind`, `--limit`, `--no-rollouts`). |
| `read <id>` | Print entry JSON or raw Markdown body (`--raw`). |
| `context` | Render the compiled startup context brief (`--cwd`, `--query`, `--max-bytes`). |
| `save` | Save or upsert an entry (`--title`, `--content` or `-` for stdin, `--kind`, `--scope`, `--upsert-key`). |
| `update <id>` | Replace or append to an existing entry (`--content`, `--append`). |
| `forget <id>` | Archive an entry with an optional `--reason`. |
| `rebuild` | Deterministically rebuild `index.sqlite` and `core.md` from `entries/**/*.md`. |
| `doctor [--fix]` | Check SQLite/FTS5 integrity, disk-vs-DB drift, dirty Git state, and stale MCP processes (`--fix` repairs and commits). |
| `logs` | Query structured JSONL logs (`--kind errors\|mcp\|hooks`, `--tail`, `--agent`, `--level`). |
| `migrate-codex` | Idempotently import `~/.codex/memories/` without modifying the source directory. |
| `sync-obsidian` | Mirror memories one-way to an Obsidian Vault (`--target DIR`). |

---

## Agent Integration

`install.py` creates a one-time `.bak-shared-memory` backup before modifying any existing configuration file. Manual templates are available under [`examples/`](examples/).

| Agent | MCP Configuration | Lifecycle Hooks | Rule File | Templates |
| :--- | :--- | :--- | :--- | :--- |
| **Antigravity** | `~/.gemini/config/mcp_config.json` | `~/.gemini/config/hooks.json` | `~/.gemini/config/rules/shared-memory.md` | [MCP](examples/mcp/antigravity.json) / [Hooks](examples/hooks/antigravity-hooks.json) |
| **Codex CLI** | `~/.codex/config.toml` | `~/.codex/hooks.json` | `~/.codex/AGENTS.md` | [MCP](examples/mcp/codex.toml) / [Hooks](examples/hooks/codex-hooks.json) |
| **Devin CLI** | `~/.config/devin/mcp_config.json` | `~/.config/devin/config.json` | `~/.config/devin/AGENTS.md` | [MCP](examples/mcp/devin.json) / [Hooks](examples/hooks/devin-config.json) |
| **Claude Code** | `~/.claude.json` | `~/.claude/settings.json` | `~/.claude/CLAUDE.md` | [MCP](examples/mcp/claude-code.json) / [Hooks](examples/hooks/claude-code-settings.json) |
| **Cursor** | `~/.cursor/mcp.json` | — | *(optional)* | [MCP](examples/mcp/cursor.json) |

---

## Optional Integrations

### Obsidian Vault Mirror

Mirror `~/.shared-memory/` one-way to an Obsidian Vault (including mobile Obsidian via iCloud Drive on macOS/iOS) while keeping `~/.shared-memory/` as the sole writable source of truth:

```bash
python3 ~/.shared-memory/harness/cli.py sync-obsidian --target "/path/to/ObsidianVault/Shared Memory"
```

To enable automatic differential mirroring after store mutations:

```bash
export SHARED_MEMORY_OBSIDIAN_DIR="/path/to/ObsidianVault/Shared Memory"
export SHARED_MEMORY_OBSIDIAN_LANG="en"   # "en" or "ja"
```

Only files with changed UTF-8 content are rewritten atomically. Set `SHARED_MEMORY_OBSIDIAN_AUTO=0` to disable automatic mirroring.

### Codex Memory Migration

Import existing `~/.codex/memories/` (`memory_summary.md`, `MEMORY.md`, `ad_hoc/notes/`, `skills/*/SKILL.md`, and `rollout_summaries/`) idempotently without modifying the source files:

```bash
python3 ~/.shared-memory/harness/cli.py migrate-codex
```

---

## Environment Variables

| Variable | Default | Description |
| :--- | :--- | :--- |
| `SHARED_MEMORY_HOME` | `~/.shared-memory` | Override store root directory. |
| `SHARED_MEMORY_OBSIDIAN_DIR` | macOS iCloud Obsidian path | Override Obsidian mirror target directory. |
| `SHARED_MEMORY_OBSIDIAN_AUTO` | `1` | Set to `0`, `false`, `no`, or `off` to disable automatic Obsidian sync. |
| `SHARED_MEMORY_OBSIDIAN_LANG` | `en` | Language for Obsidian `00_Home.md` and `Core_Brief.md` banners (`en` or `ja`). |

---

## Security and Privacy

- **Local-only execution**: Makes zero outbound network requests.
- **Defense-in-depth redaction**: Automatically redacts common secret patterns before writing entries or logs. See [SECURITY.md](SECURITY.md) for the threat model and reporting policy.
- **Keep `~/.shared-memory/` private**: Do not publish your personal memory store to a public repository.

---

## Requirements and Development

- **Operating System**: macOS, Linux, or Windows via WSL (requires POSIX `fcntl.flock`; native non-WSL Windows is not supported).
- **Runtime**: Python 3.9+ with SQLite FTS5 support.
- **Git**: Optional; recommended for automatic version history.

Run the syntax check and test suite:

```bash
python3 -m py_compile harness/*.py install.py tests/*.py
python3 -m unittest discover -s tests -v
```

Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines.

## License

[MIT License](LICENSE)
