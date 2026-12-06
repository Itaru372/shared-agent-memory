# Contributing to Shared Agent Memory

Thank you for your interest in contributing! This project is intentionally **zero-dependency** (Python 3.9+ standard library only) so that anyone—and any AI coding agent—can clone, install, and run it reliably without virtualenvs or native build chains.

## Core Design Principles

1. **Python 3.9+ stdlib only**: Do not add third-party PyPI dependencies to `harness/` or `install.py`.
2. **Markdown is the Single Source of Truth**: `index.sqlite` and `core.md` must always be safely rebuildable from `entries/**/*.md`.
3. **Never lose user data or block agent termination**:
   - Write DB transactions before touching disk or restore backups cleanly on failure.
   - Lifecycle hooks (`hook_bridge.py`) must exit quickly and never crash or block an agent session.
4. **Never persist secrets**: Keep `SECRET_PATTERNS` in `harness/log_util.py` accurate and well-tested.
5. **Preserve existing tests & add tests for new behavior**: Every bug fix or feature should include unit tests in `tests/`.

## Running Tests Locally

```bash
python3 -m py_compile harness/*.py install.py tests/*.py
python3 -m unittest discover -s tests -v
```

## Submitting a Pull Request

1. Fork the repository and create a feature branch from `main`.
2. Keep changes focused and ensure `tests/` passes on Python 3.9+ (avoid 3.10+ only syntax like `str | None` unless `from __future__ import annotations` is carefully tested across runtime usage).
3. Update `README.md` / `README.ja.md` if you change CLI flags, MCP tools, or installer behavior.
4. Open a Pull Request describing what changed, why, and how it was tested.
