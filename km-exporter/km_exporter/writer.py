from __future__ import annotations

import json
import logging
import re
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING

from .entities import extract_entities
from .extractor import NoteCandidate, iso_from_timestamp

if TYPE_CHECKING:
    from .graph import GraphStore

log = logging.getLogger(__name__)


def load_state(path: Path) -> dict:
    if not path.exists():
        return {"processed_note_ids": []}
    return json.loads(path.read_text(encoding="utf-8"))


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")


_TYPE_SUBFOLDER = {
    "claim": "claims",
    "source": "sources",
    "decision": "decisions",
    "comparison": "comparisons",
    "note": "notes",
}


def write_notes(
    vault_path: Path,
    notes_dir: str,
    candidates: list[NoteCandidate],
    state: dict,
    manifest_path: Path,
    graph: GraphStore | None = None,
    max_entities: int = 8,
) -> list[Path]:
    processed = set(state.get("processed_note_ids", []))
    manifest_path.parent.mkdir(parents=True, exist_ok=True)

    written: list[Path] = []
    with manifest_path.open("a", encoding="utf-8") as manifest:
        for candidate in candidates:
            if candidate.note_id in processed:
                continue
            subfolder = _TYPE_SUBFOLDER.get(candidate.note_type, "notes")
            out_dir = vault_path / notes_dir / subfolder
            out_dir.mkdir(parents=True, exist_ok=True)
            out_path = out_dir / f"{_slug(candidate.title)}-{candidate.note_id}.md"

            entities = extract_entities(candidate.title, candidate.body, limit=max_entities)
            content = render_note(candidate, entities=entities)
            out_path.write_text(content, encoding="utf-8")
            written.append(out_path)
            processed.add(candidate.note_id)
            manifest.write(json.dumps({
                "event": "note_written",
                "path": str(out_path),
                "written_at": datetime.now(timezone.utc).isoformat(),
                "candidate": asdict(candidate),
            }, sort_keys=True) + "\n")

            # best-effort graph upsert (after successful write)
            if graph is not None:
                try:
                    freshness = compute_freshness(candidate)
                    graph.upsert_note(
                        note_id=candidate.note_id,
                        title=candidate.title,
                        note_type=candidate.note_type,
                        path=str(out_path),
                        source_chat_id=candidate.source_chat_id,
                        source_type=candidate.source_type,
                        confidence=freshness["confidence"] if freshness else None,
                        checked_at=candidate.checked_at if freshness else None,
                        expires_at=freshness["expires_at"] if freshness else None,
                        entities=entities,
                        body=candidate.body,
                    )
                except Exception as exc:
                    log.warning(
                        "graph: upsert_note failed for %s (%s); continuing",
                        candidate.note_id, exc,
                    )

    state["processed_note_ids"] = sorted(processed)
    return written


def compute_freshness(candidate: NoteCandidate) -> dict | None:
    """Return freshness metadata dict or None if checked_at is absent.

    Returns ``{"expires_at": str, "status": str, "confidence": str}`` when
    ``candidate.checked_at`` is set, otherwise ``None``.
    """
    if not candidate.checked_at:
        return None
    try:
        expires_at = _calc_expires_at(candidate.checked_at, candidate.ttl_days or 14)
    except ValueError:
        # checked_at passed the extractor's loose gate but isn't ISO-parsable.
        # Fail closed: write the note without freshness rather than crash it.
        return None
    status = _calc_status(expires_at)
    confidence = _confidence_for_source_type(candidate.source_type)
    return {"expires_at": expires_at, "status": status, "confidence": confidence}


def render_note(
    candidate: NoteCandidate,
    entities=None,
) -> str:
    tags = ", ".join(f'"{tag}"' for tag in candidate.tags)
    created = iso_from_timestamp(candidate.source_created_at)
    frontmatter = [
        "---",
        f'id: "{candidate.note_id}"',
        f'title: "{_escape_yaml(candidate.title)}"',
        f"type: {candidate.note_type}",
    ]
    if candidate.private:
        frontmatter.append("private: true")
    frontmatter += [
        f'source_chat_id: "{_escape_yaml(candidate.source_chat_id)}"',
        f'source_chat_title: "{_escape_yaml(candidate.source_title)}"',
        f'source_created_at: "{created}"',
        f"tags: [{tags}]",
    ]
    if candidate.source_user_id:
        frontmatter.append(f'source_user_id: "{_escape_yaml(candidate.source_user_id)}"')
    freshness = compute_freshness(candidate)
    if freshness:
        frontmatter += [
            f'source_type: "{_escape_yaml(candidate.source_type or "other")}"',
            f'checked_at: "{_escape_yaml(candidate.checked_at)}"',
            f'expires_at: "{freshness["expires_at"]}"',
            f'status: {freshness["status"]}',
            f'confidence: {freshness["confidence"]}',
        ]
    frontmatter += ["---", ""]

    if entities is None:
        entities = extract_entities(candidate.title, candidate.body)

    body = [
        f"# {candidate.title}",
        "",
        candidate.body,
        "",
    ]
    if entities:
        body += ["## Related", ""]
        for entity in entities:
            body.append(f"- [[{entity.name}]]")
        body.append("")
    body += [
        "## Source",
        "",
        f"- OpenWebUI chat: `{candidate.source_chat_id}`",
        f"- Chat title: {candidate.source_title}",
    ]
    return "\n".join(frontmatter + body).rstrip() + "\n"


def _calc_expires_at(checked_at: str, ttl_days: int) -> str:
    dt = datetime.fromisoformat(checked_at.replace("Z", "+00:00"))
    expires = dt + timedelta(days=ttl_days)
    return expires.strftime("%Y-%m-%dT%H:%M:%SZ")


def _calc_status(expires_at: str) -> str:
    now = datetime.now(timezone.utc)
    expires = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
    delta = expires - now
    if delta.total_seconds() > 7 * 86400:
        return "fresh"
    if delta.total_seconds() > 0:
        return "expiring"
    return "stale"


_CONFIDENCE_MAP = {
    "official_docs": "high",
    "community": "medium",
    "news": "low",
    "other": "medium",
}


def _confidence_for_source_type(source_type: str | None) -> str:
    return _CONFIDENCE_MAP.get(source_type or "", "medium")


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", value.lower()).strip("-")
    return slug[:64] or "note"


def _escape_yaml(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')
