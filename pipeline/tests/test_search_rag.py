"""Unit tests for pipeline/search_rag.py."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

import search_rag


def _client(handler: Any) -> httpx.AsyncClient:
    transport = httpx.MockTransport(handler)
    return httpx.AsyncClient(transport=transport, follow_redirects=True)


@pytest.mark.asyncio
async def test_deep_fetch_labels_searxng_fallback_as_snippet_only() -> None:
    async def _route(request: httpx.Request) -> httpx.Response:
        if "/search" in str(request.url):
            payload = {
                "results": [
                    {
                        "title": "Fallback Hit",
                        "url": "https://cache.example/page",
                        "content": "cached snippet",
                    }
                ]
            }
            return httpx.Response(
                200,
                content=json.dumps(payload).encode("utf-8"),
                headers={"content-type": "application/json"},
            )
        return httpx.Response(404, content=b"missing")

    candidate = search_rag.SearchCandidate(
        id="0",
        url="https://example.com/missing",
        title="Missing page",
        snippet="search result snippet",
        published_date="",
        engine="mock",
        query="missing page",
    )

    async with _client(_route) as client:
        fetched = await search_rag.deep_fetch(client, [candidate])

    assert len(fetched) == 1
    assert fetched[0].ok is True
    assert fetched[0].evidence_type == "snippet-only"
    assert "SearXNG fallback snippets" in fetched[0].text


@pytest.mark.asyncio
async def test_retrieve_sources_count_matches_context_when_first_fetch_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(search_rag, "SEARCH_RAG_KEEP_K", 2)
    monkeypatch.setattr(search_rag, "RERANKER_ENABLED", False)

    candidates = [
        search_rag.SearchCandidate("0", "https://bad.example", "Bad", "", "", "", "q"),
        search_rag.SearchCandidate("1", "https://ok.example/a", "A", "", "", "", "q"),
        search_rag.SearchCandidate("2", "https://ok.example/b", "B", "", "", "", "q"),
    ]
    fetched = [
        search_rag.FetchedSource(candidates[0], "", "fetch-failed", False),
        search_rag.FetchedSource(candidates[1], "body A", "fetched", True),
        search_rag.FetchedSource(candidates[2], "body B", "fetched", True),
    ]

    async def _search(client: httpx.AsyncClient, queries: list[str]):
        return candidates

    def _rank(items: list[search_rag.SearchCandidate], user_text: str):
        return items

    async def _fetch(client: httpx.AsyncClient, items: list[search_rag.SearchCandidate]):
        return fetched

    monkeypatch.setattr(search_rag, "search_searxng", _search)
    monkeypatch.setattr(search_rag, "heuristic_rank", _rank)
    monkeypatch.setattr(search_rag, "deep_fetch", _fetch)

    async with _client(lambda request: httpx.Response(500)) as client:
        bundle = await search_rag.retrieve_for_message(
            client,
            "latest package version",
            ["skeptical-research"],
            [],
        )

    assert bundle.sources_count == 2
    assert bundle.selected_urls == ["https://ok.example/a", "https://ok.example/b"]
    assert "https://bad.example" not in bundle.context_text
    assert "https://ok.example/a" in bundle.context_text
    assert "https://ok.example/b" in bundle.context_text
