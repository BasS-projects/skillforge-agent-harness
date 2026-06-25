"""Security boundary tests for the pipeline HTTP API."""

from __future__ import annotations

import json
import os
from pathlib import Path

import httpx
import pytest

_REPO_ROOT = Path(__file__).resolve().parents[2]
os.environ.setdefault("PROMPTS_DIR", str(_REPO_ROOT / "prompts"))

import app  # noqa: E402


@pytest.mark.asyncio
async def test_chat_requires_configured_bearer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app, "PIPELINE_KEY", "test-secret")
    transport = httpx.ASGITransport(app=app.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://pipeline") as client:
        missing = await client.post("/v1/chat/completions", json={"messages": [{"role": "user", "content": "hi"}]})
        wrong = await client.post(
            "/v1/chat/completions",
            headers={"Authorization": "Bearer wrong"},
            json={"messages": [{"role": "user", "content": "hi"}]},
        )
    assert missing.status_code == 401
    assert wrong.status_code == 401


@pytest.mark.asyncio
async def test_chat_rejects_oversized_request(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app, "PIPELINE_KEY", "test-secret")
    monkeypatch.setattr(app, "MAX_REQUEST_BYTES", 128)
    body = json.dumps({"messages": [{"role": "user", "content": "x" * 200}]}).encode()
    transport = httpx.ASGITransport(app=app.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://pipeline") as client:
        response = await client.post(
            "/v1/chat/completions",
            headers={"Authorization": "Bearer test-secret", "Content-Type": "application/json"},
            content=body,
        )
    assert response.status_code == 413


def test_validate_messages_rejects_individual_and_total_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(app, "MAX_MESSAGE_CHARS", 5)
    with pytest.raises(app.HTTPException) as individual:
        app._validate_messages([{"role": "user", "content": "123456"}])
    assert individual.value.status_code == 413

    monkeypatch.setattr(app, "MAX_MESSAGE_CHARS", 10)
    monkeypatch.setattr(app, "MAX_TOTAL_MESSAGE_CHARS", 5)
    with pytest.raises(app.HTTPException) as total:
        app._validate_messages(
            [
                {"role": "user", "content": "123"},
                {"role": "assistant", "content": "456"},
            ]
        )
    assert total.value.status_code == 413
