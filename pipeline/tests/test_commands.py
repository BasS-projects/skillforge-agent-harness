"""Tests for slash-command dispatch and SOUL.md injection in app.py."""

import os
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
os.environ.setdefault("PROMPTS_DIR", str(_REPO_ROOT / "prompts"))

import app


# ---- slash_command_name -----------------------------------------------------

def test_slash_help_and_bare_slash():
    assert app.slash_command_name("/help") == "help"
    assert app.slash_command_name("/") == "help"
    assert app.slash_command_name("  /HELP  ") == "help"


def test_slash_graph():
    assert app.slash_command_name("/graph") == "graph"


def test_slash_learn_off_on():
    assert app.slash_command_name("/learn off") == "learn-off"
    assert app.slash_command_name("/learn   off please") == "learn-off"
    assert app.slash_command_name("/learn on") == "learn-on"


def test_non_command_returns_none():
    assert app.slash_command_name("what is /graph theory") is None
    assert app.slash_command_name("hello") is None
    assert app.slash_command_name("/compact") is None  # handled separately


# ---- SOUL injection ---------------------------------------------------------

def test_compose_system_prompt_without_soul(monkeypatch):
    monkeypatch.setattr(app, "SOUL_PROMPT", "")
    out = app.compose_system_prompt(["general"])
    assert "User Context (SOUL)" not in out


def test_compose_system_prompt_with_soul(monkeypatch):
    monkeypatch.setattr(app, "SOUL_PROMPT", "Address me as Bas.")
    out = app.compose_system_prompt(["general"])
    assert "## User Context (SOUL)" in out
    assert "Address me as Bas." in out
    # SOUL comes after the base/skill content
    assert out.index("User Context (SOUL)") > 0


def test_load_soul_treats_comment_only_as_empty(tmp_path, monkeypatch):
    f = tmp_path / "SOUL.md"
    f.write_text("<!-- just a template comment -->\n", encoding="utf-8")
    monkeypatch.setattr(app, "SOUL_PATH", f)
    assert app.load_soul() == ""


def test_load_soul_returns_real_content(tmp_path, monkeypatch):
    f = tmp_path / "SOUL.md"
    f.write_text("<!-- header -->\nPrefer concise answers.", encoding="utf-8")
    monkeypatch.setattr(app, "SOUL_PATH", f)
    assert "Prefer concise answers." in app.load_soul()
