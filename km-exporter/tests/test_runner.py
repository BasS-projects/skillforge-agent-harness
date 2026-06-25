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
