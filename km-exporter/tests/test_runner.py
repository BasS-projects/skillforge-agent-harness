from __future__ import annotations

import time
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from km_exporter.config import Settings
from km_exporter.runner import run_once


@pytest.fixture
def mock_settings(tmp_path: Path) -> Settings:
    """Create a settings object with temporary paths."""
    return Settings(
        openwebui_base_url="http://localhost:8080",
        openwebui_api_key="test-key",
        openwebui_knowledge_id="",
        vault_path=tmp_path / "vault",
        notes_dir="notes",
        state_path=tmp_path / "state.json",
        manifest_path=tmp_path / "manifest.jsonl",
        interval_seconds=900,
        run_once=True,
        max_notes_per_run=50,
        skill_suggest_enabled=True,
        skill_pending_dir="skills-pending",
        skill_min_notes=2,
        skill_min_score=3,
        graph_enabled=True,
        graph_db_path=tmp_path / "graph.db",
        graph_json_path=tmp_path / "graph.json",
        max_entities_per_note=8,
        note_privacy="public",
    )


def test_run_once_returns_suggested_keys(mock_settings: Settings, tmp_path: Path) -> None:
    """run_once return dict contains suggested_count and suggested keys."""
    mock_settings.vault_path.mkdir(parents=True, exist_ok=True)
    (mock_settings.vault_path / mock_settings.notes_dir).mkdir(parents=True, exist_ok=True)

    with patch("km_exporter.runner.OpenWebUIClient") as mock_client_class:
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.export_chats.return_value = {"chats": []}

        result = run_once(mock_settings)

        assert "suggested_count" in result
        assert "suggested" in result
        assert result["suggested_count"] == 0
        assert result["suggested"] == []


def test_run_once_with_skill_suggest_disabled(tmp_path: Path) -> None:
    """With skill_suggest_enabled=False, suggested_count=0 and suggester is not called."""
    settings = Settings(
        openwebui_base_url="http://localhost:8080",
        openwebui_api_key="test-key",
        openwebui_knowledge_id="",
        vault_path=tmp_path / "vault",
        notes_dir="notes",
        state_path=tmp_path / "state.json",
        manifest_path=tmp_path / "manifest.jsonl",
        interval_seconds=900,
        run_once=True,
        max_notes_per_run=50,
        skill_suggest_enabled=False,
        skill_pending_dir="skills-pending",
        skill_min_notes=2,
        skill_min_score=3,
        graph_enabled=True,
        graph_db_path=tmp_path / "graph.db",
        graph_json_path=tmp_path / "graph.json",
        max_entities_per_note=8,
        note_privacy="public",
    )
    settings.vault_path.mkdir(parents=True, exist_ok=True)
    (settings.vault_path / settings.notes_dir).mkdir(parents=True, exist_ok=True)

    with patch("km_exporter.runner.OpenWebUIClient") as mock_client_class:
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.export_chats.return_value = {"chats": []}

        with patch("km_exporter.runner.detect_skill_candidates") as mock_detect:
            result = run_once(settings)

            # Suggester should not be called at all
            mock_detect.assert_not_called()
            assert result["suggested_count"] == 0
            assert result["suggested"] == []


def test_run_once_contains_all_required_keys(mock_settings: Settings) -> None:
    """run_once return dict contains all expected keys."""
    mock_settings.vault_path.mkdir(parents=True, exist_ok=True)
    (mock_settings.vault_path / mock_settings.notes_dir).mkdir(parents=True, exist_ok=True)

    with patch("km_exporter.runner.OpenWebUIClient") as mock_client_class:
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.export_chats.return_value = {"chats": []}

        result = run_once(mock_settings)

        required_keys = [
            "candidate_count",
            "written_count",
            "uploaded_count",
            "uploaded",
            "suggested_count",
            "suggested",
        ]
        for key in required_keys:
            assert key in result, f"Missing key: {key}"


def test_run_once_suggester_exception_does_not_crash(mock_settings: Settings, tmp_path: Path) -> None:
    """If suggester raises an exception, run_once continues without crashing."""
    mock_settings.vault_path.mkdir(parents=True, exist_ok=True)
    (mock_settings.vault_path / mock_settings.notes_dir).mkdir(parents=True, exist_ok=True)

    with patch("km_exporter.runner.OpenWebUIClient") as mock_client_class:
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.export_chats.return_value = {"chats": []}

        with patch("km_exporter.runner.detect_skill_candidates") as mock_detect:
            mock_detect.side_effect = RuntimeError("Suggester failed")

            # Should not raise
            result = run_once(mock_settings)

            assert result["suggested_count"] == 0
            assert result["suggested"] == []


def test_run_once_suggestion_positive_path(mock_settings: Settings) -> None:
    """When a session qualifies (decision notes above threshold), a draft file is created."""
    mock_settings.vault_path.mkdir(parents=True, exist_ok=True)
    (mock_settings.vault_path / mock_settings.notes_dir).mkdir(parents=True, exist_ok=True)

    # Create a mock export with one session having 2 decision notes
    # Each decision note scores 2 points; 2 notes = 4 points >= min_score(3)
    export_data = {
        "chats": [
            {
                "id": "test-chat-1",
                "title": "Test Decision Chat",
                "created_at": int(time.time()),
                "history": {
                    "messages": [
                        {
                            "role": "user",
                            "content": "What should we use for authentication?",
                        },
                        {
                            "role": "assistant",
                            "content": "I've decided we should use JWT tokens for stateless authentication. This provides good security and scalability.",
                        },
                        {
                            "role": "user",
                            "content": "Any other considerations?",
                        },
                        {
                            "role": "assistant",
                            "content": "Yes, I decided to add refresh token rotation for enhanced security. This pattern is industry standard.",
                        },
                    ]
                },
            }
        ]
    }

    with patch("km_exporter.runner.OpenWebUIClient") as mock_client_class:
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.export_chats.return_value = export_data

        result = run_once(mock_settings)

        # Should have extracted 2 decision candidates
        assert result["candidate_count"] == 2
        assert result["written_count"] == 2
        # Should have suggested at least 1 skill (2 decisions score 4 >= min_score 3)
        assert result["suggested_count"] > 0
        assert len(result["suggested"]) > 0

        # Verify at least one file exists in the pending dir
        pending_dir = mock_settings.vault_path / mock_settings.skill_pending_dir
        assert pending_dir.exists()
        skill_files = list(pending_dir.glob("*.md"))
        assert len(skill_files) > 0


def test_run_once_graph_disabled_not_opened(tmp_path: Path) -> None:
    """When graph_enabled=False, GraphStore is not opened."""
    settings = Settings(
        openwebui_base_url="http://localhost:8080",
        openwebui_api_key="test-key",
        openwebui_knowledge_id="",
        vault_path=tmp_path / "vault",
        notes_dir="notes",
        state_path=tmp_path / "state.json",
        manifest_path=tmp_path / "manifest.jsonl",
        interval_seconds=900,
        run_once=True,
        max_notes_per_run=50,
        skill_suggest_enabled=False,
        skill_pending_dir="skills-pending",
        skill_min_notes=2,
        skill_min_score=3,
        graph_enabled=False,
        graph_db_path=tmp_path / "graph.db",
        graph_json_path=tmp_path / "graph.json",
        max_entities_per_note=8,
        note_privacy="public",
    )
    settings.vault_path.mkdir(parents=True, exist_ok=True)
    (settings.vault_path / settings.notes_dir).mkdir(parents=True, exist_ok=True)

    with patch("km_exporter.runner.OpenWebUIClient") as mock_client_class:
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.export_chats.return_value = {"chats": []}

        with patch("km_exporter.graph.GraphStore") as mock_graph_store_class:
            result = run_once(settings)

            # GraphStore should never be instantiated
            mock_graph_store_class.assert_not_called()
            assert result["written_count"] == 0


def test_run_once_graph_enabled_passed_to_write_notes(mock_settings: Settings) -> None:
    """When graph_enabled=True, write_notes receives graph kwarg."""
    mock_settings.vault_path.mkdir(parents=True, exist_ok=True)
    (mock_settings.vault_path / mock_settings.notes_dir).mkdir(parents=True, exist_ok=True)

    with patch("km_exporter.runner.OpenWebUIClient") as mock_client_class:
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.export_chats.return_value = {"chats": []}

        with patch("km_exporter.graph.GraphStore") as mock_graph_store_class:
            mock_graph = MagicMock()
            mock_graph_store_class.return_value = mock_graph

            with patch("km_exporter.runner.write_notes") as mock_write_notes:
                mock_write_notes.return_value = []

                result = run_once(mock_settings)

                # Verify write_notes was called with graph kwarg
                mock_write_notes.assert_called_once()
                call_kwargs = mock_write_notes.call_args[1]
                assert "graph" in call_kwargs
                assert call_kwargs["graph"] is mock_graph

                # Verify graph.close() was called
                mock_graph.close.assert_called_once()


def test_run_once_graph_exception_logged_not_raised(mock_settings: Settings) -> None:
    """When GraphStore raises an exception, it is logged and run_once continues."""
    mock_settings.vault_path.mkdir(parents=True, exist_ok=True)
    (mock_settings.vault_path / mock_settings.notes_dir).mkdir(parents=True, exist_ok=True)

    with patch("km_exporter.runner.OpenWebUIClient") as mock_client_class:
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.export_chats.return_value = {"chats": []}

        with patch("km_exporter.graph.GraphStore") as mock_graph_store_class:
            mock_graph_store_class.side_effect = RuntimeError("Graph open failed")

            with patch("km_exporter.runner.write_notes") as mock_write_notes:
                mock_write_notes.return_value = []

                # Should not raise
                result = run_once(mock_settings)

                # Verify write_notes was called with graph=None
                mock_write_notes.assert_called_once()
                call_kwargs = mock_write_notes.call_args[1]
                assert "graph" in call_kwargs
                assert call_kwargs["graph"] is None


def test_run_once_privacy_mode_private_blocks_upload(tmp_path: Path) -> None:
    """With note_privacy='private', no notes are uploaded even if openwebui_knowledge_id is set."""
    settings = Settings(
        openwebui_base_url="http://localhost:8080",
        openwebui_api_key="test-key",
        openwebui_knowledge_id="knowledge-123",
        vault_path=tmp_path / "vault",
        notes_dir="notes",
        state_path=tmp_path / "state.json",
        manifest_path=tmp_path / "manifest.jsonl",
        interval_seconds=900,
        run_once=True,
        max_notes_per_run=50,
        skill_suggest_enabled=False,
        skill_pending_dir="skills-pending",
        skill_min_notes=2,
        skill_min_score=3,
        graph_enabled=False,
        graph_db_path=tmp_path / "graph.db",
        graph_json_path=tmp_path / "graph.json",
        max_entities_per_note=8,
        note_privacy="private",
    )
    settings.vault_path.mkdir(parents=True, exist_ok=True)
    (settings.vault_path / settings.notes_dir).mkdir(parents=True, exist_ok=True)

    with patch("km_exporter.runner.OpenWebUIClient") as mock_client_class:
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.export_chats.return_value = {"chats": []}

        with patch("km_exporter.runner.write_notes") as mock_write_notes:
            # Simulate writing some notes
            note_paths = [
                Path(settings.vault_path) / settings.notes_dir / "note-1.md",
                Path(settings.vault_path) / settings.notes_dir / "note-2.md",
            ]
            mock_write_notes.return_value = note_paths

            result = run_once(settings)

            # No notes should be uploaded despite openwebui_knowledge_id being set
            assert result["uploaded_count"] == 0
            assert result["uploaded"] == []
            # upload_file_to_knowledge should never be called
            mock_client.upload_file_to_knowledge.assert_not_called()


def test_run_once_privacy_mode_public_uploads_all_public_notes(tmp_path: Path) -> None:
    """With note_privacy='public', all public notes are uploaded."""
    settings = Settings(
        openwebui_base_url="http://localhost:8080",
        openwebui_api_key="test-key",
        openwebui_knowledge_id="knowledge-123",
        vault_path=tmp_path / "vault",
        notes_dir="notes",
        state_path=tmp_path / "state.json",
        manifest_path=tmp_path / "manifest.jsonl",
        interval_seconds=900,
        run_once=True,
        max_notes_per_run=50,
        skill_suggest_enabled=False,
        skill_pending_dir="skills-pending",
        skill_min_notes=2,
        skill_min_score=3,
        graph_enabled=False,
        graph_db_path=tmp_path / "graph.db",
        graph_json_path=tmp_path / "graph.json",
        max_entities_per_note=8,
        note_privacy="public",
    )
    settings.vault_path.mkdir(parents=True, exist_ok=True)
    (settings.vault_path / settings.notes_dir).mkdir(parents=True, exist_ok=True)

    from km_exporter.extractor import NoteCandidate

    # Create candidates with no private tags
    candidates = [
        NoteCandidate(
            note_id="abc123",
            title="Public Note 1",
            body="Content 1",
            tags=["ai-chat-km"],
            source_chat_id="chat-1",
            source_title="Chat 1",
            source_created_at=None,
            private=False,
        ),
        NoteCandidate(
            note_id="def456",
            title="Public Note 2",
            body="Content 2",
            tags=["ai-chat-km"],
            source_chat_id="chat-2",
            source_title="Chat 2",
            source_created_at=None,
            private=False,
        ),
    ]

    with patch("km_exporter.runner.extract_candidates") as mock_extract:
        mock_extract.return_value = candidates

        with patch("km_exporter.runner.OpenWebUIClient") as mock_client_class:
            mock_client = MagicMock()
            mock_client_class.return_value = mock_client
            mock_client.export_chats.return_value = {"chats": []}
            # Mock upload_file_to_knowledge to return a file_id
            mock_client.upload_file_to_knowledge.return_value = "file-id-123"

            with patch("km_exporter.runner.write_notes") as mock_write_notes:
                note_paths = [
                    Path(settings.vault_path) / settings.notes_dir / "public-note-1-abc123.md",
                    Path(settings.vault_path) / settings.notes_dir / "public-note-2-def456.md",
                ]
                mock_write_notes.return_value = note_paths

                result = run_once(settings)

                # Both notes should be uploaded
                assert result["uploaded_count"] == 2
                assert len(result["uploaded"]) == 2
                mock_client.upload_file_to_knowledge.assert_called()


def test_run_once_privacy_mode_public_excludes_private_notes(tmp_path: Path) -> None:
    """With note_privacy='public', notes with private=True are excluded from upload."""
    settings = Settings(
        openwebui_base_url="http://localhost:8080",
        openwebui_api_key="test-key",
        openwebui_knowledge_id="knowledge-123",
        vault_path=tmp_path / "vault",
        notes_dir="notes",
        state_path=tmp_path / "state.json",
        manifest_path=tmp_path / "manifest.jsonl",
        interval_seconds=900,
        run_once=True,
        max_notes_per_run=50,
        skill_suggest_enabled=False,
        skill_pending_dir="skills-pending",
        skill_min_notes=2,
        skill_min_score=3,
        graph_enabled=False,
        graph_db_path=tmp_path / "graph.db",
        graph_json_path=tmp_path / "graph.json",
        max_entities_per_note=8,
        note_privacy="public",
    )
    settings.vault_path.mkdir(parents=True, exist_ok=True)
    (settings.vault_path / settings.notes_dir).mkdir(parents=True, exist_ok=True)

    from km_exporter.extractor import NoteCandidate

    # Create candidates with one private note
    candidates = [
        NoteCandidate(
            note_id="abc123",
            title="Public Note",
            body="Content 1",
            tags=["ai-chat-km"],
            source_chat_id="chat-1",
            source_title="Chat 1",
            source_created_at=None,
            private=False,
        ),
        NoteCandidate(
            note_id="def456",
            title="Private Note",
            body="Sensitive content #private",
            tags=["ai-chat-km", "private"],
            source_chat_id="chat-2",
            source_title="Chat 2",
            source_created_at=None,
            private=True,
        ),
    ]

    with patch("km_exporter.runner.extract_candidates") as mock_extract:
        mock_extract.return_value = candidates

        with patch("km_exporter.runner.OpenWebUIClient") as mock_client_class:
            mock_client = MagicMock()
            mock_client_class.return_value = mock_client
            mock_client.export_chats.return_value = {"chats": []}
            mock_client.upload_file_to_knowledge.return_value = "file-id-123"

            with patch("km_exporter.runner.write_notes") as mock_write_notes:
                note_paths = [
                    Path(settings.vault_path) / settings.notes_dir / "public-note-abc123.md",
                    Path(settings.vault_path) / settings.notes_dir / "private-note-def456.md",
                ]
                mock_write_notes.return_value = note_paths

                result = run_once(settings)

                # Only the public note should be uploaded
                assert result["uploaded_count"] == 1
                assert len(result["uploaded"]) == 1
                assert "abc123" in result["uploaded"][0]["path"]
                assert "def456" not in result["uploaded"][0]["path"]


def test_run_once_no_knowledge_id_skips_upload(tmp_path: Path) -> None:
    """With no openwebui_knowledge_id, no notes are uploaded."""
    settings = Settings(
        openwebui_base_url="http://localhost:8080",
        openwebui_api_key="test-key",
        openwebui_knowledge_id="",
        vault_path=tmp_path / "vault",
        notes_dir="notes",
        state_path=tmp_path / "state.json",
        manifest_path=tmp_path / "manifest.jsonl",
        interval_seconds=900,
        run_once=True,
        max_notes_per_run=50,
        skill_suggest_enabled=False,
        skill_pending_dir="skills-pending",
        skill_min_notes=2,
        skill_min_score=3,
        graph_enabled=False,
        graph_db_path=tmp_path / "graph.db",
        graph_json_path=tmp_path / "graph.json",
        max_entities_per_note=8,
        note_privacy="public",
    )
    settings.vault_path.mkdir(parents=True, exist_ok=True)
    (settings.vault_path / settings.notes_dir).mkdir(parents=True, exist_ok=True)

    with patch("km_exporter.runner.OpenWebUIClient") as mock_client_class:
        mock_client = MagicMock()
        mock_client_class.return_value = mock_client
        mock_client.export_chats.return_value = {"chats": []}

        with patch("km_exporter.runner.write_notes") as mock_write_notes:
            note_paths = [
                Path(settings.vault_path) / settings.notes_dir / "note-1.md",
                Path(settings.vault_path) / settings.notes_dir / "note-2.md",
            ]
            mock_write_notes.return_value = note_paths

            result = run_once(settings)

            # No notes should be uploaded
            assert result["uploaded_count"] == 0
            assert result["uploaded"] == []
            mock_client.upload_file_to_knowledge.assert_not_called()
