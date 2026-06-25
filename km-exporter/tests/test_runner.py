from __future__ import annotations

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
