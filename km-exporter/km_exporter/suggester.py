from __future__ import annotations

import json
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from .extractor import NoteCandidate
from .writer import _slug

_TYPE_SCORE: dict[str, int] = {"decision": 2, "source": 2, "claim": 2, "comparison": 1, "note": 0}

# Lower value = higher priority in tie-break
_TIE_BREAK: dict[str, int] = {"decision": 0, "source": 1, "claim": 2, "comparison": 3, "note": 4}


@dataclass(frozen=True)
class SkillCandidate:
    chat_id: str
    chat_title: str
    note_count: int
    dominant_type: str      # most frequent note_type
    structure_score: int
    evidence_paths: list[str]   # vault-relative paths of contributing notes
    created_at: int | None


def detect_skill_candidates(
    candidates: list[NoteCandidate],
    written_paths: list[Path],
    vault_path: Path,
    state: dict,
    min_notes: int,
    min_score: int,
    opted_out: set[str] = frozenset(),
) -> list[SkillCandidate]:
    """Group candidates by source_chat_id and return sessions that qualify as skill candidates.

    Chats in *opted_out* (those containing a ``/learn off`` command) are skipped.
    """
    already_suggested = set(state.get("suggested_chat_ids", [])) | set(opted_out)

    # Group candidates by chat session
    groups: dict[str, list[NoteCandidate]] = {}
    for c in candidates:
        groups.setdefault(c.source_chat_id, []).append(c)

    # Build mapping from note_id to vault-relative path using the last segment of the stem
    note_ids_in_groups = {c.note_id for c in candidates}
    note_id_to_rel_path: dict[str, str] = {}
    for wp in written_paths:
        # Filename format: {slug}-{note_id}.md  (note_id is last segment after final dash)
        last_segment = wp.stem.rsplit("-", 1)[-1]
        if last_segment in note_ids_in_groups:
            try:
                rel = str(wp.relative_to(vault_path))
            except ValueError:
                rel = str(wp)
            note_id_to_rel_path[last_segment] = rel

    result: list[SkillCandidate] = []
    for chat_id, group in groups.items():
        if chat_id in already_suggested:
            continue

        note_count = len(group)
        score = sum(_TYPE_SCORE.get(c.note_type, 0) for c in group)

        if note_count < min_notes or score < min_score:
            continue

        # Dominant type: most common; tie-break by priority order
        type_counts = Counter(c.note_type for c in group)
        dominant = max(
            type_counts.keys(),
            key=lambda t: (type_counts[t], -_TIE_BREAK.get(t, 99)),
        )

        # Evidence paths: vault-relative paths of written notes belonging to this session
        evidence: list[str] = [
            note_id_to_rel_path[c.note_id]
            for c in group
            if c.note_id in note_id_to_rel_path
        ]

        result.append(SkillCandidate(
            chat_id=chat_id,
            chat_title=group[0].source_title,
            note_count=note_count,
            dominant_type=dominant,
            structure_score=score,
            evidence_paths=evidence,
            created_at=group[0].source_created_at,
        ))

    return result


def render_skill_candidate(c: SkillCandidate, now_iso: str) -> str:
    """Return the full SKILL.md draft string for a skill candidate."""
    evidence_notes_block = "\n".join(f"  - {path}" for path in c.evidence_paths)
    return (
        f"<!-- skillforge-skill-candidate\n"
        f"status: pending-review\n"
        f"source_chat_id: {c.chat_id}\n"
        f"source_chat_title: {c.chat_title}\n"
        f"generated_at: {now_iso}\n"
        f"note_count: {c.note_count}\n"
        f"dominant_type: {c.dominant_type}\n"
        f"structure_score: {c.structure_score}\n"
        f"evidence_notes:\n"
        f"{evidence_notes_block}\n"
        f"review: edit rules below, delete this comment, then move to prompts/skills/\n"
        f"        and register in VALID_SKILLS + CLASSIFIER_LABEL_RE\n"
        f"-->\n"
        f"# <TODO name> skill pack\n"
        f"\n"
        f'Activated when: <TODO — derived from session: "{c.chat_title}">.\n'
        f"\n"
        f"Rules:\n"
        f"- <TODO — distilled from this session's recurring pattern>\n"
        f"- <TODO>\n"
        f"\n"
        f"Source: auto-suggested from OpenWebUI chat `{c.chat_id[:8]}` by km-exporter P2.\n"
    )


def write_skill_candidates(
    vault_path: Path,
    pending_dir: str,
    skill_candidates: list[SkillCandidate],
    state: dict,
    manifest_path: Path,
) -> list[Path]:
    """Write skill candidate SKILL.md files and update manifest and state."""
    out_dir = vault_path / pending_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    now_iso = _utc_iso_now()
    written: list[Path] = []

    with manifest_path.open("a", encoding="utf-8") as manifest:
        for c in skill_candidates:
            filename = f"{_slug(c.chat_title)}-{c.chat_id[:8]}.md"
            path = out_dir / filename
            path.write_text(render_skill_candidate(c, now_iso), encoding="utf-8")
            written.append(path)
            manifest.write(json.dumps({
                "event": "skill_suggested",
                "path": str(path),
                "chat_id": c.chat_id,
                "ts": int(time.time()),
            }, sort_keys=True) + "\n")

    # Extend state with all newly written chat_ids
    new_chat_ids = [c.chat_id for c in skill_candidates]
    state.setdefault("suggested_chat_ids", []).extend(new_chat_ids)

    return written


def _utc_iso_now() -> str:
    """Return current UTC time as ISO 8601 string."""
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).isoformat()
