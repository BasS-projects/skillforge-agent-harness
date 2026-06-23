"""Tests for verifier helpers: parse_verifier_output, render_verdict_tag, run_verifier."""

import os
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
os.environ.setdefault("PROMPTS_DIR", str(_REPO_ROOT / "prompts"))

import json

import httpx
import pytest

import app


# ---------------------------------------------------------------------------
# parse_verifier_output
# ---------------------------------------------------------------------------

def test_parse_verifier_output_pass():
    result = app.parse_verifier_output('{"pass": true}')
    assert result["pass"] is True
    assert result["problems"] == []
    assert result["required_fix"] == ""


def test_parse_verifier_output_fail():
    result = app.parse_verifier_output('{"pass": false, "problems": ["no citation"]}')
    assert result["pass"] is False
    assert result["problems"] == ["no citation"]


def test_parse_verifier_output_code_fenced():
    raw = '```json\n{"pass": false, "problems": ["stale data"]}\n```'
    result = app.parse_verifier_output(raw)
    assert result["pass"] is False
    assert result["problems"] == ["stale data"]


def test_parse_verifier_output_invalid_json():
    result = app.parse_verifier_output("This is not JSON at all")
    # Graceful fallback: treated as pass
    assert result["pass"] is True
    assert "verifier output not JSON" in result["problems"]


# ---------------------------------------------------------------------------
# render_verdict_tag
# ---------------------------------------------------------------------------

def test_render_verdict_tag_pass():
    tag = app.render_verdict_tag(True, {"pass": True, "problems": [], "required_fix": ""})
    assert tag == "✅ verified"


def test_render_verdict_tag_fail_with_fix():
    tag = app.render_verdict_tag(
        True,
        {"pass": False, "problems": ["no citation"], "required_fix": "add citation"},
    )
    assert tag.startswith("⚠️ unverified:")
    assert "add citation" in tag


def test_render_verdict_tag_disabled():
    tag = app.render_verdict_tag(False, {"pass": True})
    assert tag == "🔕 verifier off"


# ---------------------------------------------------------------------------
# run_verifier (mocked LiteLLM via MockTransport)
# ---------------------------------------------------------------------------

def _make_completion_response(content: str, status_code: int = 200) -> httpx.Response:
    """Build a minimal OpenAI-compatible chat completion response."""
    body = {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
    }
    return httpx.Response(status_code, json=body)


def _mock_transport(content: str, status_code: int = 200) -> httpx.MockTransport:
    """Return a MockTransport that replies with a chat completion containing *content*."""

    def handler(request: httpx.Request) -> httpx.Response:
        if status_code >= 400:
            return httpx.Response(status_code, json={"error": {"message": "mock error"}})
        return _make_completion_response(content, status_code)

    return httpx.MockTransport(handler)


@pytest.mark.asyncio
async def test_run_verifier_freshness_no_sources_fails():
    verdict_json = json.dumps({"pass": False, "problems": ["answer uses no sources"], "required_fix": "add sources"})
    transport = _mock_transport(verdict_json)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        result = await app.run_verifier("What happened today?", "I don't know.", client)
    assert result["pass"] is False
    assert "answer uses no sources" in result["problems"]


@pytest.mark.asyncio
async def test_run_verifier_citation_outside_sources_fails():
    verdict_json = json.dumps({"pass": False, "problems": ["citation outside provided sources"], "required_fix": "remove unsupported citation"})
    transport = _mock_transport(verdict_json)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        result = await app.run_verifier("Explain X.", "According to [fake.com]...", client)
    assert result["pass"] is False
    assert "citation outside provided sources" in result["problems"]


@pytest.mark.asyncio
async def test_run_verifier_conflicting_sources_fails():
    verdict_json = json.dumps({"pass": False, "problems": ["conflicting sources not disclosed"], "required_fix": "disclose conflict"})
    transport = _mock_transport(verdict_json)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        result = await app.run_verifier("Is X true?", "Yes, definitely.", client)
    assert result["pass"] is False
    assert "conflicting sources not disclosed" in result["problems"]


@pytest.mark.asyncio
async def test_run_verifier_model_error_treated_as_pass():
    transport = _mock_transport("", status_code=500)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        result = await app.run_verifier("Hello", "Hi there", client)
    # On upstream error the verifier treats it as pass
    assert result["pass"] is True
    assert any("verifier error" in p for p in result["problems"])
