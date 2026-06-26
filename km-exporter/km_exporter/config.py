from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _bool_env(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    openwebui_base_url: str
    openwebui_api_key: str
    openwebui_knowledge_id: str
    vault_path: Path
    notes_dir: str
    state_path: Path
    manifest_path: Path
    interval_seconds: int
    run_once: bool
    max_notes_per_run: int
    skill_suggest_enabled: bool
    skill_pending_dir: str
    skill_min_notes: int
    skill_min_score: int
    graph_enabled: bool
    graph_db_path: Path
    graph_json_path: Path
    max_entities_per_note: int
    note_privacy: str

    @classmethod
    def from_env(cls) -> "Settings":
        note_privacy_raw = os.getenv("KM_NOTE_PRIVACY", "public").lower()
        note_privacy = note_privacy_raw if note_privacy_raw in {"public", "private"} else "public"
        return cls(
            openwebui_base_url=os.getenv("OPENWEBUI_BASE_URL", "http://openwebui:8080").rstrip("/"),
            openwebui_api_key=os.getenv("OPENWEBUI_API_KEY", ""),
            openwebui_knowledge_id=os.getenv("OPENWEBUI_KNOWLEDGE_ID", ""),
            vault_path=Path(os.getenv("OBSIDIAN_VAULT_PATH", "/vault")),
            notes_dir=os.getenv("KM_NOTES_DIR", "AI Chat KM"),
            state_path=Path(os.getenv("KM_STATE_PATH", "/state/km-exporter-state.json")),
            manifest_path=Path(os.getenv("KM_MANIFEST_PATH", "/state/km-exporter-manifest.jsonl")),
            interval_seconds=int(os.getenv("KM_EXPORT_INTERVAL_SECONDS", "900")),
            run_once=_bool_env("KM_EXPORT_ONCE"),
            max_notes_per_run=int(os.getenv("KM_MAX_NOTES_PER_RUN", "50")),
            skill_suggest_enabled=_bool_env("KM_SKILL_SUGGEST_ENABLED", default=True),
            skill_pending_dir=os.getenv("KM_SKILL_PENDING_DIR", "skills-pending-review"),
            skill_min_notes=int(os.getenv("KM_SKILL_MIN_NOTES", "3")),
            skill_min_score=int(os.getenv("KM_SKILL_MIN_SCORE", "3")),
            graph_enabled=_bool_env("KM_GRAPH_ENABLED", default=True),
            graph_db_path=Path(os.getenv("KM_GRAPH_DB_PATH", "/state/skillforge-graph.db")),
            graph_json_path=Path(os.getenv("KM_GRAPH_JSON_PATH", "/graph-data/graph.json")),
            max_entities_per_note=int(os.getenv("KM_MAX_ENTITIES_PER_NOTE", "8")),
            note_privacy=note_privacy,
        )
