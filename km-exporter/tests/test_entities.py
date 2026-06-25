"""Tests for km_exporter.entities — entity extraction module."""
import pytest
from km_exporter.entities import Entity, entity_slug, extract_entities


# ---------------------------------------------------------------------------
# entity_slug
# ---------------------------------------------------------------------------

def test_slug_github_copilot():
    assert entity_slug("GitHub Copilot") == "github-copilot"


def test_slug_gpt_4o_mini():
    assert entity_slug("gpt-4o-mini") == "gpt-4o-mini"


def test_slug_single_word():
    assert entity_slug("Cursor") == "cursor"


def test_slug_strips_leading_trailing():
    # Non-alnum at edges should be stripped
    assert entity_slug(" hello ") == "hello"


def test_slug_collapses_consecutive_non_alnum():
    # Multiple non-alnum chars in a row → single "-"
    assert entity_slug("foo  bar") == "foo-bar"


# ---------------------------------------------------------------------------
# extract_entities — proper nouns
# ---------------------------------------------------------------------------

def test_extract_proper_noun_multi_word():
    """Multi-word TitleCase phrase captured as proper_noun."""
    result = extract_entities("GitHub Copilot vs Cursor", "")
    by_slug = {e.slug: e for e in result}
    assert "github-copilot" in by_slug
    assert by_slug["github-copilot"].kind == "proper_noun"


def test_extract_proper_noun_single_word():
    """Single TitleCase word captured as proper_noun."""
    result = extract_entities("GitHub Copilot vs Cursor", "")
    by_slug = {e.slug: e for e in result}
    assert "cursor" in by_slug
    assert by_slug["cursor"].kind == "proper_noun"


# ---------------------------------------------------------------------------
# extract_entities — tech terms
# ---------------------------------------------------------------------------

def test_extract_rag_allcaps():
    """RAG is not in stoplist — must be captured as tech_term (ALLCAPS path)."""
    result = extract_entities("", "using gpt-4o-mini for RAG")
    by_slug = {e.slug: e for e in result}
    assert "rag" in by_slug
    assert by_slug["rag"].kind == "tech_term"


def test_extract_hyphenated_digit():
    """Hyphenated-digit token (gpt-4o-mini) captured as tech_term."""
    result = extract_entities("", "using gpt-4o-mini for RAG")
    by_slug = {e.slug: e for e in result}
    assert "gpt-4o-mini" in by_slug
    assert by_slug["gpt-4o-mini"].kind == "tech_term"


def test_extract_lexicon_ollama():
    """Lexicon hit — 'ollama' detected as tech_term."""
    result = extract_entities("", "ollama runs locally")
    by_slug = {e.slug: e for e in result}
    assert "ollama" in by_slug
    assert by_slug["ollama"].kind == "tech_term"


def test_llm_mcp_not_in_stoplist():
    """LLM and MCP are NOT in the stoplist — both must appear."""
    result = extract_entities("", "using LLM and MCP")
    by_slug = {e.slug: e for e in result}
    assert "llm" in by_slug
    assert "mcp" in by_slug


# ---------------------------------------------------------------------------
# extract_entities — stoplist
# ---------------------------------------------------------------------------

def test_stoplist_excludes_the_and_new():
    """'The' and 'New' are in the stoplist and must be absent."""
    result = extract_entities("The New Feature", "")
    slugs = [e.slug for e in result]
    assert "the" not in slugs
    assert "new" not in slugs


def test_stoplist_excludes_api_url_json():
    """API, URL, JSON, HTTP are in the stoplist (too generic)."""
    result = extract_entities("", "REST API URL JSON HTTP HTTPS")
    slugs = [e.slug for e in result]
    assert "api" not in slugs
    assert "url" not in slugs
    assert "json" not in slugs
    assert "http" not in slugs


# ---------------------------------------------------------------------------
# extract_entities — limits and dedup
# ---------------------------------------------------------------------------

def test_extract_respects_limit():
    """limit param caps the returned list length."""
    text = "GitHub Copilot Cursor RAG LLM MCP OpenAI Anthropic Google"
    result = extract_entities(text, text, limit=3)
    assert len(result) <= 3


def test_extract_default_limit_eight():
    """Default limit=8 is respected even when text has many matches."""
    text = "GitHub Copilot RAG LLM MCP OpenAI Anthropic Google Microsoft Apple Amazon"
    result = extract_entities(text, text)
    assert len(result) <= 8


def test_extract_dedup_by_slug():
    """Same entity in title and body appears only once."""
    result = extract_entities("GitHub Copilot", "GitHub Copilot is useful")
    slugs = [e.slug for e in result]
    assert slugs.count("github-copilot") == 1


def test_extract_title_before_body():
    """Title matches appear before body-only matches in the result list."""
    result = extract_entities("RAG", "LLM is great")
    slugs = [e.slug for e in result]
    # RAG is from title, LLM is from body
    assert slugs.index("rag") < slugs.index("llm")


def test_extract_body_truncated_to_500():
    """Only first 500 chars of body are scanned."""
    filler = "x" * 499  # non-matching content
    result = extract_entities("", filler + " LLM")
    slugs = [e.slug for e in result]
    # "LLM" is at position 500+ so it should NOT appear
    assert "llm" not in slugs


def test_extract_empty_inputs():
    """Empty title and body returns empty list."""
    assert extract_entities("", "") == []
