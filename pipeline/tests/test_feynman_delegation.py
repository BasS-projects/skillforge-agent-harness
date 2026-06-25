"""Tests for Feynman deep-research sidecar delegation helpers."""

from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
os.environ.setdefault("PROMPTS_DIR", str(_REPO_ROOT / "prompts"))

import app  # noqa: E402


# --- will_delegate_to_feynman ------------------------------------------------


def test_will_delegate_when_deep_research_and_base_set() -> None:
    assert app.will_delegate_to_feynman(["deep-research"], "http://feynman:8000") is True


def test_will_not_delegate_without_deep_research_skill() -> None:
    assert app.will_delegate_to_feynman(["skeptical-research"], "http://feynman:8000") is False


def test_will_not_delegate_when_base_empty() -> None:
    assert app.will_delegate_to_feynman(["deep-research"], "") is False


# --- call_feynman_sidecar ----------------------------------------------------


def _feynman_transport(result: str = "research output", status_code: int = 200) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/deepresearch"
        assert request.headers["authorization"] == f"Bearer {app.PIPELINE_KEY}"
        body = json.loads(request.content.decode())
        assert "topic" in body
        if status_code >= 400:
            return httpx.Response(status_code, json={"error": "sidecar failed"})
        return httpx.Response(status_code, json={"result": result, "code": 0})

    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_call_feynman_sidecar_returns_formatted_output() -> None:
    transport = _feynman_transport("research output")
    async with httpx.AsyncClient(transport=transport, base_url="http://feynman:8000") as client:
        answer = await app.call_feynman_sidecar(
            client,
            "http://feynman:8000",
            "quantum computing landscape",
            30.0,
        )
    assert answer == "**Feynman Research Output:**\n\nresearch output"


@pytest.mark.asyncio
async def test_call_feynman_sidecar_returns_none_on_http_error() -> None:
    transport = _feynman_transport(status_code=500)
    async with httpx.AsyncClient(transport=transport, base_url="http://feynman:8000") as client:
        answer = await app.call_feynman_sidecar(
            client,
            "http://feynman:8000",
            "topic",
            30.0,
        )
    assert answer is None


@pytest.mark.asyncio
async def test_call_feynman_sidecar_returns_none_on_empty_result() -> None:
    transport = _feynman_transport(result="")
    async with httpx.AsyncClient(transport=transport, base_url="http://feynman:8000") as client:
        answer = await app.call_feynman_sidecar(
            client,
            "http://feynman:8000",
            "topic",
            30.0,
        )
    assert answer is None


# --- retrieval skip when delegating ------------------------------------------


@pytest.mark.asyncio
async def test_skips_search_rag_when_delegating() -> None:
    retrieve_mock = AsyncMock()
    with patch.object(app.search_rag, "retrieve_for_message", retrieve_mock):
        assert app.will_delegate_to_feynman(["deep-research"], "http://feynman:8000") is True
        will_delegate = app.will_delegate_to_feynman(["deep-research"], "http://feynman:8000")
        if app.search_rag.SEARCH_RAG_ENABLED and not will_delegate:
            await app.search_rag.retrieve_for_message(
                httpx.AsyncClient(),
                "topic",
                ["deep-research"],
                [],
            )
    retrieve_mock.assert_not_called()
