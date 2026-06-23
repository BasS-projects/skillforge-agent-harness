"""Phase E: End-to-end integration tests for search/RAG pipeline.

Uses httpx.MockTransport to stub SearXNG, page fetches, reranker.
Tests the full retrieve_for_message path including context assembly.
"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

import link_reader
import search_rag


def _client(handler: Any) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(handler), follow_redirects=True)


def _searxng_results(*urls: str) -> dict:
    items = []
    for i, url in enumerate(urls):
        items.append({
            "title": f"Result {i}",
            "url": url,
            "content": f"Snippet for {url}",
            "publishedDate": "2024-06-01",
        })
    return {"results": items}


# --- E2E tests --------------------------------------------------------------


@pytest.mark.asyncio
async def test_e2e_search_rank_fetch_assemble(monkeypatch: pytest.MonkeyPatch) -> None:
    """Full path: SearXNG → normalize → rank → fetch → assemble."""
    monkeypatch.setattr(search_rag, "SEARCH_RAG_ENABLED", True)
    monkeypatch.setattr(search_rag, "RERANKER_ENABLED", False)
    monkeypatch.setattr(search_rag, "SEARCH_RAG_KEEP_K", 3)

    urls = [
        "https://github.com/org/repo",
        "https://docs.example.com/guide",
        "https://blog.example.com/post",
    ]

    async def _route(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/search" in url:
            return httpx.Response(200, json=_searxng_results(*urls))
        # Page fetches
        return httpx.Response(
            200,
            content=b"<html><body>Page body content for testing</body></html>",
            headers={"content-type": "text/html"},
        )

    async with _client(_route) as client:
        bundle = await search_rag.retrieve_for_message(
            client, "latest version of pytorch", ["skeptical-research"], [],
        )

    assert bundle.search_used is True
    assert bundle.sources_count > 0
    assert "Retrieved Search Evidence" in bundle.context_text
    assert bundle.reranker_status == "off"


@pytest.mark.asyncio
async def test_e2e_reranker_on_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reranker enabled and responding → reranker_status='used'."""
    monkeypatch.setattr(search_rag, "SEARCH_RAG_ENABLED", True)
    monkeypatch.setattr(search_rag, "RERANKER_ENABLED", True)
    monkeypatch.setattr(search_rag, "RERANKER_TOP_N", 3)
    monkeypatch.setattr(search_rag, "SEARCH_RAG_KEEP_K", 3)

    urls = ["https://a.example/1", "https://b.example/2", "https://c.example/3"]

    async def _route(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/search" in url:
            return httpx.Response(200, json=_searxng_results(*urls))
        if "rerank" in url:
            return httpx.Response(200, json={
                "results": [
                    {"id": "2", "score": 0.99},
                    {"id": "0", "score": 0.50},
                    {"id": "1", "score": 0.10},
                ]
            })
        # Page fetch
        return httpx.Response(
            200,
            content=b"<html><body>Fetched content</body></html>",
            headers={"content-type": "text/html"},
        )

    async with _client(_route) as client:
        bundle = await search_rag.retrieve_for_message(
            client, "latest model benchmarks", ["skeptical-research"], [],
        )

    assert bundle.reranker_status == "used"
    assert bundle.search_used is True
    assert bundle.sources_count > 0


@pytest.mark.asyncio
async def test_e2e_reranker_down_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    """Reranker enabled but 503 → fallback, chat still completes."""
    monkeypatch.setattr(search_rag, "SEARCH_RAG_ENABLED", True)
    monkeypatch.setattr(search_rag, "RERANKER_ENABLED", True)
    monkeypatch.setattr(search_rag, "SEARCH_RAG_KEEP_K", 2)

    urls = ["https://a.example/1", "https://b.example/2"]

    async def _route(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/search" in url:
            return httpx.Response(200, json=_searxng_results(*urls))
        if "rerank" in url:
            return httpx.Response(503, content=b"service unavailable")
        return httpx.Response(
            200,
            content=b"<html><body>Page body</body></html>",
            headers={"content-type": "text/html"},
        )

    async with _client(_route) as client:
        bundle = await search_rag.retrieve_for_message(
            client, "compare model sizes", ["skeptical-research"], [],
        )

    assert bundle.reranker_status == "fallback"
    assert bundle.context_text != ""
    assert bundle.search_used is True


@pytest.mark.asyncio
async def test_e2e_all_fetch_fail_snippet_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """All page fetches fail → snippet-only evidence."""
    monkeypatch.setattr(search_rag, "SEARCH_RAG_ENABLED", True)
    monkeypatch.setattr(search_rag, "RERANKER_ENABLED", False)
    monkeypatch.setattr(search_rag, "SEARCH_RAG_KEEP_K", 3)

    urls = ["https://a.example/page", "https://b.example/page"]

    async def _route(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/search" in url:
            return httpx.Response(200, json=_searxng_results(*urls))
        # All fetches fail
        return httpx.Response(500, content=b"server error")

    async with _client(_route) as client:
        bundle = await search_rag.retrieve_for_message(
            client, "latest update details", ["skeptical-research"], [],
        )

    assert bundle.search_used is True
    assert bundle.context_text != ""
    # Snippet fallback should produce some content
    assert bundle.sources_count > 0


@pytest.mark.asyncio
async def test_e2e_search_off_path(monkeypatch: pytest.MonkeyPatch) -> None:
    """SEARCH_RAG_ENABLED=False → no search, empty result."""
    monkeypatch.setattr(search_rag, "SEARCH_RAG_ENABLED", False)

    async with _client(lambda r: httpx.Response(500)) as client:
        bundle = await search_rag.retrieve_for_message(
            client, "latest model version", ["skeptical-research"], [],
        )

    assert bundle.search_used is False
    assert bundle.sources_count == 0
    assert bundle.reranker_status == "off"
    assert bundle.context_text == ""


@pytest.mark.asyncio
async def test_e2e_direct_url_plus_search_merge(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Direct URL results appear first, additive to search budget."""
    monkeypatch.setattr(search_rag, "SEARCH_RAG_ENABLED", True)
    monkeypatch.setattr(search_rag, "RERANKER_ENABLED", False)
    monkeypatch.setattr(search_rag, "SEARCH_RAG_KEEP_K", 2)

    search_urls = ["https://search-a.example", "https://search-b.example"]

    direct_url_results = [
        link_reader.SourceResult(
            url="https://direct.example/doc",
            title="Direct Doc",
            text="directly fetched content",
            content_type="text/html",
            ok=True,
            failure_reason=None,
            bytes_read=100,
        ),
    ]

    async def _route(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/search" in url:
            return httpx.Response(200, json=_searxng_results(*search_urls))
        return httpx.Response(
            200,
            content=b"<html><body>search result page</body></html>",
            headers={"content-type": "text/html"},
        )

    async with _client(_route) as client:
        bundle = await search_rag.retrieve_for_message(
            client, "latest pytorch version", ["skeptical-research"], direct_url_results,
        )

    assert bundle.search_used is True
    # Direct URL should be first in selected_urls
    assert bundle.selected_urls[0] == "https://direct.example/doc"
    # Total: 1 direct + up to 2 search = up to 3
    assert bundle.sources_count <= 3
    assert "directly fetched content" in bundle.context_text
