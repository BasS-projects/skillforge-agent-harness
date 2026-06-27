from __future__ import annotations

import json
import logging
import sys
import time
from pathlib import Path

from .config import Settings
from .extractor import extract_candidates, nolearn_chat_ids
from .openwebui import OpenWebUIClient
from .suggester import detect_skill_candidates, write_skill_candidates
from .writer import load_state, save_state, write_notes

log = logging.getLogger(__name__)


def run_once(settings: Settings) -> dict:
    if not settings.openwebui_api_key:
        raise RuntimeError("OPENWEBUI_API_KEY is required for chat export")

    client = OpenWebUIClient(settings.openwebui_base_url, settings.openwebui_api_key)
    export_data = client.export_chats()
    candidates = extract_candidates(export_data, settings.max_notes_per_run)
    state = load_state(settings.state_path)

    from .graph import GraphStore
    graph: GraphStore | None = None
    if settings.graph_enabled:
        try:
            graph = GraphStore(settings.graph_db_path)
        except Exception as exc:
            log.warning("graph: failed to open (%s); skipping graph", exc)

    written = write_notes(
        settings.vault_path, settings.notes_dir, candidates, state,
        settings.manifest_path, graph=graph,
        max_entities=settings.max_entities_per_note,
    )
    if graph:
        # Export the graph as JSON for the portal viewer (best-effort) before close.
        try:
            graph.dump_json(settings.graph_json_path)
        except Exception:
            pass
        try:
            graph.close()
        except Exception:
            pass
    save_state(settings.state_path, state)

    suggested: list[dict[str, str]] = []
    if settings.skill_suggest_enabled:
        try:
            opted_out = nolearn_chat_ids(export_data)
            skill_candidates = detect_skill_candidates(
                candidates, written, settings.vault_path, state,
                settings.skill_min_notes, settings.skill_min_score,
                opted_out=opted_out,
            )
            if skill_candidates:
                suggested_paths = write_skill_candidates(
                    settings.vault_path, settings.skill_pending_dir,
                    skill_candidates, state, settings.manifest_path,
                )
                save_state(settings.state_path, state)  # persist updated suggested_chat_ids
                suggested = [{"path": str(p)} for p in suggested_paths]
        except Exception as exc:
            import logging as _log
            _log.getLogger(__name__).warning("skill_suggester: failed (%s); continuing", exc)

    # P4: respect privacy — global mode + per-note #private tag
    uploadable: list[Path]
    if settings.note_privacy == "private" or not settings.openwebui_knowledge_id:
        uploadable = []
    else:
        # Filter out individual private notes
        private_note_ids = {c.note_id for c in candidates if c.private}
        uploadable = [
            p for p in written
            if not any(nid in str(p) for nid in private_note_ids)
        ]

    uploaded: list[dict[str, str]] = []
    for path in uploadable:
        file_id = client.upload_file_to_knowledge(Path(path), settings.openwebui_knowledge_id)
        uploaded.append({"path": str(path), "file_id": file_id})

    return {
        "candidate_count": len(candidates),
        "written_count": len(written),
        "uploaded_count": len(uploaded),
        "uploaded": uploaded,
        "suggested_count": len(suggested),
        "suggested": suggested,
    }


def main() -> None:
    settings = Settings.from_env()
    while True:
        try:
            result = run_once(settings)
            print(json.dumps(result, sort_keys=True), flush=True)
        except Exception as exc:  # pragma: no cover - top-level container loop
            print(f"km-exporter error: {exc}", file=sys.stderr, flush=True)
            if settings.run_once:
                raise
        if settings.run_once:
            return
        time.sleep(settings.interval_seconds)
