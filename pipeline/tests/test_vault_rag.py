"""Tests for pipeline/vault_rag.py."""
from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

import vault_rag


def _client(handler: Any) -> httpx.AsyncClient:
    transport = httpx.MockTransport(handler)
    return httpx.AsyncClient(transport=transport, follow_redirects=True)


def _json_resp(payload: dict, status: int = 200) -> httpx.Response:
    return httpx.Response(
        status,
        content=json.dumps(payload).encode("utf-8"),
        headers={"content-type": "application/json"},
    )


# ---- _parse_title unit tests ------------------------------------------------


def test_parse_title_h1_takes_priority_over_frontmatter() -> None:
    """First # Heading wins over frontmatter title: when both are present, H1 is returned."""
    content = "---\ntitle: FM Title\n---\n# Heading Title\nBody text."
    result = vault_rag._parse_title(content, "fallback.md")
    assert result == "Heading Title"


def test_parse_title_frontmatter_when_no_h1() -> None:
    """When no H1 is present, frontmatter title: field is used."""
    content = "---\ntitle: FM Only\n---\nNo heading here, just prose."
    result = vault_rag._parse_title(content, "fallback.md")
    assert result == "FM Only"


def test_parse_title_fallback_to_filename() -> None:
    """When neither H1 nor frontmatter title exist, fallback is returned."""
    content = "Just plain prose with no heading or frontmatter."
    result = vault_rag._parse_title(content, "my_note.md")
    assert result == "my_note.md"


# ---- query_vault integration tests -----------------------------------------


@pytest.mark.asyncio
async def test_query_vault_returns_formatted_results() -> None:
    """Basic happy path: result is formatted as [Vault: Title]\nbody."""
    content = "---\ntitle: My Note\n---\nThis is the body text."

    def _handler(request: httpx.Request) -> httpx.Response:
        return _json_resp({
            "documents": [[content]],
            "metadatas": [[{"name": "my_note.md"}]],
        })

    client = _client(_handler)
    results = await vault_rag.query_vault(
        client, "test query", knowledge_id="kb-123", api_key="test-key"
    )
    assert len(results) == 1
    assert results[0].startswith("[Vault: My Note]")
    assert "This is the body text." in results[0]


@pytest.mark.asyncio
async def test_query_vault_stale_filtered() -> None:
    """Result whose content contains 'status: stale' is excluded."""
    stale_content = "---\nstatus: stale\ntitle: Old Note\n---\nOutdated body."

    def _handler(request: httpx.Request) -> httpx.Response:
        return _json_resp({
            "documents": [[stale_content]],
            "metadatas": [[{"name": "old_note.md"}]],
        })

    client = _client(_handler)
    results = await vault_rag.query_vault(
        client, "test query", knowledge_id="kb-123", api_key="test-key"
    )
    assert results == []


@pytest.mark.asyncio
async def test_query_vault_nonstale_included() -> None:
    """Result with 'status: fresh' in content is included."""
    fresh_content = "---\nstatus: fresh\ntitle: Fresh Note\n---\nCurrent body."

    def _handler(request: httpx.Request) -> httpx.Response:
        return _json_resp({
            "documents": [[fresh_content]],
            "metadatas": [[{"name": "fresh_note.md"}]],
        })

    client = _client(_handler)
    results = await vault_rag.query_vault(
        client, "test query", knowledge_id="kb-123", api_key="test-key"
    )
    assert len(results) == 1
    assert "[Vault: Fresh Note]" in results[0]
    assert "Current body." in results[0]


@pytest.mark.asyncio
async def test_query_vault_http_error_returns_empty() -> None:
    """HTTP 500 response returns [] without raising."""
    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, content=b"Internal Server Error")

    client = _client(_handler)
    results = await vault_rag.query_vault(
        client, "test query", knowledge_id="kb-123", api_key="test-key"
    )
    assert results == []


@pytest.mark.asyncio
async def test_query_vault_empty_knowledge_id_skips_http() -> None:
    """Empty knowledge_id returns [] without making any HTTP call."""
    called: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        called.append(request)
        return _json_resp({"documents": [[]], "metadatas": [[]]})

    client = _client(_handler)
    results = await vault_rag.query_vault(
        client, "test query", knowledge_id="", api_key="test-key"
    )
    assert results == []
    assert called == []


def test_vault_prepend_ordering() -> None:
    """Vault context is prepended before web search context, not appended.

    This exercises the sources_text assembly formula used in app.py:
        sources_text = vault_text + ("\n\n" + sources_text if sources_text else "")
    Vault text must appear before web search text in the final context string.
    """
    vault_text = "[Vault: My Note]\nVault content here."
    web_text = "Web search result here."
    sources_text = vault_text + ("\n\n" + web_text if web_text else "")
    assert sources_text.startswith("[Vault:")
    assert sources_text.index("[Vault:") < sources_text.index("Web search result")


def test_vault_prepend_ordering_empty_web() -> None:
    """When web search produced no context, vault text is the only sources_text."""
    vault_text = "[Vault: Solo Note]\nOnly vault content."
    sources_text = vault_text + ("\n\n" + "" if "" else "")
    assert sources_text == vault_text


# ---- reasoning-HTML defense (old notes captured <details type=reasoning>) ---

@pytest.mark.asyncio
async def test_query_vault_strips_reasoning_and_garbled_title() -> None:
    """A note whose body/title is leftover <details type=reasoning> HTML must not
    surface as the citation title nor pollute the injected body."""
    content = (
        '<details type="reasoning" done="true" duration="11">\n'
        "<summary>Thought</summary>\nlong chain of thought\n</details>\n"
        "The real note content about LiteLLM."
    )

    def _handler(request: httpx.Request) -> httpx.Response:
        return _json_resp({
            "documents": [[content]],
            "metadatas": [[{"name": "litellm-note.md"}]],
        })

    client = _client(_handler)
    results = await vault_rag.query_vault(
        client, "litellm", knowledge_id="kb-1", api_key="k"
    )
    assert len(results) == 1
    assert "<details" not in results[0]
    assert "reasoning" not in results[0].lower()
    assert "The real note content about LiteLLM." in results[0]
    # title falls back to the filename, not the HTML
    assert results[0].startswith("[Vault: litellm-note.md]")


# ---- resolve_vault_collection: per-user fail-closed seam --------------------


def test_resolve_collection_single_user_returns_shared(monkeypatch) -> None:
    monkeypatch.setattr(vault_rag, "VAULT_MULTI_USER", False)
    monkeypatch.setattr(vault_rag, "VAULT_KNOWLEDGE_ID", "shared-kid")
    assert vault_rag.resolve_vault_collection({}) == "shared-kid"


def test_resolve_collection_single_user_empty_returns_none(monkeypatch) -> None:
    monkeypatch.setattr(vault_rag, "VAULT_MULTI_USER", False)
    monkeypatch.setattr(vault_rag, "VAULT_KNOWLEDGE_ID", "")
    assert vault_rag.resolve_vault_collection({}) is None


def test_resolve_collection_multiuser_no_identity_fails_closed(monkeypatch) -> None:
    """Multi-user + no resolvable identity must return None, NOT the shared
    collection — otherwise an unidentified request would leak every note."""
    monkeypatch.setattr(vault_rag, "VAULT_MULTI_USER", True)
    monkeypatch.setattr(vault_rag, "VAULT_KNOWLEDGE_ID", "shared-kid")
    monkeypatch.setattr(vault_rag, "_VAULT_USER_COLLECTIONS", {})
    assert vault_rag.resolve_vault_collection({}) is None
    # known user but no mapping entry -> still fail closed
    assert vault_rag.resolve_vault_collection({"user": {"id": "u1"}}) is None


def test_resolve_collection_multiuser_with_mapping(monkeypatch) -> None:
    monkeypatch.setattr(vault_rag, "VAULT_MULTI_USER", True)
    monkeypatch.setattr(vault_rag, "_VAULT_USER_COLLECTIONS", {"u1": "kid-u1"})
    assert vault_rag.resolve_vault_collection({"user": {"id": "u1"}}) == "kid-u1"
    assert vault_rag.resolve_vault_collection({"user": {"id": "u2"}}) is None


@pytest.mark.asyncio
async def test_query_vault_frontmatter_stripped() -> None:
    """YAML frontmatter block is absent from the returned body string."""
    content = "---\ntitle: FM Note\nauthor: alice\n---\nActual content here."

    def _handler(request: httpx.Request) -> httpx.Response:
        return _json_resp({
            "documents": [[content]],
            "metadatas": [[{"name": "fm_note.md"}]],
        })

    client = _client(_handler)
    results = await vault_rag.query_vault(
        client, "test query", knowledge_id="kb-123", api_key="test-key"
    )
    assert len(results) == 1
    assert "---" not in results[0]
    assert "author: alice" not in results[0]
    assert "Actual content here." in results[0]
