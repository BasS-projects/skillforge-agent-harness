from __future__ import annotations

import json
import sys
import time
from pathlib import Path

from .config import Settings
from .extractor import extract_candidates
from .openwebui import OpenWebUIClient
from .writer import load_state, save_state, write_notes


def run_once(settings: Settings) -> dict:
    if not settings.openwebui_api_key:
        raise RuntimeError("OPENWEBUI_API_KEY is required for chat export")

    client = OpenWebUIClient(settings.openwebui_base_url, settings.openwebui_api_key)
    export_data = client.export_chats()
    candidates = extract_candidates(export_data, settings.max_notes_per_run)
    state = load_state(settings.state_path)
    written = write_notes(settings.vault_path, settings.notes_dir, candidates, state, settings.manifest_path)
    save_state(settings.state_path, state)

    uploaded: list[dict[str, str]] = []
    if settings.openwebui_knowledge_id:
        for path in written:
            file_id = client.upload_file_to_knowledge(Path(path), settings.openwebui_knowledge_id)
            uploaded.append({"path": str(path), "file_id": file_id})

    return {
        "candidate_count": len(candidates),
        "written_count": len(written),
        "uploaded_count": len(uploaded),
        "uploaded": uploaded,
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
