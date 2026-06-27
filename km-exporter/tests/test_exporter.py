from __future__ import annotations

import json
from pathlib import Path

from km_exporter.extractor import (
    _candidate_from_text,
    extract_candidates,
    parse_ledger,
    redact_secrets,
    strip_ledger,
)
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


_SAMPLE_LEDGER = """\
<!-- skillforge-ledger
url: https://example.com/docs
source_type: official_docs
checked_at: 2026-06-25T10:30:00Z
ttl_days: 30
-->"""

# Body has URL → triggers source-link tag; combined with ledger → note_type="source"
_TEXT_WITH_LEDGER = f"Check out https://example.com/docs for the config reference.\n{_SAMPLE_LEDGER}"
# Body has no URL, has signal words → combined with ledger → note_type="claim"
_TEXT_WITH_LEDGER_CLAIM = f"The config rule says always do this properly in production.\n{_SAMPLE_LEDGER}"


def test_parse_ledger_returns_entries() -> None:
    entries = parse_ledger(_TEXT_WITH_LEDGER)
    assert len(entries) == 1
    assert entries[0]["url"] == "https://example.com/docs"
    assert entries[0]["source_type"] == "official_docs"
    assert entries[0]["checked_at"] == "2026-06-25T10:30:00Z"
    assert entries[0]["ttl_days"] == 30


def test_parse_ledger_empty_without_ledger() -> None:
    assert parse_ledger("Just some text without a ledger block.") == []


def test_strip_ledger_removes_block() -> None:
    stripped = strip_ledger(_TEXT_WITH_LEDGER)
    assert "skillforge-ledger" not in stripped
    assert "<!-- " not in stripped


def test_candidate_note_type_source() -> None:
    candidate = _candidate_from_text(_TEXT_WITH_LEDGER, "chat-1", "Test", None)
    assert candidate is not None
    assert candidate.note_type == "source"
    assert candidate.source_type == "official_docs"
    assert candidate.ttl_days == 30


def test_candidate_note_type_claim() -> None:
    candidate = _candidate_from_text(_TEXT_WITH_LEDGER_CLAIM, "chat-2", "Test", None)
    assert candidate is not None
    assert candidate.note_type == "claim"


def test_candidate_note_type_decision() -> None:
    text = "I decided to use Redis as the cache layer for this architecture."
    candidate = _candidate_from_text(text, "chat-3", "Test", None)
    assert candidate is not None
    assert candidate.note_type == "decision"


def test_candidate_note_type_note() -> None:
    text = "The config rule says always use the production endpoint for requests."
    candidate = _candidate_from_text(text, "chat-4", "Test", None)
    assert candidate is not None
    assert candidate.note_type == "note"


def test_ledger_stripped_from_body() -> None:
    candidate = _candidate_from_text(_TEXT_WITH_LEDGER, "chat-5", "Test", None)
    assert candidate is not None
    assert "skillforge-ledger" not in candidate.body


def test_idempotent_writes(tmp_path: Path) -> None:
    manifest_path = tmp_path / "manifest.jsonl"
    state = {"processed_note_ids": []}
    candidates = extract_candidates(fixture_export(), max_notes=10)

    first = write_notes(tmp_path, "AI Chat KM", candidates, state, manifest_path)
    second = write_notes(tmp_path, "AI Chat KM", candidates, state, manifest_path)

    assert len(first) == 3
    assert second == []


def test_candidate_with_private_tag() -> None:
    text = "This is a confidential note. #private. The architecture should remain undisclosed."
    candidate = _candidate_from_text(text, "chat-6", "Test", None)
    assert candidate is not None
    assert candidate.private is True
    assert "private" in candidate.tags


def test_candidate_without_private_tag() -> None:
    text = "This is a public note about our decision to use Redis."
    candidate = _candidate_from_text(text, "chat-7", "Test", None)
    assert candidate is not None
    assert candidate.private is False
    assert "private" not in candidate.tags


def test_nolearn_chat_ids_detects_learn_off() -> None:
    from km_exporter.extractor import nolearn_chat_ids
    export = [
        {"id": "chat-keep", "chat": {"history": {"messages": {
            "m1": {"role": "user", "content": "We decided to use Redis for caching."},
        }}}},
        {"id": "chat-optout", "chat": {"history": {"messages": {
            "m1": {"role": "user", "content": "great answer"},
            "m2": {"role": "user", "content": "/learn off"},
        }}}},
    ]
    assert nolearn_chat_ids(export) == {"chat-optout"}


def test_reasoning_block_stripped_from_body_and_title() -> None:
    from km_exporter.extractor import strip_reasoning_blocks
    raw = (
        '<details type="reasoning" done="true" duration="6">\n'
        "<summary>Thought for 6s</summary>\nlots of chain of thought here\n</details>\n"
        "We decided to use LiteLLM as the model router for the stack."
    )
    assert "reasoning" not in strip_reasoning_blocks(raw)
    candidate = _candidate_from_text(raw, "chat-r", "Chat", None)
    assert candidate is not None
    assert "<details" not in candidate.body
    assert "reasoning" not in candidate.title.lower()
    assert "LiteLLM" in candidate.body


def test_candidate_carries_user_id() -> None:
    text = "We decided to use LiteLLM as the model router."
    candidate = _candidate_from_text(text, "chat-8", "Test", None, user_id="user-123")
    assert candidate is not None
    assert candidate.source_user_id == "user-123"


def test_candidate_user_id_defaults_none() -> None:
    text = "We decided to use LiteLLM as the model router."
    candidate = _candidate_from_text(text, "chat-9", "Test", None)
    assert candidate is not None
    assert candidate.source_user_id is None


def test_extract_candidates_threads_chat_user_id() -> None:
    export = [{
        "id": "chat-10",
        "user_id": "owner-42",
        "title": "Routing decision",
        "chat": {"history": {"messages": {
            "m1": {"role": "assistant",
                   "content": "We decided to use LiteLLM as the model router."},
        }}},
    }]
    candidates = extract_candidates(export, max_notes=5)
    assert candidates
    assert all(c.source_user_id == "owner-42" for c in candidates)
