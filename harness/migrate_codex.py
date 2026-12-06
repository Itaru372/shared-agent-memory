#!/usr/bin/env python3
"""Migrate existing Codex memories (~/.codex/memories/) into ~/.shared-memory/.

Idempotent via upsert_key. Does NOT delete or modify ~/.codex/memories/ so the
original data remains safely preserved as a read-only backup.
"""

import json
import pathlib
import re
import sys
from typing import Dict, List, Optional, Tuple

HARNESS_DIR = pathlib.Path(__file__).resolve().parent
if str(HARNESS_DIR) not in sys.path:
    sys.path.insert(0, str(HARNESS_DIR))

from store import SharedMemoryStore, slugify  # noqa: E402

CODEX_MEM_DIR = pathlib.Path.home() / ".codex" / "memories"


def _extract_section(md: str, heading: str) -> str:
    pattern = re.compile(rf"^## {re.escape(heading)}\s*$", re.M)
    m = pattern.search(md)
    if not m:
        return ""
    start = m.end()
    next_h = re.search(r"^##\s+", md[start:], re.M)
    end = start + next_h.start() if next_h else len(md)
    return md[start:end].strip()


def migrate_memory_summary(store: SharedMemoryStore, codex_dir: pathlib.Path) -> int:
    path = codex_dir / "memory_summary.md"
    if not path.is_file():
        return 0
    text = path.read_text(encoding="utf-8")
    count = 0

    profile = _extract_section(text, "User Profile")
    if profile:
        store.save(
            title="User Profile",
            content=profile,
            kind="profile",
            scope="global",
            source_agent="codex-migration",
            tags=["codex-migrated", "profile"],
            keywords=["profile", "user-profile"],
            confidence="high",
            verified_state="recorded",
            upsert_key="codex:user-profile",
            entry_id="profile-user-profile",
            rebuild_core=False,
            commit=False,
        )
        count += 1

    prefs = _extract_section(text, "User preferences")
    if prefs:
        store.save(
            title="User Preferences (Inherited from Codex)",
            content=prefs,
            kind="preference",
            scope="global",
            source_agent="codex-migration",
            tags=["codex-migrated", "preferences"],
            keywords=["preferences", "rules"],
            confidence="high",
            verified_state="recorded",
            upsert_key="codex:user-preferences",
            entry_id="preference-codex-core",
            rebuild_core=False,
            commit=False,
        )
        count += 1

    tips = _extract_section(text, "General Tips")
    if tips:
        store.save(
            title="General Tips & Verification Boundaries (Inherited from Codex)",
            content=tips,
            kind="tip",
            scope="global",
            source_agent="codex-migration",
            tags=["codex-migrated", "tips"],
            keywords=["tips", "verification", "recheck_live"],
            confidence="high",
            verified_state="recheck_live",
            upsert_key="codex:general-tips",
            entry_id="tip-codex-general",
            rebuild_core=False,
            commit=False,
        )
        count += 1

    return count


def _parse_task_groups(md: str) -> List[Tuple[str, str]]:
    matches = list(re.finditer(r"^# Task Group:\s*(.+)$", md, re.M))
    groups = []
    for idx, m in enumerate(matches):
        title = m.group(1).strip()
        start = m.end()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(md)
        body = md[start:end].strip()
        if title and body:
            groups.append((title, body))
    return groups


def _extract_scope_from_group(body: str) -> str:
    # Look for cwd=/path/... in applies_to or rollout_summary_files
    cwds = re.findall(r"cwd=([^\s;,)]+)", body)
    if cwds:
        # Preserve unique cwds
        uniq = list(dict.fromkeys(c.rstrip(".,;") for c in cwds))
        return ", ".join(uniq[:3])
    m = re.search(r"^applies_to:\s*(.+)$", body, re.M)
    if m:
        return m.group(1).strip()[:160]
    return "global"


def _extract_keywords_from_group(body: str) -> List[str]:
    kws: List[str] = []
    for m in re.finditer(r"^### keywords\s*\n+((?:- .+\n?)+)", body, re.M):
        for line in m.group(1).splitlines():
            line = line.lstrip("- ").strip()
            for part in line.split(","):
                p = part.strip()
                if p:
                    kws.append(p)
    return list(dict.fromkeys(kws))[:25]


def _extract_latest_timestamp(body: str) -> Optional[str]:
    ts_list = re.findall(r"updated_at=([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9:+-]+)", body)
    if ts_list:
        return sorted(ts_list)[-1]
    dates = re.findall(r"\b(202[0-9]-[0-9]{2}-[0-9]{2})\b", body)
    if dates:
        return f"{sorted(dates)[-1]}T00:00:00+00:00"
    return None


def migrate_memory_md(store: SharedMemoryStore, codex_dir: pathlib.Path) -> int:
    path = codex_dir / "MEMORY.md"
    if not path.is_file():
        return 0
    text = path.read_text(encoding="utf-8")
    groups = _parse_task_groups(text)
    count = 0
    for idx, (title, body) in enumerate(groups, 1):
        scope = _extract_scope_from_group(body)
        keywords = _extract_keywords_from_group(body)
        updated = _extract_latest_timestamp(body)
        slug = slugify(title, max_len=44)
        upsert_key = f"codex:task-group:{slug}"
        entry_id = f"project-codex-{idx:02d}-{slug}"
        store.save(
            title=title,
            content=body,
            kind="project",
            scope=scope,
            source_agent="codex-migration",
            tags=["codex-migrated", "task-group"],
            keywords=keywords,
            confidence="high",
            verified_state="recheck_live",
            upsert_key=upsert_key,
            entry_id=entry_id,
            updated_at=updated,
            created_at=updated,
            rebuild_core=False,
            commit=False,
        )
        count += 1
    return count


def migrate_ad_hoc_notes(store: SharedMemoryStore, codex_dir: pathlib.Path) -> int:
    notes_dir = codex_dir / "extensions" / "ad_hoc" / "notes"
    if not notes_dir.is_dir():
        return 0
    count = 0
    for md_file in sorted(notes_dir.glob("*.md")):
        raw = md_file.read_text(encoding="utf-8").strip()
        if not raw:
            continue
        first_h = re.search(r"^#\s+(.+)$", raw, re.M)
        title = first_h.group(1).strip() if first_h else md_file.stem
        # Detect path scope if present
        paths = re.findall(r"(/(?:Users|home)/[^\s`'\"]+)", raw)
        scope = paths[0].rstrip(".,;:") if paths else "global"
        date_m = re.match(r"(\d{4})-?(\d{2})-?(\d{2})", md_file.stem)
        ts = f"{date_m.group(1)}-{date_m.group(2)}-{date_m.group(3)}T00:00:00+09:00" if date_m else None
        slug = slugify(md_file.stem, max_len=44)
        store.save(
            title=f"[Ad-hoc] {title}",
            content=raw,
            kind="decision",
            scope=scope,
            source_agent="codex-migration",
            tags=["codex-migrated", "ad-hoc"],
            keywords=[md_file.stem],
            confidence="high",
            verified_state="recorded",
            upsert_key=f"codex:ad-hoc:{md_file.name}",
            entry_id=f"decision-codex-adhoc-{slug}",
            created_at=ts,
            updated_at=ts,
            rebuild_core=False,
            commit=False,
        )
        count += 1
    return count


def migrate_memory_skills(store: SharedMemoryStore, codex_dir: pathlib.Path) -> int:
    skills_dir = codex_dir / "skills"
    if not skills_dir.is_dir():
        return 0
    count = 0
    for skill_file in sorted(skills_dir.glob("*/SKILL.md")):
        raw = skill_file.read_text(encoding="utf-8").strip()
        if not raw:
            continue
        name = skill_file.parent.name
        desc_m = re.search(r"^description:\s*(.+)$", raw, re.M)
        title = name
        body_out = raw
        if raw.startswith("---\n"):
            end_fm = raw.find("\n---\n", 4)
            if end_fm != -1:
                body_out = raw[end_fm + 5 :].strip()
                if desc_m:
                    body_out = f"{desc_m.group(1).strip()}\n\n{body_out}"
        paths = re.findall(r"(/(?:Users|home)/[^\s`'\"]+)", raw)
        scope = paths[0].rstrip(".,;:") if paths else "global"
        store.save(
            title=title,
            content=body_out,
            kind="playbook",
            scope=scope,
            source_agent="codex-migration",
            tags=["codex-migrated", "playbook", name],
            keywords=[name],
            confidence="high",
            verified_state="recorded",
            upsert_key=f"codex:playbook:{name}",
            entry_id=f"playbook-{slugify(name)}",
            rebuild_core=False,
            commit=False,
        )
        count += 1
    return count


def migrate_rollout_summaries(store: SharedMemoryStore, codex_dir: pathlib.Path) -> int:
    rollouts_dir = codex_dir / "rollout_summaries"
    if not rollouts_dir.is_dir():
        return 0
    count = 0
    for md_file in sorted(rollouts_dir.glob("*.md")):
        raw = md_file.read_text(encoding="utf-8").strip()
        if not raw:
            continue
        cwd_m = re.search(r"^cwd:\s*(.+)$", raw, re.M)
        upd_m = re.search(r"^updated_at:\s*(.+)$", raw, re.M)
        title_m = re.search(r"^#\s+(.+)$", raw, re.M)
        scope = cwd_m.group(1).strip() if cwd_m else "global"
        updated = upd_m.group(1).strip() if upd_m else None
        title = title_m.group(1).strip() if title_m else md_file.stem
        slug = slugify(md_file.stem, max_len=48)
        store.save(
            title=title,
            content=raw,
            kind="rollout",
            scope=scope,
            source_agent="codex-migration",
            tags=["codex-migrated", "rollout"],
            keywords=[md_file.stem],
            confidence="medium",
            verified_state="recheck_live",
            upsert_key=f"codex:rollout:{md_file.name}",
            entry_id=f"rollout-{slug}",
            created_at=updated,
            updated_at=updated,
            rebuild_core=False,
            commit=False,
        )
        count += 1
    return count


def run_migration(codex_dir: Optional[pathlib.Path] = None, store_root: Optional[pathlib.Path] = None) -> Dict[str, int]:
    cdir = pathlib.Path(codex_dir or CODEX_MEM_DIR).expanduser()
    store = SharedMemoryStore(store_root)
    store.ensure_initialized(init_git=True)
    stats = {
        "summary_sections": migrate_memory_summary(store, cdir),
        "task_groups": migrate_memory_md(store, cdir),
        "ad_hoc_notes": migrate_ad_hoc_notes(store, cdir),
        "playbooks": migrate_memory_skills(store, cdir),
        "rollout_summaries": migrate_rollout_summaries(store, cdir),
    }
    stats["total_migrated"] = sum(stats.values())
    rebuilt = store.rebuild_index(compile_core=True)
    stats["indexed_entries"] = rebuilt["indexed_entries"]
    stats["core_bytes"] = rebuilt["core_bytes"]
    store.git_commit(f"migrate: import {stats['total_migrated']} entries from ~/.codex/memories")
    return stats


if __name__ == "__main__":
    result = run_migration()
    print(json.dumps(result, ensure_ascii=False, indent=2))
