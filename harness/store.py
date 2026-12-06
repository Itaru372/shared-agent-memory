#!/usr/bin/env python3
"""Shared Memory Store: Local-first Markdown-as-Truth + SQLite FTS5 (CJK-aware) engine.

Designed as the single source of truth shared across AI coding agents
(Antigravity, Codex, Devin, Claude Code, Cursor, and any MCP client).
Zero external dependencies (Python 3.9+ stdlib only).
"""

from collections import OrderedDict
import contextlib
import datetime
import fcntl
import hashlib
import json
import os
import pathlib
import re
import sqlite3
import subprocess
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from log_util import (
    SECRET_PATTERNS,
    log_error,
    now_iso,
    redact_secrets,
    summarize_recent_errors,
)

SCHEMA_VERSION = 2

EXPECTED_ENTRY_COLS = {
    "id",
    "kind",
    "title",
    "scope",
    "source_agent",
    "confidence",
    "verified_state",
    "tags_json",
    "keywords_json",
    "upsert_key",
    "status",
    "created_at",
    "updated_at",
    "content_hash",
    "rel_path",
    "preview",
    "body",
}
EXPECTED_FTS_COLS = ("title", "keywords", "tags", "scope", "body", "cjk_bigrams")

DEFAULT_ROOT = pathlib.Path(
    os.environ.get("SHARED_MEMORY_HOME", str(pathlib.Path.home() / ".shared-memory"))
).expanduser()

VALID_KINDS = (
    "profile",
    "preference",
    "rule",
    "tip",
    "project",
    "decision",
    "failure",
    "playbook",
    "episode",
    "rollout",
)

KIND_DIR_MAP = {
    "profile": "profile",
    "preference": "profile",
    "rule": "profile",
    "tip": "tips",
    "project": "projects",
    "decision": "projects",
    "failure": "projects",
    "playbook": "playbooks",
    "episode": "episodes",
    "rollout": "rollouts",
}

KIND_WEIGHT = {
    "rule": 1.35,
    "preference": 1.30,
    "profile": 1.25,
    "tip": 1.20,
    "decision": 1.15,
    "failure": 1.15,
    "playbook": 1.10,
    "project": 1.05,
    "episode": 1.00,
    "rollout": 0.75,
}

CORE_MAX_BYTES = 11_500

CJK_RUN_RE = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+")
WORD_RE = re.compile(r"[A-Za-z0-9_./:-]{2,}")

_YAML_SPECIAL_START = set("-?@!&*|>`%")
_YAML_RESERVED = {"true", "false", "yes", "no", "on", "off", "null", "~"}


def _normalize_str_list(val: Any, dedup_sorted: bool = False) -> List[str]:
    if val is None:
        return []
    if isinstance(val, str):
        raw_items = [p.strip() for p in val.split(",")] if "," in val else [val.strip()]
    elif isinstance(val, (list, tuple, set)):
        raw_items = [str(x).strip() for x in val]
    else:
        raw_items = [str(val).strip()]
    cleaned = [x for x in raw_items if x]
    if dedup_sorted:
        return sorted(set(cleaned))
    return list(dict.fromkeys(cleaned))


def _safe_json_list(raw: Any) -> List[str]:
    if isinstance(raw, list):
        return [str(x) for x in raw]
    if not isinstance(raw, str) or not raw.strip():
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(x) for x in parsed]
    except ValueError:
        pass
    return []


def _sanitize_entry_id(entry_id: str) -> str:
    eid = str(entry_id or "").strip()
    if not eid:
        raise ValueError("entry_id must be non-empty.")
    if "\x00" in eid or "/" in eid or "\\" in eid or ".." in eid:
        raise ValueError(f"Invalid entry_id (path traversal or illegal separator): {eid!r}")
    if eid.startswith("."):
        raise ValueError(f"Invalid entry_id (leading dot): {eid!r}")
    return eid


def normalize_for_hash(title: str, body: str) -> str:
    combined = f"{title.strip()}\n{body.strip()}"
    combined = unicodedata.normalize("NFKC", combined)
    combined = re.sub(r"\s+", " ", combined).strip().lower()
    return hashlib.sha256(combined.encode("utf-8")).hexdigest()


def slugify(text: str, max_len: int = 48) -> str:
    norm = unicodedata.normalize("NFKC", text or "").lower()
    ascii_part = re.sub(r"[^a-z0-9]+", "-", norm).strip("-")
    if len(ascii_part) >= 4:
        return ascii_part[:max_len].strip("-")
    h = hashlib.sha256(norm.encode("utf-8")).hexdigest()[:10]
    prefix = ascii_part[:20].strip("-")
    return f"{prefix}-{h}" if prefix else f"mem-{h}"


def cjk_bigrams(text: str) -> str:
    """Extract CJK character bigrams and normalized tokens for Japanese FTS5 recall."""
    if not text:
        return ""
    norm = unicodedata.normalize("NFKC", text)
    tokens: List[str] = []
    for run in CJK_RUN_RE.findall(norm):
        if len(run) == 1:
            tokens.append(run)
        else:
            for i in range(len(run) - 1):
                tokens.append(run[i : i + 2])
            if len(run) <= 8:
                tokens.append(run)
    seen = set()
    uniq = []
    for tok in tokens:
        if tok not in seen:
            seen.add(tok)
            uniq.append(tok)
    return " ".join(uniq)


def _format_yaml_value(val: Any) -> str:
    if isinstance(val, list):
        return json.dumps(val, ensure_ascii=False)
    if val is None:
        return '""'
    s = str(val)
    if (
        s == ""
        or s != s.strip()
        or s[0] in _YAML_SPECIAL_START
        or s.lower() in _YAML_RESERVED
        or any(ch in s for ch in (":", "#", "\n", "\r", '"', "'", "[", "]", "{", "}"))
    ):
        return json.dumps(s, ensure_ascii=False)
    return s


def _parse_frontmatter(raw: str) -> Tuple[Dict[str, Any], str]:
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    if not raw.startswith("---\n"):
        return {}, raw
    end = raw.find("\n---\n", 4)
    if end == -1:
        if raw.endswith("\n---"):
            end = len(raw) - 4
            body = ""
        else:
            return {}, raw
    else:
        body = raw[end + 5 :]
    meta_block = raw[4:end]
    meta: Dict[str, Any] = {}
    for line in meta_block.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        k, v = line.split(":", 1)
        k = k.strip()
        v = v.strip()
        if not v:
            meta[k] = ""
        elif v.startswith("[") or v.startswith("{") or (v.startswith('"') and v.endswith('"')):
            try:
                meta[k] = json.loads(v)
            except ValueError:
                meta[k] = v.strip('"')
        else:
            meta[k] = v
    return meta, body.lstrip("\n")


def _render_entry_markdown(meta: Dict[str, Any], body: str) -> str:
    field_order = [
        "id",
        "kind",
        "title",
        "scope",
        "source_agent",
        "confidence",
        "verified_state",
        "tags",
        "keywords",
        "upsert_key",
        "status",
        "created_at",
        "updated_at",
        "content_hash",
    ]
    lines = ["---"]
    for key in field_order:
        if key in meta:
            lines.append(f"{key}: {_format_yaml_value(meta[key])}")
    for key in sorted(meta.keys()):
        if key not in field_order:
            lines.append(f"{key}: {_format_yaml_value(meta[key])}")
    lines.append("---")
    lines.append("")
    lines.append(body.rstrip() + "\n")
    return "\n".join(lines)


def _atomic_write_bytes(path: pathlib.Path, data: bytes) -> None:
    import tempfile

    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def _atomic_write(path: pathlib.Path, content: str) -> None:
    _atomic_write_bytes(path, content.encode("utf-8"))


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


_META_SELECT = """
    e.id, e.kind, e.title, e.scope, e.source_agent, e.confidence,
    e.verified_state, e.tags_json, e.keywords_json, e.status,
    e.created_at, e.updated_at, e.rel_path, e.preview
""".strip()

_SCHEMA_DDL = """
    CREATE TABLE IF NOT EXISTS entries (
        id TEXT PRIMARY KEY,
        kind TEXT NOT NULL,
        title TEXT NOT NULL,
        scope TEXT NOT NULL,
        source_agent TEXT NOT NULL,
        confidence TEXT NOT NULL,
        verified_state TEXT NOT NULL,
        tags_json TEXT NOT NULL,
        keywords_json TEXT NOT NULL,
        upsert_key TEXT,
        status TEXT NOT NULL DEFAULT 'active',
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL,
        content_hash TEXT NOT NULL,
        rel_path TEXT NOT NULL,
        preview TEXT NOT NULL DEFAULT '',
        body TEXT NOT NULL
    );
    CREATE INDEX IF NOT EXISTS idx_entries_kind ON entries(kind);
    CREATE INDEX IF NOT EXISTS idx_entries_scope ON entries(scope);
    CREATE INDEX IF NOT EXISTS idx_entries_upsert_key ON entries(upsert_key);
    CREATE INDEX IF NOT EXISTS idx_entries_hash ON entries(content_hash);
    CREATE INDEX IF NOT EXISTS idx_entries_status ON entries(status);
    CREATE INDEX IF NOT EXISTS idx_entries_status_updated ON entries(status, updated_at DESC);
    CREATE VIRTUAL TABLE IF NOT EXISTS entries_fts USING fts5(
        title,
        keywords,
        tags,
        scope,
        body,
        cjk_bigrams,
        tokenize='unicode61 remove_diacritics 2'
    );
"""

_FTS_RANK_SQL = "INSERT INTO entries_fts(entries_fts, rank) VALUES('rank', 'bm25(4.0, 3.0, 2.0, 2.0, 1.0, 1.5)')"


class SharedMemoryStore:
    def __init__(self, root: Optional[pathlib.Path] = None):
        self.root = pathlib.Path(root or DEFAULT_ROOT).expanduser().resolve()
        self.entries_dir = self.root / "entries"
        self.archive_dir = self.entries_dir / "archive"
        self.state_dir = self.root / "state"
        self.db_path = self.root / "index.sqlite"
        self.core_path = self.root / "core.md"
        self.lock_path = self.state_dir / ".store.lock"
        self.obsidian_lock_path = self.state_dir / ".obsidian.lock"
        self._initialized = False
        self._read_conn: Optional[sqlite3.Connection] = None
        self._local_write_gen = 0
        self._cache: "OrderedDict[Tuple[Any, ...], Tuple[Tuple[int, int], Any]]" = OrderedDict()
        self._core_cache: Optional[Tuple[int, int, str]] = None
        self._cache_max = 128

    def close(self) -> None:
        if self._read_conn is not None:
            try:
                self._read_conn.close()
            except Exception:
                pass
            self._read_conn = None

    def _invalidate_cache(self) -> None:
        self._local_write_gen += 1
        self._cache.clear()
        self._core_cache = None

    def ensure_initialized(self, init_git: bool = True) -> None:
        if self._initialized and self.db_path.is_file():
            if not init_git or (self.root / ".git").exists():
                return
        self.root.mkdir(parents=True, exist_ok=True)
        for sub in ("profile", "tips", "projects", "playbooks", "episodes", "rollouts", "archive"):
            (self.entries_dir / sub).mkdir(parents=True, exist_ok=True)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        gitignore = self.root / ".gitignore"
        if not gitignore.exists():
            _atomic_write(
                gitignore,
                "\n".join(
                    [
                        "index.sqlite",
                        "index.sqlite-shm",
                        "index.sqlite-wal",
                        "state/*.log",
                        "state/*.log.*",
                        "state/.store.lock",
                        "state/.log.lock",
                        "state/.capture.lock",
                        "state/.obsidian.lock",
                        "state/capture-state.json",
                        "*.tmp",
                        ".DS_Store",
                        "",
                    ]
                ),
            )
        upgraded = self._init_db()
        self._initialized = True
        if upgraded and any(self.entries_dir.rglob("*.md")):
            self.rebuild_index(compile_core=not self.core_path.exists())
        if init_git and not (self.root / ".git").exists():
            self._git_init()

    @contextlib.contextmanager
    def _lock(self):
        self.state_dir.mkdir(parents=True, exist_ok=True)
        lock_file = open(self.lock_path, "a+")
        try:
            fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
            yield
        finally:
            try:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)
            finally:
                lock_file.close()

    @staticmethod
    def _configure_conn(conn: sqlite3.Connection) -> sqlite3.Connection:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA temp_store=MEMORY;")
        conn.execute("PRAGMA cache_size=-16000;")
        conn.execute("PRAGMA mmap_size=67108864;")
        return conn

    def _connect(self, isolation_level: Optional[str] = "") -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0, isolation_level=isolation_level)
        return self._configure_conn(conn)

    @contextlib.contextmanager
    def _managed_conn(self, immediate: bool = False):
        conn = self._connect(isolation_level=None if immediate else "")
        try:
            if immediate:
                conn.execute("BEGIN IMMEDIATE")
            yield conn
            if conn.in_transaction:
                conn.commit()
        except Exception:
            if conn.in_transaction:
                try:
                    conn.rollback()
                except sqlite3.Error:
                    pass
            raise
        finally:
            try:
                conn.close()
            except Exception:
                pass

    def _get_read_conn(self) -> sqlite3.Connection:
        if self._read_conn is not None:
            try:
                self._read_conn.execute("SELECT 1")
                return self._read_conn
            except sqlite3.Error:
                self.close()
        self._read_conn = self._connect()
        return self._read_conn

    def _cache_version(self, conn: sqlite3.Connection) -> Tuple[int, int]:
        dv = conn.execute("PRAGMA data_version").fetchone()[0]
        return (int(dv), self._local_write_gen)

    def _cache_get(self, key: Tuple[Any, ...], version: Tuple[int, int]) -> Any:
        item = self._cache.get(key)
        if item is None:
            return None
        cached_ver, val = item
        if cached_ver != version:
            self._cache.pop(key, None)
            return None
        self._cache.move_to_end(key)
        return val

    def _cache_put(self, key: Tuple[Any, ...], version: Tuple[int, int], val: Any) -> None:
        self._cache[key] = (version, val)
        self._cache.move_to_end(key)
        while len(self._cache) > self._cache_max:
            self._cache.popitem(last=False)

    @staticmethod
    def _inspect_schema(conn: sqlite3.Connection) -> Tuple[str, int, str]:
        uv = int(conn.execute("PRAGMA user_version").fetchone()[0])
        if uv > SCHEMA_VERSION:
            return ("newer_db", uv, f"DB user_version {uv} > supported {SCHEMA_VERSION}")
        has_entries = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='entries'"
        ).fetchone()
        has_fts = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='entries_fts'"
        ).fetchone()
        if not has_entries and not has_fts:
            return ("needs_init", uv, "fresh database")
        if not has_entries or not has_fts:
            return ("needs_upgrade", uv, "missing entries or entries_fts table")

        entry_cols = {r[1] for r in conn.execute("PRAGMA table_info(entries)").fetchall()}
        if entry_cols != EXPECTED_ENTRY_COLS:
            return (
                "needs_upgrade",
                uv,
                f"entries columns mismatch: missing={sorted(EXPECTED_ENTRY_COLS - entry_cols)}, extra={sorted(entry_cols - EXPECTED_ENTRY_COLS)}",
            )

        fts_cols = tuple(r[1] for r in conn.execute("PRAGMA table_info(entries_fts)").fetchall())
        if fts_cols != EXPECTED_FTS_COLS:
            return (
                "needs_upgrade",
                uv,
                f"entries_fts columns mismatch: got={fts_cols}, expected={EXPECTED_FTS_COLS}",
            )

        if uv < SCHEMA_VERSION:
            return ("needs_upgrade", uv, f"user_version {uv} < {SCHEMA_VERSION}")
        return ("ok", uv, "ok")

    def _init_db(self) -> bool:
        """Initialize or migrate SQLite schema to SCHEMA_VERSION. Returns True if schema upgraded."""
        if self.db_path.is_file():
            with self._managed_conn(immediate=False) as conn:
                status, uv, detail = self._inspect_schema(conn)
            if status == "ok":
                return False
            if status == "newer_db":
                err = RuntimeError(detail)
                log_error(
                    self.state_dir,
                    component="store",
                    message="Refusing to open newer shared-memory DB schema",
                    exc=err,
                    context={"db_user_version": uv, "code_schema_version": SCHEMA_VERSION},
                )
                raise err

        upgraded = False
        with self._lock():
            with self._managed_conn(immediate=True) as conn:
                status, uv, detail = self._inspect_schema(conn)
                if status == "ok":
                    return False
                if status == "newer_db":
                    err = RuntimeError(detail)
                    log_error(
                        self.state_dir,
                        component="store",
                        message="Refusing to open newer shared-memory DB schema",
                        exc=err,
                        context={"db_user_version": uv, "code_schema_version": SCHEMA_VERSION},
                    )
                    raise err
                if status == "needs_upgrade":
                    conn.execute("DROP TABLE IF EXISTS entries_fts")
                    conn.execute("DROP TABLE IF EXISTS entries")
                    upgraded = True
                    log_error(
                        self.state_dir,
                        component="store",
                        message=f"Migrating SQLite schema to v{SCHEMA_VERSION}: {detail}",
                        context={"previous_user_version": uv, "target_version": SCHEMA_VERSION},
                        level="WARNING",
                    )

                for stmt in _SCHEMA_DDL.strip().split(";"):
                    s = stmt.strip()
                    if s:
                        conn.execute(s)
                conn.execute(_FTS_RANK_SQL)
                conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

        if upgraded:
            self.close()
            self._invalidate_cache()
        return upgraded

    def _git_init(self) -> None:
        import shutil

        if not shutil.which("git"):
            return
        try:
            subprocess.run(
                ["git", "init", "-q", "-b", "main"],
                cwd=str(self.root),
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=10,
            )
            subprocess.run(
                ["git", "config", "user.name", "shared-memory-harness"],
                cwd=str(self.root),
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
            )
            subprocess.run(
                ["git", "config", "user.email", "shared-memory@local"],
                cwd=str(self.root),
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
            )
        except Exception as exc:
            log_error(
                self.state_dir,
                component="git",
                message="git init failed",
                exc=exc,
                level="WARNING",
            )

    def git_commit(self, message: str) -> bool:
        import shutil

        if not shutil.which("git") or not (self.root / ".git").exists():
            return False
        try:
            status = subprocess.run(
                ["git", "status", "--porcelain", "--", "entries", "core.md", ".gitignore"],
                cwd=str(self.root),
                capture_output=True,
                text=True,
                timeout=10,
            )
            if status.returncode != 0:
                log_error(
                    self.state_dir,
                    component="git",
                    message=f"git status failed: {status.stderr.strip()}",
                    level="WARNING",
                )
                return False
            if not status.stdout.strip():
                return False

            add_res = subprocess.run(
                ["git", "add", "--", "entries", "core.md", ".gitignore"],
                cwd=str(self.root),
                capture_output=True,
                text=True,
                timeout=10,
            )
            if add_res.returncode != 0:
                log_error(
                    self.state_dir,
                    component="git",
                    message=f"git add failed: {add_res.stderr.strip()}",
                    level="WARNING",
                )
                return False

            # Check staged diff before committing
            diff_cached = subprocess.run(
                ["git", "diff", "--cached", "--quiet"],
                cwd=str(self.root),
                capture_output=True,
                text=True,
                timeout=10,
            )
            if diff_cached.returncode == 0:
                return False

            res = subprocess.run(
                ["git", "commit", "-q", "-m", message[:120]],
                cwd=str(self.root),
                capture_output=True,
                text=True,
                timeout=10,
            )
            if res.returncode != 0:
                log_error(
                    self.state_dir,
                    component="git",
                    message=f"git commit failed: {res.stderr.strip()}",
                    context={"commit_message": message[:120]},
                    level="WARNING",
                )
                return False
            return True
        except Exception as exc:
            log_error(
                self.state_dir,
                component="git",
                message="git_commit raised exception",
                exc=exc,
                context={"commit_message": message[:120]},
                level="WARNING",
            )
            return False

    def _upsert_db_row(self, conn: sqlite3.Connection, meta: Dict[str, Any], body: str, rel_path: str) -> None:
        tags = _normalize_str_list(meta.get("tags"))
        keywords = _normalize_str_list(meta.get("keywords"))
        snippet_clean = re.sub(r"\s+", " ", body).strip()
        preview = snippet_clean[:260] + ("..." if len(snippet_clean) > 260 else "")
        conn.execute(
            """
            INSERT INTO entries (
                id, kind, title, scope, source_agent, confidence, verified_state,
                tags_json, keywords_json, upsert_key, status, created_at, updated_at,
                content_hash, rel_path, preview, body
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                kind=excluded.kind,
                title=excluded.title,
                scope=excluded.scope,
                source_agent=excluded.source_agent,
                confidence=excluded.confidence,
                verified_state=excluded.verified_state,
                tags_json=excluded.tags_json,
                keywords_json=excluded.keywords_json,
                upsert_key=excluded.upsert_key,
                status=excluded.status,
                updated_at=excluded.updated_at,
                content_hash=excluded.content_hash,
                rel_path=excluded.rel_path,
                preview=excluded.preview,
                body=excluded.body
            """,
            (
                meta["id"],
                meta["kind"],
                meta["title"],
                meta.get("scope", "global"),
                meta.get("source_agent", "unknown"),
                meta.get("confidence", "medium"),
                meta.get("verified_state", "recorded"),
                json.dumps(tags, ensure_ascii=False),
                json.dumps(keywords, ensure_ascii=False),
                meta.get("upsert_key") or None,
                meta.get("status", "active"),
                meta.get("created_at", now_iso()),
                meta.get("updated_at", now_iso()),
                meta.get("content_hash", normalize_for_hash(meta["title"], body)),
                rel_path,
                preview,
                body,
            ),
        )
        rowid = conn.execute("SELECT rowid FROM entries WHERE id = ?", (meta["id"],)).fetchone()[0]
        conn.execute("DELETE FROM entries_fts WHERE rowid = ?", (rowid,))
        if meta.get("status", "active") == "active":
            kw_str = " ".join(keywords)
            tag_str = " ".join(tags)
            cjk_text = cjk_bigrams(f"{meta['title']} {kw_str} {tag_str} {meta.get('scope', '')} {body}")
            conn.execute(
                """
                INSERT INTO entries_fts (rowid, title, keywords, tags, scope, body, cjk_bigrams)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rowid,
                    meta["title"],
                    kw_str,
                    tag_str,
                    meta.get("scope", "global"),
                    body,
                    cjk_text,
                ),
            )

    def _entry_path(self, entry_id: str, kind: str, archived: bool = False) -> pathlib.Path:
        safe_id = _sanitize_entry_id(entry_id)
        if archived:
            return self.archive_dir / f"{safe_id}.md"
        subdir = KIND_DIR_MAP.get(kind, "episodes")
        return self.entries_dir / subdir / f"{safe_id}.md"

    def save(
        self,
        title: str,
        content: str,
        kind: str = "episode",
        scope: str = "global",
        source_agent: str = "unknown",
        tags: Optional[List[str]] = None,
        keywords: Optional[List[str]] = None,
        confidence: str = "medium",
        verified_state: str = "recorded",
        upsert_key: Optional[str] = None,
        entry_id: Optional[str] = None,
        created_at: Optional[str] = None,
        updated_at: Optional[str] = None,
        rebuild_core: bool = True,
        commit: bool = True,
    ) -> Dict[str, Any]:
        self.ensure_initialized()
        kind = kind if kind in VALID_KINDS else "episode"
        title_clean, red1 = redact_secrets((title or "").strip())
        body_clean, red2 = redact_secrets((content or "").strip())
        redacted_count = red1 + red2
        if not title_clean or not body_clean:
            raise ValueError("Both title and content must be non-empty.")

        if entry_id is not None:
            entry_id = _sanitize_entry_id(entry_id)

        norm_tags = _normalize_str_list(tags, dedup_sorted=True)
        norm_keywords = _normalize_str_list(keywords, dedup_sorted=False)
        scope_clean = (scope or "global").strip() or "global"
        content_hash = normalize_for_hash(title_clean, body_clean)
        ts = now_iso()

        with self._lock():
            target_path: Optional[pathlib.Path] = None
            backup_bytes: Optional[bytes] = None
            wrote_file = False
            old_path: Optional[pathlib.Path] = None
            eid = ""
            action = "created"

            try:
                with self._managed_conn(immediate=True) as conn:
                    existing = None
                    if upsert_key:
                        existing = conn.execute(
                            "SELECT * FROM entries WHERE upsert_key = ? AND status = 'active'",
                            (upsert_key,),
                        ).fetchone()
                    if existing is None and entry_id:
                        existing = conn.execute(
                            "SELECT * FROM entries WHERE id = ?",
                            (entry_id,),
                        ).fetchone()
                    if existing is None:
                        dup = conn.execute(
                            "SELECT * FROM entries WHERE content_hash = ? AND status = 'active'",
                            (content_hash,),
                        ).fetchone()
                        if dup is not None:
                            return {
                                "status": "deduplicated",
                                "id": dup["id"],
                                "path": str(self.root / dup["rel_path"]),
                                "title": dup["title"],
                                "redacted_secrets": redacted_count,
                            }

                    if existing is not None:
                        eid = existing["id"]
                        old_path = self.root / existing["rel_path"]
                        created = created_at or existing["created_at"]
                        action = "updated"
                    else:
                        base_slug = slugify(title_clean)
                        date_prefix = (created_at or ts)[:10]
                        eid = entry_id or f"{kind}-{date_prefix}-{base_slug}"
                        suffix = 2
                        while conn.execute("SELECT 1 FROM entries WHERE id = ?", (eid,)).fetchone():
                            eid = f"{kind}-{date_prefix}-{base_slug}-{suffix}"
                            suffix += 1
                        old_path = None
                        created = created_at or ts
                        action = "created"

                    meta = {
                        "id": eid,
                        "kind": kind,
                        "title": title_clean,
                        "scope": scope_clean,
                        "source_agent": source_agent or "unknown",
                        "confidence": confidence if confidence in ("high", "medium", "low") else "medium",
                        "verified_state": verified_state or "recorded",
                        "tags": norm_tags,
                        "keywords": norm_keywords,
                        "upsert_key": upsert_key or "",
                        "status": "active",
                        "created_at": created,
                        "updated_at": updated_at or ts,
                        "content_hash": content_hash,
                    }
                    target_path = self._entry_path(eid, kind, archived=False)
                    rel_path = str(target_path.relative_to(self.root))

                    if target_path.exists():
                        backup_bytes = target_path.read_bytes()

                    # Write DB row inside transaction BEFORE touching disk so DB/FTS failures never leave orphan .md
                    self._upsert_db_row(conn, meta, body_clean, rel_path)
                    _atomic_write(target_path, _render_entry_markdown(meta, body_clean))
                    wrote_file = True
            except Exception as exc:
                if wrote_file and target_path is not None:
                    try:
                        if backup_bytes is not None:
                            _atomic_write_bytes(target_path, backup_bytes)
                        elif target_path.exists():
                            target_path.unlink()
                    except OSError:
                        pass
                log_error(
                    self.state_dir,
                    component="store",
                    agent=source_agent or "unknown",
                    message=f"save failed for {eid or title_clean}",
                    exc=exc,
                    context={"kind": kind, "scope": scope_clean, "upsert_key": upsert_key},
                )
                raise

            if old_path and target_path and old_path.exists() and old_path.resolve() != target_path.resolve():
                try:
                    old_path.unlink()
                except OSError:
                    pass

            if rebuild_core:
                self._compile_core_unlocked()
            self._invalidate_cache()
            if commit:
                self.git_commit(f"memory({action}): {eid} [{source_agent}]")

        self._maybe_sync_obsidian_unlocked()

        return {
            "status": action,
            "id": eid,
            "kind": kind,
            "title": title_clean,
            "scope": scope_clean,
            "path": str(target_path),
            "redacted_secrets": redacted_count,
        }

    def update(
        self,
        entry_id: str,
        content: Optional[str] = None,
        append: Optional[str] = None,
        title: Optional[str] = None,
        scope: Optional[str] = None,
        tags: Optional[List[str]] = None,
        keywords: Optional[List[str]] = None,
        confidence: Optional[str] = None,
        verified_state: Optional[str] = None,
        source_agent: str = "unknown",
    ) -> Dict[str, Any]:
        self.ensure_initialized()
        entry_id = _sanitize_entry_id(entry_id)

        with self._lock():
            target_path: Optional[pathlib.Path] = None
            backup_bytes: Optional[bytes] = None
            wrote_file = False
            old_path: Optional[pathlib.Path] = None
            new_title = ""
            red1 = 0
            red2 = 0

            try:
                with self._managed_conn(immediate=True) as conn:
                    row = conn.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone()
                    if not row:
                        raise KeyError(f"Memory entry not found: {entry_id}")
                    old_path = self.root / row["rel_path"]
                    new_title = title.strip() if title else row["title"]
                    new_title, red1 = redact_secrets(new_title)
                    if content is not None:
                        new_body = content.strip()
                    else:
                        new_body = row["body"]
                    if append:
                        new_body = f"{new_body.rstrip()}\n\n{append.strip()}"
                    new_body, red2 = redact_secrets(new_body)
                    if not new_title or not new_body.strip():
                        raise ValueError("Both title and body must remain non-empty on update.")

                    cur_tags = _safe_json_list(row["tags_json"])
                    cur_kw = _safe_json_list(row["keywords_json"])
                    in_tags = _normalize_str_list(tags) if tags is not None else None
                    in_kw = _normalize_str_list(keywords) if keywords is not None else None
                    new_tags = sorted(set(cur_tags + in_tags)) if in_tags is not None else cur_tags
                    new_kw = list(dict.fromkeys(cur_kw + in_kw)) if in_kw is not None else cur_kw
                    new_scope = scope.strip() if scope else row["scope"]
                    if confidence is not None:
                        new_conf = confidence if confidence in ("high", "medium", "low") else row["confidence"]
                    else:
                        new_conf = row["confidence"]

                    ts = now_iso()
                    meta = {
                        "id": row["id"],
                        "kind": row["kind"],
                        "title": new_title,
                        "scope": new_scope,
                        "source_agent": source_agent or row["source_agent"],
                        "confidence": new_conf,
                        "verified_state": verified_state or row["verified_state"],
                        "tags": new_tags,
                        "keywords": new_kw,
                        "upsert_key": row["upsert_key"] or "",
                        "status": "active",
                        "created_at": row["created_at"],
                        "updated_at": ts,
                        "content_hash": normalize_for_hash(new_title, new_body),
                    }
                    target_path = self._entry_path(row["id"], row["kind"], archived=False)
                    rel_path = str(target_path.relative_to(self.root))
                    if target_path.exists():
                        backup_bytes = target_path.read_bytes()

                    self._upsert_db_row(conn, meta, new_body, rel_path)
                    _atomic_write(target_path, _render_entry_markdown(meta, new_body))
                    wrote_file = True
            except Exception as exc:
                if wrote_file and target_path is not None:
                    try:
                        if backup_bytes is not None:
                            _atomic_write_bytes(target_path, backup_bytes)
                        elif target_path.exists():
                            target_path.unlink()
                    except OSError:
                        pass
                log_error(
                    self.state_dir,
                    component="store",
                    agent=source_agent or "unknown",
                    message=f"update failed for {entry_id}",
                    exc=exc,
                    context={"entry_id": entry_id},
                )
                raise

            # Remove old archive file if restoring an archived entry to active path
            if old_path and target_path and old_path.exists() and old_path.resolve() != target_path.resolve():
                try:
                    old_path.unlink()
                except OSError:
                    pass

            self._compile_core_unlocked()
            self._invalidate_cache()
            self.git_commit(f"memory(update): {entry_id} [{source_agent}]")

        self._maybe_sync_obsidian_unlocked()
        return {
            "status": "updated",
            "id": entry_id,
            "title": new_title,
            "path": str(target_path),
            "redacted_secrets": red1 + red2,
        }

    def forget(self, entry_id: str, reason: str = "", source_agent: str = "unknown") -> Dict[str, Any]:
        """Archive (soft-delete) a memory entry so Git history preserves auditability."""
        self.ensure_initialized()
        entry_id = _sanitize_entry_id(entry_id)

        with self._lock():
            arch_path: Optional[pathlib.Path] = None
            backup_bytes: Optional[bytes] = None
            wrote_file = False
            old_path: Optional[pathlib.Path] = None

            try:
                with self._managed_conn(immediate=True) as conn:
                    row = conn.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone()
                    if not row:
                        raise KeyError(f"Memory entry not found: {entry_id}")
                    old_path = self.root / row["rel_path"]
                    ts = now_iso()
                    body = row["body"]
                    reason_clean, _ = redact_secrets((reason or "").strip())
                    if reason_clean:
                        body = f"{body.rstrip()}\n\n> Archived at {ts} by {source_agent}: {reason_clean}\n"
                    meta = {
                        "id": row["id"],
                        "kind": row["kind"],
                        "title": row["title"],
                        "scope": row["scope"],
                        "source_agent": row["source_agent"],
                        "confidence": row["confidence"],
                        "verified_state": row["verified_state"],
                        "tags": _safe_json_list(row["tags_json"]),
                        "keywords": _safe_json_list(row["keywords_json"]),
                        "upsert_key": row["upsert_key"] or "",
                        "status": "archived",
                        "created_at": row["created_at"],
                        "updated_at": ts,
                        "content_hash": row["content_hash"],
                    }
                    arch_path = self._entry_path(row["id"], row["kind"], archived=True)
                    rel_path = str(arch_path.relative_to(self.root))
                    if arch_path.exists():
                        backup_bytes = arch_path.read_bytes()

                    self._upsert_db_row(conn, meta, body, rel_path)
                    _atomic_write(arch_path, _render_entry_markdown(meta, body))
                    wrote_file = True
            except Exception as exc:
                if wrote_file and arch_path is not None:
                    try:
                        if backup_bytes is not None:
                            _atomic_write_bytes(arch_path, backup_bytes)
                        elif arch_path.exists():
                            arch_path.unlink()
                    except OSError:
                        pass
                log_error(
                    self.state_dir,
                    component="store",
                    agent=source_agent or "unknown",
                    message=f"forget failed for {entry_id}",
                    exc=exc,
                    context={"entry_id": entry_id},
                )
                raise

            if old_path and arch_path and old_path.exists() and old_path.resolve() != arch_path.resolve():
                try:
                    old_path.unlink()
                except OSError:
                    pass

            self._compile_core_unlocked()
            self._invalidate_cache()
            self.git_commit(f"memory(archive): {entry_id} [{source_agent}]")

        self._maybe_sync_obsidian_unlocked()
        return {"status": "archived", "id": entry_id, "path": str(arch_path)}

    def _retry_on_schema_error(self, fn):
        try:
            return fn()
        except sqlite3.OperationalError as exc:
            msg = str(exc).lower()
            if any(tok in msg for tok in ("no such", "schema", "malformed", "has no column")):
                log_error(
                    self.state_dir,
                    component="store",
                    message="Detected SQLite schema drift during read/search; attempting self-heal",
                    exc=exc,
                    level="WARNING",
                )
                self.close()
                self._initialized = False
                self._invalidate_cache()
                self.ensure_initialized(init_git=False)
                return fn()
            raise

    def find_by_upsert_key(self, upsert_key: str) -> Optional[Dict[str, Any]]:
        if not upsert_key:
            return None
        self.ensure_initialized(init_git=False)

        def _op():
            conn = self._get_read_conn()
            row = conn.execute(
                "SELECT * FROM entries WHERE upsert_key = ? AND status = 'active' ORDER BY updated_at DESC LIMIT 1",
                (upsert_key,),
            ).fetchone()
            return self._row_to_dict(row, include_body=True) if row else None

        return self._retry_on_schema_error(_op)

    def read(self, entry_id: str) -> Optional[Dict[str, Any]]:
        self.ensure_initialized(init_git=False)
        entry_id = str(entry_id or "").strip()
        if not entry_id:
            return None

        def _op():
            conn = self._get_read_conn()
            ver = self._cache_version(conn)
            cache_key = ("read", entry_id)
            cached = self._cache_get(cache_key, ver)
            if cached is not None:
                return dict(cached)
            row = conn.execute("SELECT * FROM entries WHERE id = ?", (entry_id,)).fetchone()
            if not row:
                return None
            res = self._row_to_dict(row, include_body=True)
            self._cache_put(cache_key, ver, res)
            return dict(res)

        return self._retry_on_schema_error(_op)

    def read_many(self, entry_ids: List[str]) -> List[Dict[str, Any]]:
        """Batch-read multiple entries in a single SQLite query, preserving requested order."""
        self.ensure_initialized(init_git=False)
        clean_ids = list(dict.fromkeys(str(eid).strip() for eid in entry_ids if str(eid).strip()))
        if not clean_ids:
            return []

        def _op():
            conn = self._get_read_conn()
            ver = self._cache_version(conn)
            cache_key = ("read_many", tuple(clean_ids))
            cached = self._cache_get(cache_key, ver)
            if cached is not None:
                return [dict(item) for item in cached]
            placeholders = ",".join("?" for _ in clean_ids)
            rows = conn.execute(f"SELECT * FROM entries WHERE id IN ({placeholders})", clean_ids).fetchall()
            by_id = {r["id"]: self._row_to_dict(r, include_body=True) for r in rows}
            res = [by_id[eid] for eid in clean_ids if eid in by_id]
            self._cache_put(cache_key, ver, res)
            return [dict(item) for item in res]

        return self._retry_on_schema_error(_op)

    def _row_to_dict(
        self,
        row: sqlite3.Row,
        include_body: bool = False,
        match_snippet: Optional[str] = None,
    ) -> Dict[str, Any]:
        d = {
            "id": row["id"],
            "kind": row["kind"],
            "title": row["title"],
            "scope": row["scope"],
            "source_agent": row["source_agent"],
            "confidence": row["confidence"],
            "verified_state": row["verified_state"],
            "tags": _safe_json_list(row["tags_json"]),
            "keywords": _safe_json_list(row["keywords_json"]),
            "status": row["status"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "path": str(self.root / row["rel_path"]),
        }
        if include_body:
            d["body"] = row["body"]
        else:
            preview = row["preview"] if "preview" in row.keys() and row["preview"] else ""
            if not preview and "body" in row.keys():
                s = re.sub(r"\s+", " ", row["body"]).strip()
                preview = s[:260] + ("..." if len(s) > 260 else "")
            d["preview"] = preview
            if match_snippet:
                d["snippet"] = re.sub(r"\s+", " ", match_snippet).strip()
            else:
                d["snippet"] = preview
        return d

    def _build_fts_queries(self, query: str) -> Tuple[Optional[str], Optional[str]]:
        """Build (strict_query, relaxed_query) using explicit column filters and compact CJK bigrams."""
        norm = unicodedata.normalize("NFKC", query or "").strip()
        if not norm:
            return None, None

        strict_groups: List[str] = []
        relaxed_terms: List[str] = []

        for w in WORD_RE.findall(norm):
            clean = w.replace('"', "").strip(".:/-")
            if len(clean) >= 2:
                term = f'{{title keywords tags scope body}}:"{clean}"*'
                strict_groups.append(term)
                relaxed_terms.append(term)

        for run in CJK_RUN_RE.findall(norm):
            if len(run) == 1:
                term = f'cjk_bigrams:"{run}"'
                strict_groups.append(term)
                relaxed_terms.append(term)
            else:
                all_bg = [run[i : i + 2] for i in range(len(run) - 1)]
                for bg in all_bg:
                    relaxed_terms.append(f'cjk_bigrams:"{bg}"')
                core_bg = [run[i : i + 2] for i in range(0, len(run) - 1, 2)]
                if run[-2:] not in core_bg:
                    core_bg.append(run[-2:])
                core_bg = list(dict.fromkeys(core_bg))[:6]
                if len(core_bg) == 1:
                    strict_groups.append(f'cjk_bigrams:"{core_bg[0]}"')
                else:
                    inner = " AND ".join(f'"{bg}"' for bg in core_bg)
                    strict_groups.append(f"cjk_bigrams:({inner})")

        strict_dedup = list(dict.fromkeys(strict_groups))[:10]
        relaxed_dedup = list(dict.fromkeys(relaxed_terms))[:24]
        if not relaxed_dedup:
            return None, None
        strict_q = " AND ".join(strict_dedup) if strict_dedup else None
        relaxed_q = " OR ".join(relaxed_dedup)
        return strict_q, relaxed_q

    def _scope_boost(self, scope: str, cwd: Optional[str]) -> float:
        if not cwd:
            return 1.0
        cwd_norm = str(pathlib.Path(cwd).expanduser()).rstrip("/")
        if not cwd_norm:
            return 1.0
        if scope == "global":
            return 1.05
        if cwd_norm in scope or (scope.startswith("/") and cwd_norm.startswith(scope.rstrip("/"))):
            return 2.4
        base = pathlib.Path(cwd_norm).name.lower()
        if len(base) >= 3 and base in scope.lower():
            return 1.8
        return 1.0

    def _run_fts_stage(
        self,
        conn: sqlite3.Connection,
        fts_query: str,
        kind: Optional[str],
        include_rollouts: bool,
        cand_limit: int,
    ) -> List[sqlite3.Row]:
        sql = f"""
            SELECT {_META_SELECT},
                   entries_fts.rank AS rank
            FROM entries_fts
            JOIN entries e ON e.rowid = entries_fts.rowid
            WHERE entries_fts MATCH ? AND e.status = 'active'
        """
        params: List[Any] = [fts_query]
        if kind:
            sql += " AND e.kind = ?"
            params.append(kind)
        elif not include_rollouts:
            sql += " AND e.kind != 'rollout'"
        sql += " ORDER BY entries_fts.rank LIMIT ?"
        params.append(cand_limit)
        try:
            return conn.execute(sql, params).fetchall()
        except sqlite3.OperationalError as exc:
            msg = str(exc).lower()
            if "fts5: syntax error" in msg or "unterminated string" in msg:
                log_error(
                    self.state_dir,
                    component="store",
                    message="FTS5 query syntax rejected; falling back",
                    exc=exc,
                    context={"fts_query": fts_query},
                    level="WARNING",
                )
                return []
            log_error(
                self.state_dir,
                component="store",
                message="FTS5 query failed with operational error",
                exc=exc,
                context={"fts_query": fts_query},
            )
            raise

    @staticmethod
    def _extract_query_terms(norm_q: str) -> List[str]:
        raw_terms: List[str] = []
        for tok in re.findall(r"\d+[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff]+", norm_q):
            raw_terms.append(tok)
        for run in CJK_RUN_RE.findall(norm_q):
            raw_terms.append(run)
        for w in WORD_RE.findall(norm_q):
            clean = w.replace('"', "").strip(".:/-")
            if len(clean) >= 2:
                raw_terms.append(clean)
        dedup = list(dict.fromkeys(t for t in raw_terms if t))
        dedup.sort(key=len, reverse=True)
        return dedup[:16]

    @staticmethod
    def _extract_context_snippet(
        body: str,
        norm_q: str,
        query_terms: List[str],
        fallback: str,
        max_len: int = 240,
    ) -> str:
        if not body or not query_terms:
            return fallback
        flat = re.sub(r"\s+", " ", body).strip()
        if not flat:
            return fallback

        pat = re.compile("|".join(re.escape(t) for t in query_terms), re.IGNORECASE)
        idx = -1
        if len(norm_q) >= 2:
            idx = flat.lower().find(norm_q.lower())
        if idx == -1:
            m = pat.search(flat)
            if not m:
                return fallback
            idx = m.start()

        start = max(0, idx - 50)
        end = min(len(flat), start + max_len)
        win = flat[start:end]
        highlighted = pat.sub(lambda mm: f"«{mm.group(0)}»", win)
        prefix = "…" if start > 0 else ""
        suffix = "…" if end < len(flat) else ""
        return f"{prefix}{highlighted}{suffix}"

    def search(
        self,
        query: str = "",
        cwd: Optional[str] = None,
        kind: Optional[str] = None,
        limit: int = 8,
        include_rollouts: bool = True,
        include_body: bool = False,
    ) -> List[Dict[str, Any]]:
        self.ensure_initialized(init_git=False)
        limit = max(1, min(int(limit or 8), 30))
        norm_q = unicodedata.normalize("NFKC", query or "").strip()
        cwd_norm = str(pathlib.Path(cwd).expanduser()) if cwd else None

        def _op():
            conn = self._get_read_conn()
            ver = self._cache_version(conn)
            cache_key = ("search", norm_q, cwd_norm, kind, limit, bool(include_rollouts), bool(include_body))
            cached = self._cache_get(cache_key, ver)
            if cached is not None:
                return [dict(item) for item in cached]

            strict_q, relaxed_q = self._build_fts_queries(norm_q)
            cand_limit = min(48, max(24, limit * 4))

            if norm_q:
                tagged_rows: List[Tuple[int, sqlite3.Row]] = []
                seen_ids = set()
                if strict_q:
                    for r in self._run_fts_stage(conn, strict_q, kind, include_rollouts, cand_limit):
                        if r["id"] not in seen_ids:
                            seen_ids.add(r["id"])
                            tagged_rows.append((1, r))
                if relaxed_q and len(tagged_rows) < limit and relaxed_q != strict_q:
                    for r in self._run_fts_stage(conn, relaxed_q, kind, include_rollouts, cand_limit):
                        if r["id"] not in seen_ids:
                            seen_ids.add(r["id"])
                            tagged_rows.append((0, r))
                            if len(tagged_rows) >= cand_limit:
                                break
                # Safe LIKE fallback if FTS query returned nothing (e.g., unusual symbols/single char)
                if not tagged_rows:
                    like_pat = f"%{_escape_like(norm_q)}%"
                    sql = (
                        f"SELECT {_META_SELECT}, -1.0 AS rank FROM entries e "
                        "WHERE e.status = 'active' AND ("
                        "e.title LIKE ? ESCAPE '\\' "
                        "OR e.keywords_json LIKE ? ESCAPE '\\' "
                        "OR e.preview LIKE ? ESCAPE '\\' "
                        "OR e.body LIKE ? ESCAPE '\\'"
                        ")"
                    )
                    params: List[Any] = [like_pat, like_pat, like_pat, like_pat]
                    if kind:
                        sql += " AND e.kind = ?"
                        params.append(kind)
                    elif not include_rollouts:
                        sql += " AND e.kind != 'rollout'"
                    sql += " ORDER BY e.updated_at DESC LIMIT ?"
                    params.append(cand_limit)
                    for r in conn.execute(sql, params).fetchall():
                        tagged_rows.append((1, r))

                candidates: List[Tuple[int, float, sqlite3.Row, bool]] = []
                q_low = norm_q.lower()
                for is_strict, r in tagged_rows:
                    base_score = max(0.1, -float(r["rank"]))
                    meta_phrase = bool(
                        q_low
                        and (
                            q_low in r["title"].lower()
                            or q_low in r["preview"].lower()
                            or q_low in r["keywords_json"].lower()
                        )
                    )
                    sub_bonus = 1.6 if meta_phrase else 1.0
                    weight = KIND_WEIGHT.get(r["kind"], 1.0)
                    s_boost = self._scope_boost(r["scope"], cwd_norm)
                    score = base_score * sub_bonus * weight * s_boost
                    candidates.append((is_strict, score, r, meta_phrase))

                candidates.sort(key=lambda x: (x[0], x[1]), reverse=True)
                shortlist = candidates[: max(limit * 2, 16)]

                bodies_by_id: Dict[str, str] = {}
                if shortlist:
                    sl_ids = [r["id"] for _, _, r, _ in shortlist]
                    placeholders = ",".join("?" for _ in sl_ids)
                    for brow in conn.execute(f"SELECT id, body FROM entries WHERE id IN ({placeholders})", sl_ids):
                        bodies_by_id[brow["id"]] = brow["body"]

                rescored: List[Tuple[int, float, sqlite3.Row]] = []
                for is_strict, score, r, meta_phrase in shortlist:
                    body_text = bodies_by_id.get(r["id"], "")
                    if not meta_phrase and q_low and q_low in body_text.lower():
                        score *= 1.4
                    rescored.append((is_strict, score, r))

                rescored.sort(key=lambda x: (x[0], x[1]), reverse=True)
                top = rescored[:limit]
                query_terms = self._extract_query_terms(norm_q)

                results = []
                for _, score, r in top:
                    body_text = bodies_by_id.get(r["id"], "")
                    ctx_snippet = self._extract_context_snippet(body_text, norm_q, query_terms, r["preview"])
                    item = self._row_to_dict(r, include_body=False, match_snippet=ctx_snippet)
                    item["score"] = round(score, 3)
                    if include_body:
                        item["body"] = body_text
                    results.append(item)
            else:
                sql = f"SELECT {_META_SELECT} FROM entries e WHERE e.status = 'active'"
                params = []
                if kind:
                    sql += " AND e.kind = ?"
                    params.append(kind)
                elif not include_rollouts:
                    sql += " AND e.kind != 'rollout'"
                sql += " ORDER BY e.updated_at DESC LIMIT ?"
                params.append(cand_limit)
                rows = conn.execute(sql, params).fetchall()
                noq_candidates: List[Tuple[float, sqlite3.Row]] = []
                for idx, r in enumerate(rows):
                    recency = max(0.2, 1.0 - idx * 0.01)
                    weight = KIND_WEIGHT.get(r["kind"], 1.0)
                    s_boost = self._scope_boost(r["scope"], cwd_norm)
                    noq_candidates.append((recency * weight * s_boost, r))

                noq_candidates.sort(key=lambda x: x[0], reverse=True)
                top_noq = noq_candidates[:limit]
                bodies_by_id = {}
                if include_body and top_noq:
                    top_ids = [r["id"] for _, r in top_noq]
                    placeholders = ",".join("?" for _ in top_ids)
                    for brow in conn.execute(f"SELECT id, body FROM entries WHERE id IN ({placeholders})", top_ids):
                        bodies_by_id[brow["id"]] = brow["body"]

                results = []
                for score, r in top_noq:
                    item = self._row_to_dict(r, include_body=False)
                    item["score"] = round(score, 3)
                    if include_body:
                        item["body"] = bodies_by_id.get(r["id"], "")
                    results.append(item)

            self._cache_put(cache_key, ver, results)
            return [dict(item) for item in results]

        return self._retry_on_schema_error(_op)

    def _read_core_cached(self) -> str:
        if not self.core_path.exists():
            with self._lock():
                self._compile_core_unlocked()
        if not self.core_path.exists():
            return ""
        st = self.core_path.stat()
        if self._core_cache is not None:
            c_mtime, c_size, c_text = self._core_cache
            if c_mtime == st.st_mtime_ns and c_size == st.st_size:
                return c_text
        text = self.core_path.read_text(encoding="utf-8")
        self._core_cache = (st.st_mtime_ns, st.st_size, text)
        return text

    def get_context(self, cwd: Optional[str] = None, query: Optional[str] = None, max_bytes: int = 12_000) -> str:
        """Assemble compact startup context: core.md + CWD/query-specific top memories."""
        self.ensure_initialized(init_git=False)
        max_bytes = max(512, min(int(max_bytes or 12_000), 64_000))
        core_text = self._read_core_cached()
        parts = [core_text.strip()]

        if cwd or query:
            matches = self.search(query=query or "", cwd=cwd, limit=6, include_rollouts=False)
            scoped = []
            for m in matches:
                if cwd and self._scope_boost(m["scope"], cwd) > 1.2:
                    scoped.append(m)
                elif query:
                    scoped.append(m)
            if scoped:
                lines = ["## Relevant Memories for Current Context"]
                if cwd:
                    lines.append(f"- cwd: `{cwd}`")
                for m in scoped[:5]:
                    lines.append(f"- [{m['id']}] **{m['title']}** ({m['kind']}, updated {m['updated_at'][:10]})")
                    lines.append(f"  - scope: `{m['scope']}`")
                    lines.append(f"  - preview: {m['preview']}")
                parts.append("\n".join(lines))

        combined = "\n\n".join(p for p in parts if p)
        encoded = combined.encode("utf-8")
        if len(encoded) > max_bytes:
            combined = encoded[: max_bytes - 80].decode("utf-8", errors="ignore").rstrip()
            combined += "\n\n...[truncated; use `memory_search` / `memory_read` for details]\n"
        return combined

    def rebuild_index(self, compile_core: bool = True) -> Dict[str, Any]:
        """Rebuild SQLite FTS5 index from Markdown files on disk (Markdown is Source of Truth)."""
        self.ensure_initialized(init_git=False)
        count = 0
        errors: List[Dict[str, str]] = []
        with self._lock():
            with self._managed_conn(immediate=True) as conn:
                conn.execute("DROP TABLE IF EXISTS entries_fts")
                conn.execute(
                    """
                    CREATE VIRTUAL TABLE entries_fts USING fts5(
                        title,
                        keywords,
                        tags,
                        scope,
                        body,
                        cjk_bigrams,
                        tokenize='unicode61 remove_diacritics 2'
                    )
                    """
                )
                conn.execute("DELETE FROM entries")
                conn.execute(_FTS_RANK_SQL)
                conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

                for md_path in sorted(self.entries_dir.rglob("*.md")):
                    try:
                        raw = md_path.read_text(encoding="utf-8")
                        meta, body = _parse_frontmatter(raw)
                        if not meta.get("id"):
                            meta["id"] = md_path.stem
                        if not meta.get("kind"):
                            parent_name = md_path.parent.name
                            meta["kind"] = {
                                "profile": "preference",
                                "tips": "tip",
                                "projects": "project",
                                "playbooks": "playbook",
                                "episodes": "episode",
                                "rollouts": "rollout",
                            }.get(parent_name, "episode")
                        if not meta.get("title"):
                            meta["title"] = meta["id"]
                        if md_path.parent.name == "archive":
                            meta["status"] = "archived"
                        rel_path = str(md_path.relative_to(self.root))
                        self._upsert_db_row(conn, meta, body, rel_path)
                        count += 1
                    except Exception as exc:
                        err_info = {"path": str(md_path), "error": f"{type(exc).__name__}: {exc}"}
                        errors.append(err_info)
                        log_error(
                            self.state_dir,
                            component="store",
                            message="Failed to index markdown file during rebuild_index",
                            exc=exc,
                            context={"path": str(md_path)},
                        )
            if compile_core:
                self._compile_core_unlocked()
            self._invalidate_cache()
        self._maybe_sync_obsidian_unlocked()
        return {
            "indexed_entries": count,
            "core_bytes": self.core_path.stat().st_size if self.core_path.exists() else 0,
            "errors": errors,
        }

    def _maybe_sync_obsidian_unlocked(self) -> None:
        """Mirror production store to Obsidian vault outside global store lock."""
        auto_flag = os.environ.get("SHARED_MEMORY_OBSIDIAN_AUTO", "1").strip().lower()
        if auto_flag in ("0", "false", "no", "off"):
            return
        explicit_target = os.environ.get("SHARED_MEMORY_OBSIDIAN_DIR")
        if self.root != DEFAULT_ROOT.expanduser().resolve() and not explicit_target:
            return
        try:
            self.state_dir.mkdir(parents=True, exist_ok=True)
            with open(self.obsidian_lock_path, "a+", encoding="utf-8") as lf:
                try:
                    fcntl.flock(lf.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    return
                try:
                    from obsidian_sync import sync_to_obsidian

                    sync_to_obsidian(self.root)
                finally:
                    fcntl.flock(lf.fileno(), fcntl.LOCK_UN)
        except Exception as exc:
            log_error(
                self.state_dir,
                component="obsidian_sync",
                message="Obsidian iCloud mirror sync failed",
                exc=exc,
            )

    def _compile_core_unlocked(self) -> None:
        """Compile ~/.shared-memory/core.md within CORE_MAX_BYTES budget."""
        with self._managed_conn(immediate=False) as conn:
            profiles = conn.execute(
                "SELECT * FROM entries WHERE status='active' AND kind IN ('profile','preference','rule') ORDER BY CASE kind WHEN 'profile' THEN 0 WHEN 'rule' THEN 1 ELSE 2 END, updated_at DESC"
            ).fetchall()
            tips = conn.execute(
                "SELECT * FROM entries WHERE status='active' AND kind='tip' ORDER BY updated_at DESC"
            ).fetchall()
            playbooks = conn.execute(
                "SELECT * FROM entries WHERE status='active' AND kind='playbook' ORDER BY title ASC"
            ).fetchall()
            recent = conn.execute(
                "SELECT * FROM entries WHERE status='active' AND kind IN ('project','decision','failure','episode') ORDER BY updated_at DESC LIMIT 45"
            ).fetchall()
            total_active = conn.execute("SELECT COUNT(*) FROM entries WHERE status='active'").fetchone()[0]

        try:
            rel_home = self.root.resolve().relative_to(pathlib.Path.home().resolve())
            display_root = f"~/{rel_home.as_posix()}/"
        except ValueError:
            display_root = f"{self.root.resolve()}/"

        lines: List[str] = [
            "# Shared Agent Memory (Core Brief)",
            "",
            f"- Store: `{display_root}` (Single Source of Truth across AI agents)",
            f"- Active entries: {total_active} | Compiled: {now_iso()}",
            "- Deep recall / write: use MCP `shared-memory` (`memory_search`, `memory_read`, `memory_save`, `memory_update`).",
            "",
        ]

        if profiles:
            lines.append("## User Profile & Core Preferences")
            lines.append("")
            for row in profiles:
                body = row["body"].strip()
                if row["kind"] == "profile":
                    lines.append(f"### {row['title']} (`{row['id']}`)")
                    lines.append(body)
                    lines.append("")
                else:
                    for b_line in body.splitlines():
                        s = b_line.strip()
                        if not s or s.startswith("#"):
                            continue
                        if s.startswith("- "):
                            lines.append(s)
                        else:
                            lines.append(f"- {s}")
            lines.append("")

        if tips:
            lines.append("## General Tips & Verification Boundaries")
            lines.append("")
            for row in tips:
                for b_line in row["body"].strip().splitlines():
                    s = b_line.strip()
                    if not s or s.startswith("#"):
                        continue
                    lines.append(s if s.startswith("- ") else f"- {s}")
            lines.append("")

        if playbooks:
            lines.append("## Available Playbooks (use `memory_read` when relevant)")
            lines.append("")
            for row in playbooks:
                body_clean = row["body"].strip()
                if body_clean.startswith("---\n"):
                    end_fm = body_clean.find("\n---\n", 4)
                    if end_fm != -1:
                        body_clean = body_clean[end_fm + 5 :].strip()
                first_line = next(
                    (
                        l.strip()
                        for l in body_clean.splitlines()
                        if l.strip() and not l.startswith("#") and l.strip() != "---"
                    ),
                    "",
                )
                suffix = f" — {first_line[:120]}" if first_line else ""
                lines.append(f"- `{row['id']}`: **{row['title']}**{suffix}")
            lines.append("")

        if recent:
            lines.append("## Recent Project & Episode Index")
            lines.append("")
            current_bytes = len("\n".join(lines).encode("utf-8"))
            budget = CORE_MAX_BYTES - 260
            for row in recent:
                kws = ", ".join(_safe_json_list(row["keywords_json"])[:5])
                kw_part = f" [{kws}]" if kws else ""
                entry_line = f"- `{row['id']}` ({row['updated_at'][:10]}, {row['kind']}): **{row['title']}**{kw_part} — scope: `{row['scope']}`"
                add_bytes = len((entry_line + "\n").encode("utf-8"))
                if current_bytes + add_bytes > budget:
                    lines.append("- *(more entries indexed in SQLite FTS5; query with `memory_search`)*")
                    break
                lines.append(entry_line)
                current_bytes += add_bytes
            lines.append("")

        text = "\n".join(lines).strip() + "\n"
        encoded = text.encode("utf-8")
        if len(encoded) > CORE_MAX_BYTES:
            text = encoded[: CORE_MAX_BYTES - 90].decode("utf-8", errors="ignore").rstrip()
            text += "\n\n*(truncated to budget; use `memory_search` for full memory)*\n"
        _atomic_write(self.core_path, text)

    def status(self) -> Dict[str, Any]:
        self.ensure_initialized(init_git=False)
        with self._managed_conn(immediate=False) as conn:
            by_kind = {
                r["kind"]: r["cnt"]
                for r in conn.execute(
                    "SELECT kind, COUNT(*) AS cnt FROM entries WHERE status='active' GROUP BY kind"
                ).fetchall()
            }
            by_agent = {
                r["source_agent"]: r["cnt"]
                for r in conn.execute(
                    "SELECT source_agent, COUNT(*) AS cnt FROM entries WHERE status='active' GROUP BY source_agent"
                ).fetchall()
            }
            archived = conn.execute("SELECT COUNT(*) FROM entries WHERE status='archived'").fetchone()[0]
            fts_rows = conn.execute("SELECT COUNT(*) FROM entries_fts").fetchone()[0]
            db_uv = int(conn.execute("PRAGMA user_version").fetchone()[0])
            latest = conn.execute(
                "SELECT id, title, updated_at, source_agent FROM entries WHERE status='active' ORDER BY updated_at DESC LIMIT 5"
            ).fetchall()
        disk_md_count = sum(1 for _ in self.entries_dir.rglob("*.md")) if self.entries_dir.exists() else 0
        return {
            "root": str(self.root),
            "core_path": str(self.core_path),
            "core_bytes": self.core_path.stat().st_size if self.core_path.exists() else 0,
            "db_path": str(self.db_path),
            "schema_version": SCHEMA_VERSION,
            "db_user_version": db_uv,
            "active_total": sum(by_kind.values()),
            "archived_total": archived,
            "fts_rows": fts_rows,
            "disk_md_count": disk_md_count,
            "by_kind": by_kind,
            "by_source_agent": by_agent,
            "latest": [dict(r) for r in latest],
            "recent_errors": summarize_recent_errors(self.state_dir),
        }

    @staticmethod
    def _find_stale_mcp_processes() -> List[Dict[str, Any]]:
        harness_dir = pathlib.Path(__file__).resolve().parent
        code_files = [
            harness_dir / "store.py",
            harness_dir / "mcp_server.py",
            harness_dir / "log_util.py",
        ]
        latest_mtime = max((p.stat().st_mtime for p in code_files if p.exists()), default=0.0)
        if not latest_mtime:
            return []
        try:
            env = {**os.environ, "LC_ALL": "C"}
            res = subprocess.run(
                ["ps", "-eo", "pid,lstart,command"],
                capture_output=True,
                text=True,
                timeout=5,
                env=env,
            )
            if res.returncode != 0:
                return []
        except Exception:
            return []

        stale: List[Dict[str, Any]] = []
        # Example ps line: "89143 Sat Dec  5 14:40:51 2026 /.../mcp_server.py --agent antigravity"
        line_re = re.compile(
            r"^\s*(\d+)\s+([A-Z][a-z]{2}\s+[A-Z][a-z]{2}\s+\d+\s+\d{2}:\d{2}:\d{2}\s+\d{4})\s+(.*)$"
        )
        for line in res.stdout.splitlines()[1:]:
            if "mcp_server.py" not in line:
                continue
            m = line_re.match(line)
            if not m:
                continue
            pid_s, lstart_s, cmd = m.groups()
            if int(pid_s) == os.getpid():
                continue
            try:
                started_dt = datetime.datetime.strptime(" ".join(lstart_s.split()), "%a %b %d %H:%M:%S %Y")
                started_ts = started_dt.timestamp()
            except ValueError:
                continue
            if started_ts < latest_mtime:
                agent_m = re.search(r"--agent\s+(\S+)", cmd)
                stale.append(
                    {
                        "pid": int(pid_s),
                        "agent": agent_m.group(1) if agent_m else "unknown",
                        "started": started_dt.isoformat(),
                        "command": cmd[:180],
                    }
                )
        return stale

    def doctor(self, fix: bool = False) -> Dict[str, Any]:
        """Inspect DB/FTS5/disk/git/process health, optionally repairing index and git sync."""
        self.ensure_initialized(init_git=False)

        def _collect() -> Dict[str, Any]:
            disk_mds = (
                sorted(p.relative_to(self.root).as_posix() for p in self.entries_dir.rglob("*.md"))
                if self.entries_dir.exists()
                else []
            )
            with self._managed_conn(immediate=False) as conn:
                schema_status, db_uv, schema_detail = self._inspect_schema(conn)
                integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
                fts_ok = True
                fts_error = None
                try:
                    conn.execute("INSERT INTO entries_fts(entries_fts) VALUES('integrity-check')")
                except sqlite3.Error as exc:
                    fts_ok = False
                    fts_error = f"{type(exc).__name__}: {exc}"

                db_rows = conn.execute("SELECT id, rel_path, status FROM entries").fetchall()
                db_paths = {r["rel_path"] for r in db_rows}
                active_cnt = sum(1 for r in db_rows if r["status"] == "active")
                fts_cnt = conn.execute("SELECT COUNT(*) FROM entries_fts").fetchone()[0]
                fts_orphans = conn.execute(
                    "SELECT COUNT(*) FROM entries_fts WHERE rowid NOT IN (SELECT rowid FROM entries WHERE status='active')"
                ).fetchone()[0]
                active_missing_fts = [
                    r["id"]
                    for r in conn.execute(
                        "SELECT id FROM entries WHERE status='active' AND rowid NOT IN (SELECT rowid FROM entries_fts)"
                    ).fetchall()
                ]

            missing_from_db = sorted(set(disk_mds) - db_paths)
            missing_from_disk = sorted(db_paths - set(disk_mds))

            git_dirty: List[str] = []
            if (self.root / ".git").exists():
                try:
                    st = subprocess.run(
                        ["git", "status", "--porcelain", "--", "entries", "core.md", ".gitignore"],
                        cwd=str(self.root),
                        capture_output=True,
                        text=True,
                        timeout=5,
                    )
                    if st.returncode == 0 and st.stdout.strip():
                        git_dirty = [ln for ln in st.stdout.splitlines() if ln.strip()]
                except Exception:
                    pass

            stale_mcp = self._find_stale_mcp_processes()
            recent_errors = summarize_recent_errors(self.state_dir)
            healthy = (
                schema_status == "ok"
                and integrity == "ok"
                and fts_ok
                and not missing_from_db
                and not missing_from_disk
                and fts_orphans == 0
                and not active_missing_fts
                and active_cnt == fts_cnt
            )
            return {
                "healthy": healthy,
                "schema": {"status": schema_status, "db_user_version": db_uv, "detail": schema_detail},
                "sqlite_integrity": integrity,
                "fts_integrity": {"ok": fts_ok, "error": fts_error},
                "counts": {
                    "disk_md": len(disk_mds),
                    "db_total": len(db_rows),
                    "db_active": active_cnt,
                    "fts_rows": fts_cnt,
                },
                "drift": {
                    "on_disk_missing_from_db": missing_from_db,
                    "in_db_missing_from_disk": missing_from_disk,
                    "fts_orphans": fts_orphans,
                    "active_missing_from_fts": active_missing_fts,
                },
                "git_dirty_managed": git_dirty,
                "stale_mcp_processes": stale_mcp,
                "recent_errors": recent_errors,
            }

        before = _collect()
        if not fix:
            return before

        actions: List[str] = []
        rebuilt = self.rebuild_index(compile_core=True)
        actions.append(f"rebuilt_index({rebuilt['indexed_entries']} entries)")
        if self.git_commit("memory(doctor): rebuild index and sync untracked entries"):
            actions.append("git_committed")

        after = _collect()
        after["fix_applied"] = actions
        after["before_healthy"] = before["healthy"]
        return after
