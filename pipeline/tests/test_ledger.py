"""Tests for attach_source_ledger in app.py."""

import os
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
os.environ.setdefault("PROMPTS_DIR", str(_REPO_ROOT / "prompts"))

import app


ANSWER = "This is a grounded answer."


def test_single_official_docs_url():
    result = app.attach_source_ledger(ANSWER, ["https://docs.python.org/"])
    assert "<!-- skillforge-ledger" in result
    assert "url: https://docs.python.org/" in result
    assert "source_type: official_docs" in result
    assert "ttl_days: 30" in result
    assert result.endswith("-->")


def test_ledger_appended_with_blank_line_separator():
    result = app.attach_source_ledger(ANSWER, ["https://docs.python.org/"])
    assert result.startswith(ANSWER + "\n\n<!-- skillforge-ledger")


def test_multiple_urls_separated_by_dashes():
    urls = ["https://docs.python.org/", "https://stackoverflow.com/questions/123"]
    result = app.attach_source_ledger(ANSWER, urls)
    assert "---" in result
    assert "url: https://docs.python.org/" in result
    assert "url: https://stackoverflow.com/questions/123" in result
    assert "source_type: official_docs" in result
    assert "source_type: community" in result


def test_community_url_ttl():
    result = app.attach_source_ledger(ANSWER, ["https://stackoverflow.com/questions/42"])
    assert "source_type: community" in result
    assert "ttl_days: 7" in result


def test_news_url_ttl():
    result = app.attach_source_ledger(ANSWER, ["https://techcrunch.com/article"])
    assert "source_type: news" in result
    assert "ttl_days: 3" in result


def test_checked_at_is_utc_iso8601():
    import re
    result = app.attach_source_ledger(ANSWER, ["https://docs.python.org/"])
    # Expect format: 2026-06-25T10:30:00Z
    assert re.search(r"checked_at: \d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", result)


def test_answer_unchanged_when_sources_empty():
    """Verify the guard: when sources_text is empty, answer remains unchanged (no ledger appended).

    The call-site guard in app.py is: if sources_text and answer: ... if used_urls: ...
    When sources_text is empty/falsy, attach_source_ledger is never called and the answer is unchanged.
    This test verifies that behavior by ensuring the function returns the answer unchanged
    when called with an empty URL list (the guard ensures this never happens in production).
    """
    result = app.attach_source_ledger(ANSWER, [])
    assert result == ANSWER
