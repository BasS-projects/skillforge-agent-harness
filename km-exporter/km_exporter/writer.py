from __future__ import annotations

import json
import re
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from .extractor import NoteCandidate, iso_from_timestamp


def load_state(path: Path) -> dict:
    if not path.exists():
        return {"processed_note_ids": []}
    return json.loads(path.read_text(encoding="utf-8"))


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def write_notes(
    vault_path: Path,
    notes_dir: str,
    candidates: list[NoteCandidate],
    state: dict,
    manifest_path: Path,
) -> list[Path]:
    processed = set(state.get("processed_note_ids", []))
    root = vault_path / notes_dir
    root.mkdir(parents=True, exist_ok=True)
    manifest_path.parent.mkdir(parents=True, exist_ok=True)

    written: list[Path] = []
    with manifest_path.open("a", encoding="utf-8") as manifest:
        for candidate in candidates:
            if candidate.note_id in processed:
                continue
            path = root / f"{candidate.note_id}-{_slug(candidate.title)}.md"
            path.write_text(render_note(candidate), encoding="utf-8")
            written.append(path)
            processed.add(candidate.note_id)
            manifest.write(json.dumps({
                "event": "note_written",
                "path": str(path),
                "written_at": datetime.now(timezone.utc).isoformat(),
                "candidate": asdict(candidate),
            }, sort_keys=True) + "\n")

    state["processed_note_ids"] = sorted(processed)
    return written


def render_note(candidate: NoteCandidate) -> str:
    tags = ", ".join(f'"{tag}"' for tag in candidate.tags)
    created = iso_from_timestamp(candidate.source_created_at)
    frontmatter = [
        "---",
        f'id: "{candidate.note_id}"',
        f'title: "{_escape_yaml(candidate.title)}"',
        "type: ai-chat-km",
        f'source_chat_id: "{_escape_yaml(candidate.source_chat_id)}"',
        f'source_chat_title: "{_escape_yaml(candidate.source_title)}"',
        f'source_created_at: "{created}"',
        f"tags: [{tags}]",
        "---",
        "",
    ]
    body = [
        f"# {candidate.title}",
        "",
        candidate.body,
        "",
        "## Source",
        "",
        f"- OpenWebUI chat: `{candidate.source_chat_id}`",
        f"- Chat title: {candidate.source_title}",
    ]
    return "\n".join(frontmatter + body).rstrip() + "\n"


def _slug(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", value.lower()).strip("-")
    return slug[:64] or "note"


def _escape_yaml(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')
