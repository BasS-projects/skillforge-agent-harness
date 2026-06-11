from __future__ import annotations

import json
from pathlib import Path

from km_exporter.extractor import extract_candidates, redact_secrets
from km_exporter.writer import load_state, save_state, write_notes


def fixture_export() -> list[dict]:
    path = Path(__file__).parent / "fixtures" / "openwebui-export.json"
    return json.loads(path.read_text(encoding="utf-8"))


def test_extracts_curated_candidates_only() -> None:
    candidates = extract_candidates(fixture_export(), max_notes=10)

    assert len(candidates) == 3
    assert any("LiteLLM aliases" in candidate.body for candidate in candidates)
    assert all("PRIVATE KEY" not in candidate.body for candidate in candidates)


def test_redacts_secret_like_values() -> None:
    redacted, count, too_sensitive = redact_secrets("token=sk-testsecret1234567890")

    assert redacted == "[REDACTED_SECRET]"
    assert count == 1
    assert too_sensitive is False


def test_writes_markdown_state_and_manifest(tmp_path: Path) -> None:
    state_path = tmp_path / "state.json"
    manifest_path = tmp_path / "manifest.jsonl"
    state = load_state(state_path)
    candidates = extract_candidates(fixture_export(), max_notes=10)

    written = write_notes(tmp_path, "AI Chat KM", candidates, state, manifest_path)
    save_state(state_path, state)

    assert len(written) == 3
    assert state_path.exists()
    assert manifest_path.exists()
    assert len(json.loads(state_path.read_text(encoding="utf-8"))["processed_note_ids"]) == 3

    content = written[-1].read_text(encoding="utf-8")
    assert content.startswith("---\n")
    assert "[REDACTED_SECRET]" in content
    assert "sk-testsecret" not in content


def test_idempotent_writes(tmp_path: Path) -> None:
    manifest_path = tmp_path / "manifest.jsonl"
    state = {"processed_note_ids": []}
    candidates = extract_candidates(fixture_export(), max_notes=10)

    first = write_notes(tmp_path, "AI Chat KM", candidates, state, manifest_path)
    second = write_notes(tmp_path, "AI Chat KM", candidates, state, manifest_path)

    assert len(first) == 3
    assert second == []
