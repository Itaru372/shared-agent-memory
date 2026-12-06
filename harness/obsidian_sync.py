#!/usr/bin/env python3
"""One-way differential mirror from ~/.shared-memory/ to an Obsidian Vault (iCloud or local).

Keeps ~/.shared-memory/ as the sole Single Source of Truth while making all
memories cleanly browsable in Obsidian (including mobile Obsidian via iCloud Drive).
Zero external dependencies (Python 3.9+ stdlib only).
"""

import datetime
import json
import os
import pathlib
import sys
import tempfile
from typing import Any, Dict, List, Optional, Tuple

HARNESS_DIR = pathlib.Path(__file__).resolve().parent
if str(HARNESS_DIR) not in sys.path:
    sys.path.insert(0, str(HARNESS_DIR))

from log_util import log_error  # noqa: E402

DEFAULT_OBSIDIAN_DIR = (
    pathlib.Path.home()
    / "Library/Mobile Documents/iCloud~md~obsidian/Documents/Shared Memory"
)

MANAGED_SUBDIRS = ("profile", "tips", "projects", "playbooks", "episodes", "rollouts", "archive")


def _now_str() -> str:
    return datetime.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %z")


def _atomic_write_if_changed(path: pathlib.Path, content: str) -> bool:
    """Write content atomically only when UTF-8 text differs, avoiding iCloud churn."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        try:
            if path.read_text(encoding="utf-8") == content:
                return False
        except OSError:
            pass
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(content)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
    return True


def _parse_frontmatter_min(raw: str) -> Tuple[Dict[str, Any], str]:
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    if not raw.startswith("---\n"):
        return {}, raw
    end = raw.find("\n---\n", 4)
    if end == -1:
        return {}, raw
    meta: Dict[str, Any] = {}
    for line in raw[4:end].splitlines():
        line = line.strip()
        if not line or line.startswith("#") or ":" not in line:
            continue
        k, v = line.split(":", 1)
        k = k.strip()
        v = v.strip()
        if v.startswith("[") or v.startswith("{") or (v.startswith('"') and v.endswith('"')):
            try:
                meta[k] = json.loads(v)
            except ValueError:
                meta[k] = v.strip('"')
        else:
            meta[k] = v
    return meta, raw[end + 5 :].lstrip("\n")


def _safe_link_label(text: str) -> str:
    return (text or "").replace("|", "｜").replace("[", "(").replace("]", ")").replace("\n", " ").strip()


def _build_home_md(
    entries_by_sub: Dict[str, List[Tuple[str, Dict[str, Any]]]],
    lang: str = "en",
) -> str:
    active_count = sum(len(entries_by_sub.get(s, [])) for s in MANAGED_SUBDIRS if s != "archive")
    archived_count = len(entries_by_sub.get("archive", []))
    recent_pool: List[Tuple[str, str, Dict[str, Any]]] = []
    for sub in ("projects", "episodes", "tips", "profile", "playbooks"):
        for stem, meta in entries_by_sub.get(sub, []):
            recent_pool.append((sub, stem, meta))
    recent_pool.sort(key=lambda item: str(item[2].get("updated_at") or ""), reverse=True)

    is_ja = (lang or "").strip().lower().startswith("ja")
    if is_ja:
        lines = [
            "# 共通記憶（Shared Memory）",
            "",
            "> [!info] ここは閲覧用の自動ミラーです（閲覧専用）",
            "> 複数の AI エージェントが共有している記憶 `~/.shared-memory/` を、更新があるたびに自動でミラーリングしています。",
            "> 本体は `~/.shared-memory/` にあるため、Obsidian 側からは閲覧専用として使うのが安全です。",
            "",
            f"- **最終同期**: {_now_str()}",
            f"- **有効な記憶**: {active_count} 件 / **アーカイブ済み**: {archived_count} 件",
            "- **まず読むまとめ**: [[Core_Brief|📋 Core Brief（全体サマリー）]]",
            "",
            "## カテゴリ別の件数",
            f"- プロフィール・好み (`profile/`): {len(entries_by_sub.get('profile', []))} 件",
            f"- 全般Tips (`tips/`): {len(entries_by_sub.get('tips', []))} 件",
            f"- プロジェクト・判断・失敗 (`projects/`): {len(entries_by_sub.get('projects', []))} 件",
            f"- プレイブック (`playbooks/`): {len(entries_by_sub.get('playbooks', []))} 件",
            f"- セッション記録 (`episodes/`): {len(entries_by_sub.get('episodes', []))} 件",
            f"- 過去ロールアウト (`rollouts/`): {len(entries_by_sub.get('rollouts', []))} 件",
            "",
        ]
    else:
        lines = [
            "# Shared Agent Memory",
            "",
            "> [!info] Auto-synced read-only mirror",
            "> This vault mirrors `~/.shared-memory/` (the single source of truth shared across your AI agents).",
            "> Treat this mirror as read-only; edit or add memories via MCP or the `shared-memory` CLI.",
            "",
            f"- **Last Synced**: {_now_str()}",
            f"- **Active Memories**: {active_count} | **Archived**: {archived_count}",
            "- **Start Here**: [[Core_Brief|📋 Core Brief (Summary)]]",
            "",
            "## Counts by Category",
            f"- Profile & Preferences (`profile/`): {len(entries_by_sub.get('profile', []))}",
            f"- General Tips (`tips/`): {len(entries_by_sub.get('tips', []))}",
            f"- Projects, Decisions & Failures (`projects/`): {len(entries_by_sub.get('projects', []))}",
            f"- Playbooks (`playbooks/`): {len(entries_by_sub.get('playbooks', []))}",
            f"- Session Episodes (`episodes/`): {len(entries_by_sub.get('episodes', []))}",
            f"- Imported Rollouts (`rollouts/`): {len(entries_by_sub.get('rollouts', []))}",
            "",
        ]

    def add_section(heading: str, sub: str, limit: int = 50):
        items = entries_by_sub.get(sub, [])
        if not items:
            return
        lines.append(f"## {heading}")
        lines.append("")
        for stem, meta in sorted(items, key=lambda x: str(x[1].get("updated_at") or ""), reverse=True)[:limit]:
            title = _safe_link_label(str(meta.get("title") or stem))
            date_s = str(meta.get("updated_at") or "")[:10]
            agent = str(meta.get("source_agent") or "")
            tag_info = f" ({date_s}, {agent})" if date_s else ""
            lines.append(f"- [[{sub}/{stem}|{title}]]{tag_info}")
        lines.append("")

    if is_ja:
        add_section("プロフィール・ユーザーの好み", "profile")
        add_section("全般Tips・確認ルール", "tips")
        add_section("プレイブック（手順書）", "playbooks")
    else:
        add_section("Profile & Preferences", "profile")
        add_section("General Tips & Verification Rules", "tips")
        add_section("Playbooks", "playbooks")

    if recent_pool:
        lines.append("## 最近の記憶（最新20件）" if is_ja else "## Recent Memories (Latest 20)")
        lines.append("")
        for sub, stem, meta in recent_pool[:20]:
            title = _safe_link_label(str(meta.get("title") or stem))
            date_s = str(meta.get("updated_at") or "")[:10]
            kind = str(meta.get("kind") or sub)
            agent = str(meta.get("source_agent") or "")
            lines.append(f"- [[{sub}/{stem}|{title}]] — `{kind}` / {date_s} / `{agent}`")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def sync_to_obsidian(
    store_root: pathlib.Path,
    target_dir: Optional[pathlib.Path] = None,
    lang: Optional[str] = None,
) -> Dict[str, Any]:
    """Mirror core.md and entries/**/*.md from store_root to an Obsidian vault."""
    src_root = pathlib.Path(store_root).expanduser().resolve()
    state_dir = src_root / "state"
    explicit_env = os.environ.get("SHARED_MEMORY_OBSIDIAN_DIR")
    resolved_lang = (lang or os.environ.get("SHARED_MEMORY_OBSIDIAN_LANG", "en")).strip().lower()
    is_ja = resolved_lang.startswith("ja")
    dst_root = pathlib.Path(target_dir or explicit_env or DEFAULT_OBSIDIAN_DIR).expanduser()

    # Guard against creating stray empty directories when default iCloud Obsidian root is absent
    if target_dir is None and not explicit_env and not dst_root.parent.exists():
        return {
            "target": str(dst_root),
            "written": 0,
            "skipped": 0,
            "removed": 0,
            "total_md": 0,
            "skipped_reason": "obsidian_icloud_parent_missing",
        }

    dst_root.mkdir(parents=True, exist_ok=True)
    written = 0
    skipped = 0
    removed = 0
    total_md = 0
    errors = 0

    core_src = src_root / "core.md"
    if core_src.is_file():
        try:
            core_body = core_src.read_text(encoding="utf-8")
            if is_ja:
                banner = (
                    "> [!note] 自動同期ミラー（[[00_Home|🏠 ホームへ戻る]]）\n"
                    "> このファイルは `~/.shared-memory/core.md` の自動コピーです。\n\n"
                )
            else:
                banner = (
                    "> [!note] Auto-synced mirror ([[00_Home|🏠 Back to Home]])\n"
                    "> This file is an auto-synced copy of `~/.shared-memory/core.md`.\n\n"
                )
            if _atomic_write_if_changed(dst_root / "Core_Brief.md", banner + core_body):
                written += 1
            else:
                skipped += 1
            total_md += 1
        except Exception as exc:
            errors += 1
            log_error(
                state_dir,
                component="obsidian_sync",
                message="Failed to mirror core.md",
                exc=exc,
                context={"path": str(core_src)},
                level="WARNING",
            )

    entries_src = src_root / "entries"
    entries_by_sub: Dict[str, List[Tuple[str, Dict[str, Any]]]] = {}

    for sub in MANAGED_SUBDIRS:
        src_sub = entries_src / sub
        dst_sub = dst_root / sub
        dst_sub.mkdir(parents=True, exist_ok=True)

        expected_names = set()
        sub_list: List[Tuple[str, Dict[str, Any]]] = []

        if src_sub.is_dir():
            for md_file in sorted(src_sub.glob("*.md")):
                expected_names.add(md_file.name)
                try:
                    raw = md_file.read_text(encoding="utf-8")
                    meta, _ = _parse_frontmatter_min(raw)
                    sub_list.append((md_file.stem, meta))
                    if _atomic_write_if_changed(dst_sub / md_file.name, raw):
                        written += 1
                    else:
                        skipped += 1
                    total_md += 1
                except Exception as exc:
                    errors += 1
                    log_error(
                        state_dir,
                        component="obsidian_sync",
                        message="Failed to mirror entry file",
                        exc=exc,
                        context={"path": str(md_file)},
                        level="WARNING",
                    )

        entries_by_sub[sub] = sub_list

        for existing in dst_sub.glob("*.md"):
            if existing.name not in expected_names:
                try:
                    existing.unlink()
                    removed += 1
                except OSError:
                    pass

    home_md = _build_home_md(entries_by_sub, lang=resolved_lang)
    if _atomic_write_if_changed(dst_root / "00_Home.md", home_md):
        written += 1
    else:
        skipped += 1
    total_md += 1

    return {
        "target": str(dst_root),
        "written": written,
        "skipped": skipped,
        "removed": removed,
        "total_md": total_md,
        "errors": errors,
    }


if __name__ == "__main__":
    default_store = pathlib.Path(
        os.environ.get("SHARED_MEMORY_HOME", str(pathlib.Path.home() / ".shared-memory"))
    )
    print(json.dumps(sync_to_obsidian(default_store), ensure_ascii=False, indent=2))
