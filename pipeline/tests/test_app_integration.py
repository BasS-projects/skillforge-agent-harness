"""Integration tests for pipeline/app.py: link-reader wiring + formatting.

`format_retrieved_sources` lives in app.py alongside the FastAPI app, and
app.py reads prompts from disk at import time. We point PROMPTS_DIR at the
real repo prompts before importing so the module loads.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

# Must happen before `import app` so module-level `load_prompts()` succeeds.
_REPO_ROOT = Path(__file__).resolve().parents[2]
_PROMPTS_DIR = _REPO_ROOT / "prompts"
os.environ.setdefault("PROMPTS_DIR", str(_PROMPTS_DIR))

import httpx  # noqa: E402

import app  # noqa: E402
import link_reader  # noqa: E402
import vault_rag  # noqa: E402


# --- format_retrieved_sources ----------------------------------------------

def test_format_returns_empty_for_no_results() -> None:
    assert app.format_retrieved_sources([]) == ""


def test_format_returns_empty_when_all_failed() -> None:
    results = [
        link_reader.SourceResult(
            url="https://example.com/",
            title=None,
            text="",
            content_type="text/html",
            ok=False,
            failure_reason="http 404",
            bytes_read=0,
        ),
    ]
    assert app.format_retrieved_sources(results) == ""


def test_format_returns_empty_when_ok_but_empty_text() -> None:
    # ok=True but text="" should not be injected (defensive: link_reader
    # only returns text="" alongside ok=False today, but the format helper
    # treats empty text as not worth citing).
    results = [
        link_reader.SourceResult(
            url="https://example.com/",
            title="T",
            text="",
            content_type="text/html",
            ok=True,
            failure_reason=None,
            bytes_read=0,
        ),
    ]
    assert app.format_retrieved_sources(results) == ""


def test_format_renders_two_sources_with_titles_and_urls() -> None:
    results = [
        link_reader.SourceResult(
            url="https://example.com/a",
            title="Example A",
            text="body of A",
            content_type="text/html",
            ok=True,
            failure_reason=None,
            bytes_read=10,
        ),
        link_reader.SourceResult(
            url="https://example.com/b",
            title="Example B",
            text="body of B",
            content_type="text/markdown",
            ok=True,
            failure_reason=None,
            bytes_read=10,
        ),
    ]
    out = app.format_retrieved_sources(results)
    assert "Example A" in out
    assert "https://example.com/a" in out
    assert "body of A" in out
    assert "Example B" in out
    assert "https://example.com/b" in out
    assert "body of B" in out
    # Header explains the injected material is untrusted reference text.
    assert "Reference material" in out
    assert "untrusted quoted content" in out
    assert "```text" in out
    # Failed sources must not leak in.
    assert "http 404" not in out
    assert "failure" not in out.lower()


def test_format_falls_back_to_url_when_title_missing() -> None:
    results = [
        link_reader.SourceResult(
            url="https://example.com/no-title",
            title=None,
            text="hi",
            content_type="text/html",
            ok=True,
            failure_reason=None,
            bytes_read=2,
        ),
    ]
    out = app.format_retrieved_sources(results)
    # No title -> URL is used as the heading.
    assert "### https://example.com/no-title (https://example.com/no-title)" in out


def test_format_skips_failed_sources_among_ok() -> None:
    """A mix of ok=True and ok=False should drop the failed entries."""
    results = [
        link_reader.SourceResult(
            url="https://ok.example/",
            title="OK",
            text="kept",
            content_type="text/html",
            ok=True,
            failure_reason=None,
            bytes_read=4,
        ),
        link_reader.SourceResult(
            url="https://bad.example/",
            title=None,
            text="",
            content_type="text/html",
            ok=False,
            failure_reason="http 500",
            bytes_read=0,
        ),
    ]
    out = app.format_retrieved_sources(results)
    assert "https://ok.example/" in out
    assert "kept" in out
    assert "https://bad.example/" not in out
    assert "http 500" not in out


# --- parse_skill_prefixes: classifier router must not be short-circuited -----

def test_parse_skill_prefixes_returns_empty_without_prefix() -> None:
    """No @prefix must yield [] (falsy) so run_prep falls through to the
    classifier. Regression: dedupe_skills([]) returns ['general'], which made
    the no-prefix case truthy and made classify_intent dead code."""
    skills, rest = app.parse_skill_prefixes("write a blog post about routines")
    assert skills == []
    assert rest == "write a blog post about routines"


def test_parse_skill_prefixes_dedupes_when_present() -> None:
    skills, rest = app.parse_skill_prefixes("@architect @architect design a cache")
    assert skills == ["architect"]
    assert rest == "design a cache"


def test_parse_skill_prefixes_invalid_prefix_falls_through() -> None:
    skills, rest = app.parse_skill_prefixes("@notareal thing")
    assert skills == []
    assert rest == "@notareal thing"


# --- multimodal / vision: last_user_message must not crash on image content --

def test_last_user_message_flattens_multimodal_text() -> None:
    """A multimodal user message (list content) must return its text part,
    not the raw list — otherwise parse_skill_prefixes regex crashes."""
    messages = [{
        "role": "user",
        "content": [
            {"type": "text", "text": "what is in this image?"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
        ],
    }]
    result = app.last_user_message(messages)
    assert result == "what is in this image?"
    # and the downstream regex path no longer raises
    skills, rest = app.parse_skill_prefixes(result)
    assert skills == []
    assert rest == "what is in this image?"


def test_last_user_message_image_only_yields_empty_text() -> None:
    """Image-only message has no text part -> empty string (default general, no search)."""
    messages = [{
        "role": "user",
        "content": [{"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}],
    }]
    assert app.last_user_message(messages) == ""


def test_last_user_message_plain_string_unchanged() -> None:
    messages = [{"role": "user", "content": "hello"}]
    assert app.last_user_message(messages) == "hello"


def test_latest_user_has_image_detects_image_part() -> None:
    messages = [
        {"role": "user", "content": "earlier text"},
        {"role": "assistant", "content": "ok"},
        {"role": "user", "content": [
            {"type": "text", "text": "what is this"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
        ]},
    ]
    assert app.latest_user_has_image(messages) is True


def test_latest_user_has_image_false_for_text() -> None:
    assert app.latest_user_has_image([{"role": "user", "content": "no image here"}]) is False
    assert app.latest_user_has_image([{"role": "user", "content": [{"type": "text", "text": "x"}]}]) is False


async def test_run_prep_image_turn_skips_retrieval_and_flags_vision(monkeypatch) -> None:
    """Regression: an image turn must skip vault/search/link retrieval and set
    has_image (which gates the correction pass + verifier vision-mode). Pins the
    wiring whose absence broke vision answers into 'no image provided'."""
    # Make vault appear enabled so we can prove it is NOT queried on image turns.
    monkeypatch.setattr(vault_rag, "VAULT_MULTI_USER", False)
    monkeypatch.setattr(vault_rag, "VAULT_KNOWLEDGE_ID", "kb-test")

    vault_hits: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "retrieval/query/collection" in url:
            vault_hits.append(url)
            return httpx.Response(200, json={"documents": [[]], "metadatas": [[]]})
        # classifier / any chat-completions call -> a benign label
        return httpx.Response(200, json={
            "choices": [{"index": 0, "message": {"role": "assistant", "content": "general"}, "finish_reason": "stop"}],
        })

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    messages = [{"role": "user", "content": [
        {"type": "text", "text": "what is in this image"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
    ]}]
    prep = None
    async for kind, value in app.run_prep(
        {"messages": messages}, list(messages), app.last_user_message(messages),
        True, app.ASSISTANT_MODEL, app.approx_tokens(messages), client,
    ):
        if kind == "ready":
            prep = value
    await client.aclose()

    assert prep is not None
    assert prep.has_image is True                  # drives correction-skip + vision-mode verifier
    assert prep.sources_text == ""                 # no sources injected
    assert prep.vault_titles == []                 # no vault citation
    assert vault_hits == []                         # vault was never queried
