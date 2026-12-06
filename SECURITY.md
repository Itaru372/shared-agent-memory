# Security Policy

## Threat Model & Built-In Protections

`shared-agent-memory` is designed to be **local-first**:

- **Zero network calls**: The harness never phones home or sends your memories to external LLM/embedding APIs.
- **Automatic secret redaction**: `harness/log_util.py` scans memory titles, bodies, archive reasons, error messages, and logs against common secret formats (private keys, Anthropic/OpenAI/Google/GitHub/Slack/AWS keys, JWTs, Bearer tokens, and inline `api_key`/`password` assignments) and replaces matches with `[REDACTED_*]` placeholders before writing to disk.
- **Path traversal protection**: Entry IDs are strictly validated against `/`, `\`, `..`, NUL bytes, and leading dots.
- **Atomic writes & file locking**: Store mutations use `fcntl.flock` and `tempfile` + `os.fsync` + `os.replace`.

## Important User Responsibilities

- Redaction is a **defense-in-depth guardrail**, not a license to paste credentials into prompts or memories. Never intentionally store API keys, tokens, or passwords in `~/.shared-memory/`.
- Keep `~/.shared-memory/` private on your machine (do **not** push your personal memory store to a public GitHub repository unless you deliberately sanitize it first).
- Note that the SQLite database (`index.sqlite`) and logs (`state/*.log`) are automatically excluded by `~/.shared-memory/.gitignore`.

## Reporting a Vulnerability

If you discover a security vulnerability (for example, a path traversal, command injection in `install.py` or `hook_bridge.py`, or a bypass in secret redaction), please open a private security advisory on GitHub or report it responsibly via the repository maintainer before public disclosure.
