from __future__ import annotations

import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch

from km_exporter.extractor import NoteCandidate
from km_exporter.writer import (
    _calc_expires_at,
    _calc_status,
    _confidence_for_source_type,
    compute_freshness,
    render_note,
    write_notes,
)


def _make_candidate(**kwargs) -> NoteCandidate:
    defaults: dict = {
        "note_id": "test-id-1",
        "title": "Test Note",
        "body": "Some test body content.",
        "tags": ["test"],
        "source_chat_id": "chat-123",
        "source_title": "Test Chat",
        "source_created_at": 1719000000,
    }
    defaults.update(kwargs)
    return NoteCandidate(**defaults)


# --- render_note tests ---

def test_render_note_uses_note_type_in_frontmatter() -> None:
    candidate = _make_candidate(note_type="source")
    content = render_note(candidate)
    assert "type: source" in content
    assert "type: ai-chat-km" not in content


def test_render_note_with_private_true_adds_private_field() -> None:
    candidate = _make_candidate(private=True)
    content = render_note(candidate)
    assert "private: true" in content
    lines = content.split("\n")
    # Find the line with "type:" and verify "private: true" follows after it
    type_idx = next(i for i, line in enumerate(lines) if "type:" in line)
    private_idx = next(i for i, line in enumerate(lines) if "private: true" in line)
    assert private_idx > type_idx


def test_render_note_with_private_false_omits_private_field() -> None:
    candidate = _make_candidate(private=False)
    content = render_note(candidate)
    assert "private:" not in content


def test_render_note_with_checked_at_adds_freshness_block() -> None:
    candidate = _make_candidate(
        checked_at="2026-06-25T10:00:00Z",
        ttl_days=30,
        source_type="official_docs",
    )
    content = render_note(candidate)
    assert "expires_at:" in content
    assert "status: fresh" in content
    assert "confidence: high" in content


def test_render_note_no_checked_at_omits_freshness_block() -> None:
    candidate = _make_candidate()
    content = render_note(candidate)
    assert "expires_at:" not in content
    assert "source_type:" not in content
    assert "status:" not in content
    assert "confidence:" not in content


def test_compute_freshness_malformed_checked_at_returns_none() -> None:
    # Passes the extractor's loose "20…T" gate but is not ISO-parsable.
    candidate = _make_candidate(checked_at="20XT-bogus", ttl_days=14)
    assert compute_freshness(candidate) is None


def test_render_note_malformed_checked_at_does_not_crash() -> None:
    candidate = _make_candidate(checked_at="20XT-bogus", ttl_days=14)
    content = render_note(candidate)  # must not raise
    assert "expires_at:" not in content


# --- _calc_status tests ---

def test_calc_status_future_more_than_7_days_is_fresh() -> None:
    future = (
        datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=10)
    ).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert _calc_status(future) == "fresh"


def test_calc_status_within_7_days_is_expiring() -> None:
    soon = (
        datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=3)
    ).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert _calc_status(soon) == "expiring"


def test_calc_status_past_is_stale() -> None:
    past = (
        datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1)
    ).strftime("%Y-%m-%dT%H:%M:%SZ")
    assert _calc_status(past) == "stale"


# --- _confidence_for_source_type tests ---

def test_confidence_official_docs_is_high() -> None:
    assert _confidence_for_source_type("official_docs") == "high"


def test_confidence_community_is_medium() -> None:
    assert _confidence_for_source_type("community") == "medium"


def test_confidence_news_is_low() -> None:
    assert _confidence_for_source_type("news") == "low"


def test_confidence_none_defaults_to_medium() -> None:
    assert _confidence_for_source_type(None) == "medium"


# --- write_notes subfolder routing tests ---

def test_write_notes_routes_claim_to_claims_subfolder(tmp_path: Path) -> None:
    state: dict = {"processed_note_ids": []}
    manifest_path = tmp_path / "manifest.jsonl"
    candidate = _make_candidate(note_id="claim-1", note_type="claim")
    written = write_notes(tmp_path, "notes", [candidate], state, manifest_path)
    assert len(written) == 1
    assert written[0].parent.name == "claims"


def test_write_notes_routes_source_to_sources_subfolder(tmp_path: Path) -> None:
    state: dict = {"processed_note_ids": []}
    manifest_path = tmp_path / "manifest.jsonl"
    candidate = _make_candidate(note_id="src-1", note_type="source")
    written = write_notes(tmp_path, "notes", [candidate], state, manifest_path)
    assert len(written) == 1
    assert written[0].parent.name == "sources"


def test_write_notes_routes_decision_to_decisions_subfolder(tmp_path: Path) -> None:
    state: dict = {"processed_note_ids": []}
    manifest_path = tmp_path / "manifest.jsonl"
    candidate = _make_candidate(note_id="dec-1", note_type="decision")
    written = write_notes(tmp_path, "notes", [candidate], state, manifest_path)
    assert len(written) == 1
    assert written[0].parent.name == "decisions"


# --- compute_freshness tests ---

def test_compute_freshness_with_valid_checked_at() -> None:
    candidate = _make_candidate(
        checked_at="2026-06-25T10:00:00Z",
        ttl_days=30,
        source_type="official_docs",
    )
    result = compute_freshness(candidate)
    assert result is not None
    assert "expires_at" in result
    assert "status" in result
    assert "confidence" in result
    assert result["confidence"] == "high"


def test_compute_freshness_without_checked_at_returns_none() -> None:
    candidate = _make_candidate()  # checked_at=None by default
    result = compute_freshness(candidate)
    assert result is None


# --- render_note wikilink tests ---

def test_render_note_with_entities_adds_related_block() -> None:
    candidate = _make_candidate(
        title="GitHub Copilot integration",
        body="Using LiteLLM for routing",
    )
    content = render_note(candidate)
    assert "## Related" in content
    assert "- [[" in content


def test_render_note_with_no_entities_has_no_related_block() -> None:
    candidate = _make_candidate(
        title="no special tokens",
        body="plain lowercase text here",
    )
    content = render_note(candidate)
    assert "## Related" not in content


def test_render_note_graph_none_default_no_error() -> None:
    candidate = _make_candidate(
        title="GitHub Copilot integration",
        body="Using LiteLLM for routing",
    )
    content = render_note(candidate)  # default graph=None
    assert isinstance(content, str)
    assert "## Source" in content


# --- write_notes graph upsert best-effort tests ---

def test_write_notes_upsert_exception_still_writes_file(tmp_path: Path) -> None:
    """graph.upsert_note raising must not abort the write or propagate."""
    state: dict = {"processed_note_ids": []}
    manifest_path = tmp_path / "manifest.jsonl"
    candidate = _make_candidate(note_id="exc-1", title="GitHub Copilot integration", note_type="note")

    graph = MagicMock()
    graph.upsert_note.side_effect = RuntimeError("DB locked")

    written = write_notes(tmp_path, "notes", [candidate], state, manifest_path, graph=graph)

    assert len(written) == 1
    assert written[0].exists()
    assert written[0].read_text(encoding="utf-8").startswith("---")


def test_write_notes_max_entities_passed_to_extract(tmp_path: Path) -> None:
    """write_notes must forward max_entities as limit= to extract_entities."""
    state: dict = {"processed_note_ids": []}
    manifest_path = tmp_path / "manifest.jsonl"
    candidate = _make_candidate(note_id="lim-1", note_type="note")

    with patch("km_exporter.writer.extract_entities", return_value=[]) as mock_extract:
        write_notes(tmp_path, "notes", [candidate], state, manifest_path, max_entities=3)

    mock_extract.assert_called_once_with(candidate.title, candidate.body, limit=3)
