"""Tests for the user-facing transparency helpers in app.py:
vault citation footer + AI-skill provenance tag (+ its per-user toggle)."""

import os
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
os.environ.setdefault("PROMPTS_DIR", str(_REPO_ROOT / "prompts"))

import app


# ---- vault citation ---------------------------------------------------------

def test_vault_titles_extracted_from_snippets():
    snippets = ["[Vault: My Note]\nbody one", "[Vault: Second]\nbody two"]
    assert app.vault_titles_from_results(snippets) == ["My Note", "Second"]


def test_vault_titles_ignores_malformed():
    assert app.vault_titles_from_results(["no prefix here", "[Vault: Ok]\nx"]) == ["Ok"]


def test_render_vault_citation_empty_when_no_titles():
    assert app.render_vault_citation([]) == ""


def test_render_vault_citation_lists_titles():
    out = app.render_vault_citation(["Alpha", "Beta"])
    assert out == "📒 vault: Alpha; Beta"


def test_render_vault_citation_truncates_long():
    out = app.render_vault_citation(["x" * 200], max_len=20)
    assert out.startswith("📒 vault: ")
    assert out.endswith("…")
    assert len(out) < 60  # bounded


# ---- AI-skill provenance ----------------------------------------------------

def test_provenance_empty_when_no_ai_skill():
    # No skill is in AI_ORIGIN_SKILLS by default.
    assert app.render_skill_provenance(["general", "architect"], enabled=True) == ""


def test_provenance_fires_for_ai_origin_skill(monkeypatch):
    monkeypatch.setattr(app, "AI_ORIGIN_SKILLS", frozenset({"some-ai-skill"}))
    assert app.render_skill_provenance(["some-ai-skill"], enabled=True) == "🤖 ai-suggested skill"


def test_provenance_suppressed_when_toggle_off(monkeypatch):
    monkeypatch.setattr(app, "AI_ORIGIN_SKILLS", frozenset({"some-ai-skill"}))
    assert app.render_skill_provenance(["some-ai-skill"], enabled=False) == ""


# ---- provenance toggle (mirrors verifier toggle) ----------------------------

def test_provenance_toggle_defaults_on():
    assert app.read_skill_provenance_toggle({}) is True


def test_provenance_toggle_reads_user_flag():
    payload = {"user": {"skill_provenance_enabled": False}}
    assert app.read_skill_provenance_toggle(payload) is False


def test_provenance_toggle_reads_metadata_flag():
    payload = {"metadata": {"skill_provenance_enabled": False}}
    assert app.read_skill_provenance_toggle(payload) is False
