from __future__ import annotations

import json
from pathlib import Path

import pytest

from km_exporter.extractor import NoteCandidate
from km_exporter.suggester import (
    SkillCandidate,
    detect_skill_candidates,
    render_skill_candidate,
    write_skill_candidates,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_candidate(
    note_id: str = "aabbccddeeff",
    source_chat_id: str = "chat-abc",
    note_type: str = "note",
    source_title: str = "Test Chat",
    source_created_at: int | None = 1719000000,
    **kwargs,
) -> NoteCandidate:
    return NoteCandidate(
        note_id=note_id,
        title="Some note title",
        body="Some note body with a preference and http://example.com link.",
        tags=["ai-chat-km"],
        source_chat_id=source_chat_id,
        source_title=source_title,
        source_created_at=source_created_at,
        note_type=note_type,
        **kwargs,
    )


def _make_skill_candidate(**kwargs) -> SkillCandidate:
    defaults = dict(
        chat_id="abcdef12",
        chat_title="Test Chat",
        note_count=2,
        dominant_type="decision",
        structure_score=4,
        evidence_paths=[],
        created_at=1719000000,
    )
    defaults.update(kwargs)
    return SkillCandidate(**defaults)


# ---------------------------------------------------------------------------
# detect_skill_candidates
# ---------------------------------------------------------------------------

def test_two_decision_notes_qualify(tmp_path: Path) -> None:
    """Session with 2 decision notes (score=4, count=2) qualifies at min_notes=2, min_score=3."""
    candidates = [
        _make_candidate(note_id="aaa111aaa111", source_chat_id="chat-1", note_type="decision"),
        _make_candidate(note_id="bbb222bbb222", source_chat_id="chat-1", note_type="decision"),
    ]
    result = detect_skill_candidates(
        candidates=candidates,
        written_paths=[],
        vault_path=tmp_path,
        state={},
        min_notes=2,
        min_score=3,
    )
    assert len(result) == 1
    sc = result[0]
    assert sc.chat_id == "chat-1"
    assert sc.note_count == 2
    assert sc.structure_score == 4
    assert sc.dominant_type == "decision"


def test_opted_out_chat_is_skipped(tmp_path: Path) -> None:
    """A chat in opted_out (contained /learn off) produces no skill candidate."""
    candidates = [
        _make_candidate(note_id="aaa111aaa111", source_chat_id="chat-1", note_type="decision"),
        _make_candidate(note_id="bbb222bbb222", source_chat_id="chat-1", note_type="decision"),
    ]
    result = detect_skill_candidates(
        candidates=candidates,
        written_paths=[],
        vault_path=tmp_path,
        state={},
        min_notes=2,
        min_score=3,
        opted_out={"chat-1"},
    )
    assert result == []


def test_three_note_typed_notes_score_too_low(tmp_path: Path) -> None:
    """Session with 3 'note' typed notes (score=0) does not qualify."""
    candidates = [
        _make_candidate(note_id=f"note{i}note{i}note", source_chat_id="chat-2", note_type="note")
        for i in range(3)
    ]
    result = detect_skill_candidates(
        candidates=candidates,
        written_paths=[],
        vault_path=tmp_path,
        state={},
        min_notes=2,
        min_score=3,
    )
    assert result == []


def test_one_decision_one_source_qualifies(tmp_path: Path) -> None:
    """Session with 1 decision + 1 source (score=4, count=2) qualifies at min_notes=2, min_score=3."""
    candidates = [
        _make_candidate(note_id="dec001dec001", source_chat_id="chat-3", note_type="decision"),
        _make_candidate(note_id="src001src001", source_chat_id="chat-3", note_type="source"),
    ]
    result = detect_skill_candidates(
        candidates=candidates,
        written_paths=[],
        vault_path=tmp_path,
        state={},
        min_notes=2,
        min_score=3,
    )
    assert len(result) == 1
    assert result[0].structure_score == 4


def test_already_suggested_chat_id_is_skipped(tmp_path: Path) -> None:
    """Session whose chat_id is in state['suggested_chat_ids'] is not re-drafted."""
    candidates = [
        _make_candidate(note_id="dec111dec111", source_chat_id="chat-4", note_type="decision"),
        _make_candidate(note_id="dec222dec222", source_chat_id="chat-4", note_type="decision"),
    ]
    state = {"suggested_chat_ids": ["chat-4"]}
    result = detect_skill_candidates(
        candidates=candidates,
        written_paths=[],
        vault_path=tmp_path,
        state=state,
        min_notes=2,
        min_score=3,
    )
    assert result == []


def test_evidence_paths_cross_referenced_from_written_paths(tmp_path: Path) -> None:
    """Evidence paths are vault-relative paths of matching written notes."""
    vault = tmp_path / "vault"
    vault.mkdir()

    note_id = "abc123abc123"
    # Simulate a written note at the path write_notes would produce
    written_dir = vault / "notes" / "decisions"
    written_dir.mkdir(parents=True)
    note_file = written_dir / f"some-slug-{note_id}.md"
    note_file.write_text("# note", encoding="utf-8")

    candidates = [
        _make_candidate(note_id=note_id, source_chat_id="chat-5", note_type="decision"),
        _make_candidate(note_id="zzz999zzz999", source_chat_id="chat-5", note_type="decision"),
    ]
    result = detect_skill_candidates(
        candidates=candidates,
        written_paths=[note_file],
        vault_path=vault,
        state={},
        min_notes=2,
        min_score=3,
    )
    assert len(result) == 1
    assert len(result[0].evidence_paths) == 1
    assert result[0].evidence_paths[0] == str(note_file.relative_to(vault))


def test_no_note_count_mismatch_when_note_not_written(tmp_path: Path) -> None:
    """note_count reflects candidates; evidence_paths can be shorter if not all notes were written."""
    candidates = [
        _make_candidate(note_id="dec333dec333", source_chat_id="chat-6", note_type="decision"),
        _make_candidate(note_id="dec444dec444", source_chat_id="chat-6", note_type="decision"),
    ]
    result = detect_skill_candidates(
        candidates=candidates,
        written_paths=[],  # nothing was written
        vault_path=tmp_path,
        state={},
        min_notes=2,
        min_score=3,
    )
    assert len(result) == 1
    assert result[0].note_count == 2
    assert result[0].evidence_paths == []


def test_dominant_type_tie_break_prefers_decision(tmp_path: Path) -> None:
    """When counts are equal, decision beats source in the tie-break."""
    candidates = [
        _make_candidate(note_id="d1d1d1d1d1d1", source_chat_id="chat-7", note_type="decision"),
        _make_candidate(note_id="s1s1s1s1s1s1", source_chat_id="chat-7", note_type="source"),
    ]
    result = detect_skill_candidates(
        candidates=candidates,
        written_paths=[],
        vault_path=tmp_path,
        state={},
        min_notes=2,
        min_score=3,
    )
    assert len(result) == 1
    assert result[0].dominant_type == "decision"


# ---------------------------------------------------------------------------
# render_skill_candidate
# ---------------------------------------------------------------------------

def test_render_contains_required_markers() -> None:
    """Rendered output contains all required template markers."""
    sc = _make_skill_candidate(
        chat_id="abcdef123456",
        chat_title="My Test Chat",
        evidence_paths=["notes/decisions/my-note-abc123.md"],
    )
    rendered = render_skill_candidate(sc, "2026-06-26T00:00:00+00:00")

    assert "# <TODO name> skill pack" in rendered
    assert "Activated when:" in rendered
    assert "pending-review" in rendered
    assert sc.chat_id in rendered


def test_render_contains_em_dashes() -> None:
    """Template uses em-dash (U+2014) not hyphen in TODO placeholders."""
    sc = _make_skill_candidate()
    rendered = render_skill_candidate(sc, "2026-06-26T00:00:00+00:00")

    assert "—" in rendered  # em-dash
    assert "<TODO — derived from session:" in rendered
    assert "<TODO — distilled from this session" in rendered


def test_render_review_continuation_indented_8_spaces() -> None:
    """The 'and register in VALID_SKILLS' line is indented with 8 spaces."""
    sc = _make_skill_candidate()
    rendered = render_skill_candidate(sc, "2026-06-26T00:00:00+00:00")

    assert "        and register in VALID_SKILLS + CLASSIFIER_LABEL_RE" in rendered


def test_render_chat_id_short_prefix_in_source_line() -> None:
    """Source line uses first 8 chars of chat_id."""
    sc = _make_skill_candidate(chat_id="abcdef123456")
    rendered = render_skill_candidate(sc, "2026-06-26T00:00:00+00:00")

    assert "`abcdef12`" in rendered


def test_render_evidence_notes_as_yaml_list() -> None:
    """Evidence paths are rendered as YAML list items (2-space indent)."""
    sc = _make_skill_candidate(evidence_paths=["a/b.md", "c/d.md"])
    rendered = render_skill_candidate(sc, "2026-06-26T00:00:00+00:00")

    assert "  - a/b.md" in rendered
    assert "  - c/d.md" in rendered


# ---------------------------------------------------------------------------
# write_skill_candidates
# ---------------------------------------------------------------------------

def test_write_creates_file_in_pending_dir(tmp_path: Path) -> None:
    """write_skill_candidates creates the skill file inside pending_dir."""
    manifest = tmp_path / "manifest.jsonl"
    sc = _make_skill_candidate(chat_id="abc12345abcd", chat_title="My Chat")
    state: dict = {}

    written = write_skill_candidates(
        vault_path=tmp_path,
        pending_dir="skills-pending-review",
        skill_candidates=[sc],
        state=state,
        manifest_path=manifest,
    )

    assert len(written) == 1
    assert written[0].parent == tmp_path / "skills-pending-review"
    assert written[0].exists()


def test_write_appends_skill_suggested_manifest_event(tmp_path: Path) -> None:
    """write_skill_candidates appends a skill_suggested event to the manifest."""
    manifest = tmp_path / "manifest.jsonl"
    sc = _make_skill_candidate(chat_id="abc12345abcd")
    state: dict = {}

    write_skill_candidates(
        vault_path=tmp_path,
        pending_dir="skills-pending-review",
        skill_candidates=[sc],
        state=state,
        manifest_path=manifest,
    )

    lines = manifest.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    event = json.loads(lines[0])
    assert event["event"] == "skill_suggested"
    assert event["chat_id"] == sc.chat_id
    assert "path" in event
    assert "ts" in event
    assert isinstance(event["ts"], int)


def test_write_updates_state_suggested_chat_ids(tmp_path: Path) -> None:
    """write_skill_candidates extends state['suggested_chat_ids'] with written chat_ids."""
    manifest = tmp_path / "manifest.jsonl"
    sc1 = _make_skill_candidate(chat_id="chat0001aaaa")
    sc2 = _make_skill_candidate(chat_id="chat0002bbbb", chat_title="Second Chat")
    state: dict = {"suggested_chat_ids": ["existing-id"]}

    write_skill_candidates(
        vault_path=tmp_path,
        pending_dir="skills-pending-review",
        skill_candidates=[sc1, sc2],
        state=state,
        manifest_path=manifest,
    )

    assert "existing-id" in state["suggested_chat_ids"]
    assert sc1.chat_id in state["suggested_chat_ids"]
    assert sc2.chat_id in state["suggested_chat_ids"]


def test_write_state_key_created_when_absent(tmp_path: Path) -> None:
    """write_skill_candidates creates suggested_chat_ids key if not present in state."""
    manifest = tmp_path / "manifest.jsonl"
    sc = _make_skill_candidate(chat_id="newchat00001")
    state: dict = {}

    write_skill_candidates(
        vault_path=tmp_path,
        pending_dir="pending",
        skill_candidates=[sc],
        state=state,
        manifest_path=manifest,
    )

    assert "suggested_chat_ids" in state
    assert sc.chat_id in state["suggested_chat_ids"]


def test_write_empty_list_does_not_modify_state(tmp_path: Path) -> None:
    """write_skill_candidates with no candidates leaves state unchanged."""
    manifest = tmp_path / "manifest.jsonl"
    state: dict = {"suggested_chat_ids": ["pre-existing"]}

    written = write_skill_candidates(
        vault_path=tmp_path,
        pending_dir="pending",
        skill_candidates=[],
        state=state,
        manifest_path=manifest,
    )

    assert written == []
    assert state["suggested_chat_ids"] == ["pre-existing"]
