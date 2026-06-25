"""Unit tests for pipeline/search_rag.py.

Covers:
- Existing: deep-fetch snippet fallback, sources_count/context consistency.
- Phase B: reranker disabled/valid/timeout/invalid/payload bounds/fallback.
- Phase C: search decision, SearXNG parsing/normalization, heuristic ranking.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

import search_rag


@pytest.fixture(autouse=True)
def _clear_search_cache() -> None:
    search_rag._QUERY_CACHE.clear()
    search_rag._QUERY_LOCKS.clear()


def _client(handler: Any) -> httpx.AsyncClient:
    transport = httpx.MockTransport(handler)
    return httpx.AsyncClient(transport=transport, follow_redirects=True)


def _make_candidate(
    id: str = "0",
    url: str = "https://example.com",
    title: str = "Title",
    snippet: str = "snippet",
    published_date: str = "",
    engine: str = "mock",
    query: str = "q",
) -> search_rag.SearchCandidate:
    return search_rag.SearchCandidate(id, url, title, snippet, published_date, engine, query)


def _make_fetched(
    candidate: search_rag.SearchCandidate | None = None,
    text: str = "body text",
    evidence_type: str = "fetched",
    ok: bool = True,
) -> search_rag.FetchedSource:
    if candidate is None:
        candidate = _make_candidate()
    return search_rag.FetchedSource(candidate, text, evidence_type, ok)


# --- Existing tests ---------------------------------------------------------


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


# --- Phase B: Reranker tests ------------------------------------------------


@pytest.mark.asyncio
async def test_reranker_disabled_not_called(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(search_rag, "RERANKER_ENABLED", False)
    sources = [_make_fetched(candidate=_make_candidate(id="0"))]
    async with _client(lambda r: httpx.Response(500)) as client:
        result = await search_rag.call_reranker(client, "test query", sources)
    assert result is None


@pytest.mark.asyncio
async def test_reranker_valid_response_reorders_by_score(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(search_rag, "RERANKER_ENABLED", True)
    monkeypatch.setattr(search_rag, "RERANKER_TOP_N", 2)

    c0 = _make_candidate(id="0", url="https://a.example")
    c1 = _make_candidate(id="1", url="https://b.example")
    c2 = _make_candidate(id="2", url="https://c.example")
    sources = [
        _make_fetched(candidate=c0, text="body0"),
        _make_fetched(candidate=c1, text="body1"),
        _make_fetched(candidate=c2, text="body2"),
    ]

    async def _reranker_handler(request: httpx.Request) -> httpx.Response:
        # Reverse order: c2 highest, c0 lowest
        return httpx.Response(200, json={
            "results": [
                {"id": "2", "score": 0.95},
                {"id": "1", "score": 0.50},
                {"id": "0", "score": 0.10},
            ]
        })

    async with _client(_reranker_handler) as client:
        result = await search_rag.call_reranker(client, "test", sources)

    assert result is not None
    assert len(result) == 2  # RERANKER_TOP_N=2
    assert result[0].candidate.id == "2"
    assert result[1].candidate.id == "1"


@pytest.mark.asyncio
async def test_reranker_timeout_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(search_rag, "RERANKER_ENABLED", True)

    async def _timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    sources = [_make_fetched(candidate=_make_candidate(id="0"))]
    async with _client(_timeout_handler) as client:
        result = await search_rag.call_reranker(client, "test", sources)
    assert result is None


@pytest.mark.asyncio
async def test_reranker_invalid_response_missing_results(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(search_rag, "RERANKER_ENABLED", True)

    async def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "ok"})  # no "results" key

    sources = [_make_fetched(candidate=_make_candidate(id="0"))]
    async with _client(_handler) as client:
        result = await search_rag.call_reranker(client, "test", sources)
    assert result is None


@pytest.mark.asyncio
async def test_reranker_invalid_response_non_numeric_score(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(search_rag, "RERANKER_ENABLED", True)

    async def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={
            "results": [{"id": "0", "score": "not-a-number"}]
        })

    sources = [_make_fetched(candidate=_make_candidate(id="0"))]
    async with _client(_handler) as client:
        result = await search_rag.call_reranker(client, "test", sources)
    assert result is None


@pytest.mark.asyncio
async def test_reranker_payload_text_length_bounded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(search_rag, "RERANKER_ENABLED", True)
    captured_payload: dict = {}

    async def _handler(request: httpx.Request) -> httpx.Response:
        captured_payload.update(json.loads(request.content))
        return httpx.Response(200, json={
            "results": [{"id": "0", "score": 0.9}]
        })

    long_text = "x" * 10000
    sources = [_make_fetched(candidate=_make_candidate(id="0", title="T", snippet="S"), text=long_text)]
    async with _client(_handler) as client:
        await search_rag.call_reranker(client, "test", sources)

    doc_text = captured_payload["documents"][0]["text"]
    # title + newline + snippet + newline + text[:500] ≈ bounded
    assert len(doc_text) < 600


@pytest.mark.asyncio
async def test_retrieve_for_message_reranker_fallback_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(search_rag, "RERANKER_ENABLED", True)
    monkeypatch.setattr(search_rag, "SEARCH_RAG_KEEP_K", 2)

    candidates = [
        _make_candidate(id="0", url="https://a.example"),
        _make_candidate(id="1", url="https://b.example"),
    ]
    fetched = [
        _make_fetched(candidate=candidates[0], text="body A"),
        _make_fetched(candidate=candidates[1], text="body B"),
    ]

    monkeypatch.setattr(search_rag, "search_searxng", lambda c, q: candidates)
    monkeypatch.setattr(search_rag, "heuristic_rank", lambda c, t: c)
    monkeypatch.setattr(search_rag, "deep_fetch", lambda c, items: fetched)

    async def _timeout_handler(request: httpx.Request) -> httpx.Response:
        if "reranker" in str(request.url) or "rerank" in str(request.url):
            raise httpx.ReadTimeout("timed out")
        return httpx.Response(404)

    # Need async versions for monkeypatched functions
    async def _async_search(client, queries):
        return candidates

    async def _async_fetch(client, items):
        return fetched

    monkeypatch.setattr(search_rag, "search_searxng", _async_search)
    monkeypatch.setattr(search_rag, "deep_fetch", _async_fetch)

    async with _client(_timeout_handler) as client:
        bundle = await search_rag.retrieve_for_message(
            client, "latest model version", ["skeptical-research"], [],
        )

    assert bundle.reranker_status == "fallback"
    assert bundle.search_used is True
    assert bundle.sources_count > 0


# --- Phase C: Search decision tests -----------------------------------------


class TestShouldSearch:
    def test_research_skill_triggers(self) -> None:
        assert search_rag.should_search("hello", ["skeptical-research"]) is True

    def test_deep_research_triggers(self) -> None:
        assert search_rag.should_search("hello", ["deep-research"]) is True

    def test_research_ops_triggers(self) -> None:
        assert search_rag.should_search("hello", ["research-ops"]) is True

    def test_freshness_wording_triggers(self) -> None:
        assert search_rag.should_search("what is the latest version of pytorch", ["general"]) is True

    def test_plain_chat_does_not(self) -> None:
        assert search_rag.should_search("hello how are you", ["general"]) is False

    def test_disabled_returns_false(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(search_rag, "SEARCH_RAG_ENABLED", False)
        # Even research skill + freshness wording → False when disabled
        assert search_rag.should_search("latest model version", ["skeptical-research"]) is False


# --- Phase C: SearXNG parsing tests -----------------------------------------


def _searxng_results(*items: dict) -> dict:
    return {"results": list(items)}


def _searxng_item(url: str, title: str = "T", content: str = "S", **kwargs: Any) -> dict:
    item: dict = {"url": url, "title": title, "content": content}
    item.update(kwargs)
    return item


@pytest.mark.asyncio
async def test_search_searxng_normalizes_json_results() -> None:
    payload = _searxng_results(
        _searxng_item("https://a.example/page", "Page A", "snippet A"),
        _searxng_item("https://b.example/page", "Page B", "snippet B"),
        _searxng_item("https://c.example/page", "Page C", "snippet C"),
    )

    async def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    async with _client(_handler) as client:
        candidates = await search_rag.search_searxng(client, ["test query"])

    assert len(candidates) == 3
    assert candidates[0].url == "https://a.example/page"
    assert candidates[0].title == "Page A"
    assert candidates[0].snippet == "snippet A"


@pytest.mark.asyncio
async def test_search_searxng_caches_repeated_query() -> None:
    request_count = 0
    payload = _searxng_results(
        _searxng_item("https://example.com/page", "Page", "snippet"),
    )

    async def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal request_count
        request_count += 1
        return httpx.Response(200, json=payload)

    async with _client(_handler) as client:
        first = await search_rag.search_searxng(client, ["Cache Me"])
        second = await search_rag.search_searxng(client, [" cache me "])

    assert request_count == 1
    assert [candidate.url for candidate in first] == [candidate.url for candidate in second]


@pytest.mark.asyncio
async def test_search_searxng_debounces_concurrent_query() -> None:
    request_count = 0
    payload = _searxng_results(
        _searxng_item("https://example.com/page", "Page", "snippet"),
    )

    async def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal request_count
        request_count += 1
        await asyncio.sleep(0.01)
        return httpx.Response(200, json=payload)

    async with _client(_handler) as client:
        first, second = await asyncio.gather(
            search_rag.search_searxng(client, ["same query"]),
            search_rag.search_searxng(client, ["same query"]),
        )

    assert request_count == 1
    assert first == second


@pytest.mark.asyncio
async def test_search_searxng_cache_key_includes_searxng_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request_count = 0
    payload = _searxng_results(
        _searxng_item("https://example.com/page", "Page", "snippet"),
    )

    async def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal request_count
        request_count += 1
        return httpx.Response(200, json=payload)

    monkeypatch.setattr(search_rag, "SEARXNG_BASE_URL", "http://searxng-a:8080")
    async with _client(_handler) as client:
        await search_rag.search_searxng(client, ["shared query"])

    monkeypatch.setattr(search_rag, "SEARXNG_BASE_URL", "http://searxng-b:8080")
    async with _client(_handler) as client:
        await search_rag.search_searxng(client, ["shared query"])

    assert request_count == 2


@pytest.mark.asyncio
async def test_search_searxng_prunes_expired_cache_entries(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(search_rag, "_CACHE_TTL", 0.01)
    payload = _searxng_results(
        _searxng_item("https://example.com/page", "Page", "snippet"),
    )
    request_count = 0

    async def _handler(request: httpx.Request) -> httpx.Response:
        nonlocal request_count
        request_count += 1
        return httpx.Response(200, json=payload)

    async with _client(_handler) as client:
        await search_rag.search_searxng(client, ["expire me"])
        await asyncio.sleep(0.02)
        await search_rag.search_searxng(client, ["expire me"])

    assert request_count == 2
    assert len(search_rag._QUERY_CACHE) == 1
    assert len(search_rag._QUERY_LOCKS) == 1


@pytest.mark.asyncio
async def test_search_searxng_evicts_oldest_when_over_max(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(search_rag, "_CACHE_MAX_ENTRIES", 2)
    payload = _searxng_results(
        _searxng_item("https://example.com/page", "Page", "snippet"),
    )

    async def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    async with _client(_handler) as client:
        await search_rag.search_searxng(client, ["one"])
        await search_rag.search_searxng(client, ["two"])
        await search_rag.search_searxng(client, ["three"])

    assert len(search_rag._QUERY_CACHE) == 2
    assert not any(key.endswith(":one:month") for key in search_rag._QUERY_CACHE)
    assert any(key.endswith(":two:month") for key in search_rag._QUERY_CACHE)
    assert any(key.endswith(":three:month") for key in search_rag._QUERY_CACHE)


@pytest.mark.asyncio
async def test_search_searxng_does_not_leak_locks_on_failed_requests() -> None:
    async def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"results": []})

    async with _client(_handler) as client:
        for i in range(300):
            await search_rag.search_searxng(client, [f"fail-{i}"])

    assert len(search_rag._QUERY_CACHE) == 0
    assert len(search_rag._QUERY_LOCKS) == 0


@pytest.mark.asyncio
async def test_search_searxng_handles_429() -> None:
    async def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"results": []})

    async with _client(_handler) as client:
        candidates = await search_rag.search_searxng(client, ["rate limited"])

    assert candidates == []


@pytest.mark.asyncio
async def test_search_searxng_dedupes_canonical_urls() -> None:
    payload = _searxng_results(
        _searxng_item("https://example.com/page?utm_source=twitter", "Page 1"),
        _searxng_item("https://example.com/page?utm_medium=email", "Page 2"),
    )

    async def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    async with _client(_handler) as client:
        candidates = await search_rag.search_searxng(client, ["test"])

    assert len(candidates) == 1


@pytest.mark.asyncio
async def test_search_searxng_drops_non_http_urls() -> None:
    payload = _searxng_results(
        _searxng_item("ftp://files.example/doc", "FTP doc"),
        _searxng_item("https://ok.example/page", "OK page"),
    )

    async def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    async with _client(_handler) as client:
        candidates = await search_rag.search_searxng(client, ["test"])

    assert len(candidates) == 1
    assert candidates[0].url == "https://ok.example/page"


@pytest.mark.asyncio
async def test_search_searxng_drops_binary_urls() -> None:
    payload = _searxng_results(
        _searxng_item("https://example.com/photo.jpg"),
        _searxng_item("https://example.com/archive.zip"),
        _searxng_item("https://ok.example/page", "OK"),
    )

    async def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    async with _client(_handler) as client:
        candidates = await search_rag.search_searxng(client, ["test"])

    assert len(candidates) == 1
    assert candidates[0].url == "https://ok.example/page"


@pytest.mark.asyncio
async def test_search_searxng_time_range_param_sent() -> None:
    captured_params: dict = {}

    async def _handler(request: httpx.Request) -> httpx.Response:
        captured_params.update(parse_qs(urlparse(str(request.url)).query))
        return httpx.Response(200, json={"results": []})

    async with _client(_handler) as client:
        await search_rag.search_searxng(client, ["test"])

    # Default SEARCH_RAG_TIME_RANGE="month"
    assert "time_range" in captured_params
    assert captured_params["time_range"] == ["month"]


@pytest.mark.asyncio
async def test_search_searxng_time_range_omitted_when_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(search_rag, "SEARCH_RAG_TIME_RANGE", "")
    captured_params: dict = {}

    async def _handler(request: httpx.Request) -> httpx.Response:
        captured_params.update(parse_qs(urlparse(str(request.url)).query))
        return httpx.Response(200, json={"results": []})

    async with _client(_handler) as client:
        await search_rag.search_searxng(client, ["test"])

    assert "time_range" not in captured_params


@pytest.mark.asyncio
async def test_search_searxng_malformed_entries_skipped() -> None:
    payload = {
        "results": [
            "not a dict",
            42,
            _searxng_item("https://ok.example/page", "OK", "ok snippet"),
        ]
    }

    async def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    async with _client(_handler) as client:
        candidates = await search_rag.search_searxng(client, ["test"])

    assert len(candidates) == 1
    assert candidates[0].url == "https://ok.example/page"


@pytest.mark.asyncio
async def test_search_searxng_max_results_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(search_rag, "SEARCH_RAG_MAX_RESULTS", 3)
    payload = _searxng_results(
        *[_searxng_item(f"https://example.com/{i}", f"Page {i}") for i in range(15)]
    )

    async def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=payload)

    async with _client(_handler) as client:
        candidates = await search_rag.search_searxng(client, ["test"])

    assert len(candidates) == 3


# --- Phase C: Heuristic ranking tests ---------------------------------------


def test_heuristic_rank_github_outranks_generic() -> None:
    gh = _make_candidate(id="0", url="https://github.com/org/repo", title="Repo")
    generic = _make_candidate(id="1", url="https://random-blog.com/post", title="Post")
    ranked = search_rag.heuristic_rank([generic, gh], "test query")
    assert ranked[0].url == "https://github.com/org/repo"


def test_heuristic_rank_dated_result_wins() -> None:
    dated = _make_candidate(id="0", url="https://a.example", published_date="2024-06-01")
    undated = _make_candidate(id="1", url="https://b.example", published_date="")
    ranked = search_rag.heuristic_rank([undated, dated], "test query")
    assert ranked[0].published_date == "2024-06-01"


def test_heuristic_rank_seo_aggregator_deprioritized() -> None:
    seo = _make_candidate(id="0", url="https://w3schools.com/python", title="Python Tutorial")
    normal = _make_candidate(id="1", url="https://docs.python.org/3", title="Python Docs")
    ranked = search_rag.heuristic_rank([seo, normal], "python tutorial")
    assert "docs.python.org" in ranked[0].url


def test_heuristic_rank_truncated_to_fetch_top_n(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(search_rag, "SEARCH_RAG_FETCH_TOP_N", 3)
    candidates = [_make_candidate(id=str(i), url=f"https://example.com/{i}") for i in range(12)]
    ranked = search_rag.heuristic_rank(candidates, "test query")
    assert len(ranked) == 3


# --- Source type inference tests -----------------------------------------------


class TestInferSourceType:
    def test_docs_prefix_classifier(self) -> None:
        assert search_rag.infer_source_type("https://docs.python.org/3/library/os.html") == "official_docs"

    def test_developer_prefix_classifier(self) -> None:
        assert search_rag.infer_source_type("https://developer.mozilla.org/en-US/docs/Web/API") == "official_docs"

    def test_readthedocs_suffix_classifier(self) -> None:
        assert search_rag.infer_source_type("https://requests.readthedocs.io/en/latest/") == "official_docs"

    def test_github_io_suffix_classifier(self) -> None:
        assert search_rag.infer_source_type("https://example.github.io/docs") == "official_docs"

    def test_gitlab_io_suffix_classifier(self) -> None:
        assert search_rag.infer_source_type("https://example.gitlab.io/docs") == "official_docs"

    def test_github_wiki_path_classifier(self) -> None:
        assert search_rag.infer_source_type("https://github.com/org/repo/wiki/Page") == "official_docs"

    def test_github_blob_path_classifier(self) -> None:
        assert search_rag.infer_source_type("https://github.com/org/repo/blob/main/README.md") == "official_docs"

    def test_stackoverflow_classifier(self) -> None:
        assert search_rag.infer_source_type("https://stackoverflow.com/questions/123") == "community"

    def test_reddit_classifier(self) -> None:
        assert search_rag.infer_source_type("https://reddit.com/r/python/") == "community"

    def test_devto_classifier(self) -> None:
        assert search_rag.infer_source_type("https://dev.to/user/post") == "community"

    def test_forum_classifier(self) -> None:
        assert search_rag.infer_source_type("https://forum.example.com/discussion") == "community"

    def test_discuss_classifier(self) -> None:
        assert search_rag.infer_source_type("https://discuss.example.com/topic") == "community"

    def test_community_classifier(self) -> None:
        assert search_rag.infer_source_type("https://community.example.com/post") == "community"

    def test_discourse_classifier(self) -> None:
        assert search_rag.infer_source_type("https://discourse.example.com/thread") == "community"

    def test_techcrunch_classifier(self) -> None:
        assert search_rag.infer_source_type("https://techcrunch.com/2024/01/some-article") == "news"

    def test_theverge_classifier(self) -> None:
        assert search_rag.infer_source_type("https://theverge.com/article") == "news"

    def test_arstechnica_classifier(self) -> None:
        assert search_rag.infer_source_type("https://arstechnica.com/story") == "news"

    def test_wired_classifier(self) -> None:
        assert search_rag.infer_source_type("https://wired.com/article") == "news"

    def test_zdnet_classifier(self) -> None:
        assert search_rag.infer_source_type("https://zdnet.com/article") == "news"

    def test_infoq_classifier(self) -> None:
        assert search_rag.infer_source_type("https://infoq.com/news") == "news"

    def test_theregister_classifier(self) -> None:
        assert search_rag.infer_source_type("https://theregister.com/article") == "news"

    def test_random_blog_fallback(self) -> None:
        assert search_rag.infer_source_type("https://random-blog.com/post") == "other"

    def test_source_ttl_days_constant(self) -> None:
        assert search_rag.SOURCE_TTL_DAYS["official_docs"] == 30
        assert search_rag.SOURCE_TTL_DAYS["community"] == 7
        assert search_rag.SOURCE_TTL_DAYS["news"] == 3
        assert search_rag.SOURCE_TTL_DAYS["other"] == 14

    def test_source_ttl_days_has_four_keys(self) -> None:
        assert len(search_rag.SOURCE_TTL_DAYS) == 4
        assert set(search_rag.SOURCE_TTL_DAYS.keys()) == {"official_docs", "community", "news", "other"}
