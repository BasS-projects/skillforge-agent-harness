from __future__ import annotations

import os
from pathlib import Path

from km_exporter.config import Settings


def test_from_env_defaults_to_public_privacy(monkeypatch) -> None:
    """Settings.from_env() defaults note_privacy to 'public' when KM_NOTE_PRIVACY is not set."""
    # Clear the env var if it exists
    monkeypatch.delenv("KM_NOTE_PRIVACY", raising=False)
    settings = Settings.from_env()
    assert settings.note_privacy == "public"


def test_from_env_reads_private_privacy(monkeypatch) -> None:
    """Settings.from_env() reads KM_NOTE_PRIVACY=private and sets note_privacy='private'."""
    monkeypatch.setenv("KM_NOTE_PRIVACY", "private")
    settings = Settings.from_env()
    assert settings.note_privacy == "private"


def test_from_env_invalid_privacy_defaults_to_public(monkeypatch) -> None:
    """Settings.from_env() defaults to 'public' when KM_NOTE_PRIVACY is invalid."""
    monkeypatch.setenv("KM_NOTE_PRIVACY", "team")
    settings = Settings.from_env()
    assert settings.note_privacy == "public"


def test_from_env_privacy_case_insensitive(monkeypatch) -> None:
    """Settings.from_env() handles uppercase privacy values."""
    monkeypatch.setenv("KM_NOTE_PRIVACY", "PRIVATE")
    settings = Settings.from_env()
    assert settings.note_privacy == "private"
