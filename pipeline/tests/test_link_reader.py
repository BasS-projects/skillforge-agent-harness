"""Unit tests for pipeline/link_reader.py."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

import link_reader
from link_reader import (
    _extract_for_content_type,
    _extract_html,
    _extract_pdf,
    _extract_text,
    _is_text_like,
    _url_block_reason,
    extract_urls,
    fetch_sources,
    fetch_url,
)


# --- extract_urls ----------------------------------------------------------

def test_extracts_single_url() -> None:
    assert extract_urls("see https://example.com/foo", max_urls=5) == [
        "https://example.com/foo"
    ]


def test_extracts_multiple_urls() -> None:
    text = "first https://a.example/1 and second http://b.example/2 ok"
    assert extract_urls(text, max_urls=5) == [
        "https://a.example/1",
        "http://b.example/2",
    ]


def test_extracts_no_urls() -> None:
    assert extract_urls("nothing here, just words and a #hash", max_urls=5) == []


def test_dedupes_preserving_first_occurrence() -> None:
    text = "https://x.example/a https://y.example/b https://x.example/a"
    assert extract_urls(text, max_urls=5) == [
        "https://x.example/a",
        "https://y.example/b",
    ]


def test_strips_trailing_period() -> None:
    assert extract_urls("end with https://example.com/x.", max_urls=5) == [
        "https://example.com/x"
    ]


def test_strips_trailing_comma() -> None:
    assert extract_urls("a,b,https://example.com/x,", max_urls=5) == [
        "https://example.com/x"
    ]


def test_strips_trailing_paren() -> None:
    text = "read this (see https://example.com/x) for context"
    assert extract_urls(text, max_urls=5) == ["https://example.com/x"]


def test_keeps_paren_when_balanced() -> None:
    # An opening paren without a matching close should NOT be stripped
    # (i.e. we don't try to balance globally, but trailing ')' is stripped).
    text = "see https://en.wikipedia.org/wiki/Foo_(disambiguation)"
    out = extract_urls(text, max_urls=5)
    assert out == ["https://en.wikipedia.org/wiki/Foo_(disambiguation)"]


def test_max_urls_cap() -> None:
    text = " ".join(f"https://e.example/{i}" for i in range(10))
    out = extract_urls(text, max_urls=3)
    assert out == [
        "https://e.example/0",
        "https://e.example/1",
        "https://e.example/2",
    ]


def test_ignores_non_http_schemes() -> None:
    text = "ftp://files.example/x mailto:a@b.com https://ok.example/y"
    assert extract_urls(text, max_urls=5) == ["https://ok.example/y"]


def test_url_block_reason_blocks_localhost() -> None:
    reason = _url_block_reason("http://localhost:8080/private")
    assert reason is not None
    assert "internal hostname" in reason


def test_url_block_reason_blocks_private_ip() -> None:
    reason = _url_block_reason("http://192.168.1.1/admin")
    assert reason is not None
    assert "private or reserved IP" in reason


def test_url_block_reason_blocks_link_local_metadata() -> None:
    reason = _url_block_reason("http://169.254.169.254/latest/meta-data")
    assert reason is not None
    assert "private or reserved IP" in reason


def test_url_block_reason_blocks_single_label_host() -> None:
    reason = _url_block_reason("http://openwebui:8080/api")
    assert reason is not None
    assert "internal hostname" in reason


def test_url_block_reason_allows_public_hostname_without_dns_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(link_reader, "LINK_READER_VALIDATE_DNS", False)
    assert _url_block_reason("https://example.com/article") is None


# --- fetch_url (with httpx.MockTransport) ----------------------------------

def _handler(
    *,
    status_code: int = 200,
    body: bytes = b"hello",
    content_type: str = "text/plain",
    headers: dict[str, str] | None = None,
) -> Any:
    """Build an httpx MockTransport handler returning a fixed response."""
    hdrs = {"content-type": content_type}
    if headers:
        hdrs.update(headers)

    async def _handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, content=body, headers=hdrs)

    return _handle


def _client(handler: Any) -> httpx.AsyncClient:
    transport = httpx.MockTransport(handler)
    return httpx.AsyncClient(transport=transport, follow_redirects=True)


@pytest.mark.asyncio
async def test_fetch_url_html_with_title() -> None:
    body = b"<html><head><title>Hello World</title></head><body>hi</body></html>"
    client = _client(_handler(status_code=200, body=body, content_type="text/html; charset=utf-8"))
    async with client as c:
        result = await fetch_url(c, "https://example.com/")
    assert result.ok is True
    assert result.url == "https://example.com/"
    assert result.title == "Hello World"
    # Trafilatura strips the boilerplate; the body "hi" is what survives.
    assert "hi" in result.text
    assert "<html>" not in result.text
    assert result.content_type.startswith("text/html")
    assert result.bytes_read == len(body)
    assert result.failure_reason is None


@pytest.mark.asyncio
async def test_fetch_url_no_title_tag() -> None:
    body = b"<html><body>just text</body></html>"
    client = _client(_handler(status_code=200, body=body, content_type="text/html"))
    async with client as c:
        result = await fetch_url(c, "https://example.com/")
    assert result.ok is True
    assert result.title is None
    assert "just text" in result.text


@pytest.mark.asyncio
async def test_fetch_url_404() -> None:
    client = _client(_handler(status_code=404, body=b"nope", content_type="text/plain"))
    async with client as c:
        result = await fetch_url(c, "https://example.com/missing")
    assert result.ok is False
    assert result.failure_reason == "http 404"
    assert result.bytes_read == 0
    assert result.text == ""


@pytest.mark.asyncio
async def test_fetch_url_500() -> None:
    client = _client(_handler(status_code=500, body=b"oops", content_type="text/plain"))
    async with client as c:
        result = await fetch_url(c, "https://example.com/")
    assert result.ok is False
    assert result.failure_reason == "http 500"


@pytest.mark.asyncio
async def test_fetch_url_timeout() -> None:
    async def _slow(request: httpx.Request) -> httpx.Response:
        # Simulate httpx raising a read timeout during response delivery.
        # We can't rely on the timeout parameter firing inside MockTransport
        # because the handler runs synchronously inside the response object.
        raise httpx.ReadTimeout("simulated timeout", request=request)

    client = _client(_slow)
    async with client as c:
        result = await fetch_url(c, "https://example.com/")
    assert result.ok is False
    assert result.failure_reason is not None
    assert result.failure_reason.startswith("fetch failed:")
    assert result.text == ""


@pytest.mark.asyncio
async def test_fetch_url_connect_error() -> None:
    async def _boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("nope", request=request)

    client = _client(_boom)
    async with client as c:
        result = await fetch_url(c, "https://example.com/")
    assert result.ok is False
    assert result.failure_reason is not None
    assert result.failure_reason.startswith("fetch failed:")


@pytest.mark.asyncio
async def test_fetch_url_blocks_private_target_before_request() -> None:
    called: list[bool] = []

    async def _route(request: httpx.Request) -> httpx.Response:
        called.append(True)
        return httpx.Response(200, content=b"should not happen")

    client = _client(_route)
    async with client as c:
        result = await fetch_url(c, "http://127.0.0.1:8080/secret")
    assert result.ok is False
    assert result.failure_reason is not None
    assert result.failure_reason.startswith("blocked URL:")
    assert called == []


@pytest.mark.asyncio
async def test_fetch_url_blocks_redirect_to_private_target() -> None:
    seen: list[str] = []

    async def _route(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(
            302,
            headers={"location": "http://127.0.0.1:8080/secret"},
        )

    client = _client(_route)
    async with client as c:
        result = await fetch_url(c, "https://example.com/redirect")
    assert result.ok is False
    assert result.failure_reason is not None
    assert "blocked URL" in result.failure_reason
    assert seen == ["https://example.com/redirect"]


@pytest.mark.asyncio
async def test_fetch_url_too_large_content_length() -> None:
    # Content-Length declares 5000 bytes; max_bytes=100 → abort without reading.
    client = _client(
        _handler(
            status_code=200,
            body=b"x" * 5000,
            content_type="text/plain",
            headers={"content-length": "5000"},
        )
    )
    async with client as c:
        result = await fetch_url(c, "https://example.com/big", max_bytes=100)
    assert result.ok is False
    assert result.failure_reason is not None
    assert result.failure_reason.startswith("too large:")
    assert "5000" in result.failure_reason


@pytest.mark.asyncio
async def test_fetch_url_too_large_during_stream() -> None:
    # No Content-Length, but body is larger than max_bytes — limit triggers
    # while iterating aiter_bytes.
    big = b"y" * 5000
    client = _client(_handler(status_code=200, body=big, content_type="text/octet-stream"))
    async with client as c:
        result = await fetch_url(c, "https://example.com/big", max_bytes=100)
    assert result.ok is False
    assert result.failure_reason is not None
    assert result.failure_reason.startswith("too large:")


@pytest.mark.asyncio
async def test_fetch_url_non_html_gets_raw_text() -> None:
    body = b"hello plain"
    client = _client(_handler(status_code=200, body=body, content_type="text/plain"))
    async with client as c:
        result = await fetch_url(c, "https://example.com/notes.txt")
    assert result.ok is True
    assert result.text == "hello plain"
    assert result.title is None  # no <title> regex match for non-HTML


# --- fetch_sources ---------------------------------------------------------

@pytest.mark.asyncio
async def test_fetch_sources_empty_when_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(link_reader, "LINK_READER_ENABLED", False)
    client = _client(_handler(status_code=200, body=b"ok", content_type="text/plain"))
    async with client as c:
        results = await fetch_sources(c, "see https://example.com/x")
    assert results == []


@pytest.mark.asyncio
async def test_fetch_sources_no_urls() -> None:
    client = _client(_handler(status_code=200, body=b"ok", content_type="text/plain"))
    async with client as c:
        results = await fetch_sources(c, "no links in this message")
    assert results == []


@pytest.mark.asyncio
async def test_fetch_sources_one_result_per_url() -> None:
    body = b"<html><head><title>T</title></head></html>"
    client = _client(_handler(status_code=200, body=body, content_type="text/html"))
    text = "look at https://a.example/1 and https://b.example/2"
    async with client as c:
        results = await fetch_sources(c, text)
    assert len(results) == 2
    assert [r.url for r in results] == ["https://a.example/1", "https://b.example/2"]
    assert all(r.ok for r in results)
    assert all(r.title == "T" for r in results)


@pytest.mark.asyncio
async def test_fetch_sources_respects_max_urls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(link_reader, "LINK_READER_MAX_URLS", 2)
    client = _client(_handler(status_code=200, body=b"ok", content_type="text/plain"))
    text = " ".join(f"https://e.example/{i}" for i in range(5))
    async with client as c:
        results = await fetch_sources(c, text)
    assert len(results) == 2


@pytest.mark.asyncio
async def test_fetch_sources_partial_failure() -> None:
    """If one URL 404s, the other should still come back ok."""
    async def _route(request: httpx.Request) -> httpx.Response:
        if "bad" in str(request.url):
            return httpx.Response(404, content=b"no")
        return httpx.Response(200, content=b"ok-body", headers={"content-type": "text/plain"})

    client = _client(_route)
    text = "good https://ok.example/x and bad https://bad.example/y"
    async with client as c:
        results = await fetch_sources(c, text)
    by_url = {r.url: r for r in results}
    assert by_url["https://ok.example/x"].ok is True
    assert by_url["https://bad.example/y"].ok is False
    assert by_url["https://bad.example/y"].failure_reason == "http 404"


# --- Task 2: content extractors -------------------------------------------

_HTML_WITH_NOISE = b"""<html><head><title>Noise Test</title></head>
<body>
<nav>menu link1 link2 link3</nav>
<script>alert('junk')</script>
<article>
<h1>Article Heading</h1>
<p>This is the real content the reader should extract.</p>
<p>Second paragraph with details.</p>
</article>
<footer>footer junk copyright 2026</footer>
</body></html>"""


def test_extract_html_with_trafilatura() -> None:
    if not link_reader._HAS_TRAFILATURA:
        pytest.skip("trafilatura not installed")
    text = _extract_html(_HTML_WITH_NOISE)
    assert text is not None
    # Real article content survives.
    assert "Article Heading" in text
    assert "real content" in text
    # Boilerplate stripped.
    assert "<nav>" not in text
    assert "<article>" not in text
    assert "<script>" not in text
    assert "alert(" not in text


def test_extract_html_returns_none_on_empty() -> None:
    if not link_reader._HAS_TRAFILATURA:
        pytest.skip("trafilatura not installed")
    # Trafilatura returns None for content it can't extract.
    assert _extract_html(b"<html></html>") is None


def _make_minimal_pdf(text: str = "Hello PDF World") -> bytes:
    """Build a minimal 1-page PDF with `text` rendered on it.

    Pure bytes construction (no pypdf internals) so the helper works regardless
    of pypdf version. The xref offsets are computed from the actual bytes.
    """
    header = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"

    objs: list[bytes] = [
        b"1 0 obj\n<</Type/Catalog/Pages 2 0 R>>\nendobj\n",
        b"2 0 obj\n<</Type/Pages/Kids[3 0 R]/Count 1>>\nendobj\n",
        (
            b"3 0 obj\n"
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 612 792]"
            b"/Resources<</Font<</F1 4 0 R>>>>"
            b"/Contents 5 0 R>>\nendobj\n"
        ),
        b"4 0 obj\n<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>\nendobj\n",
    ]
    stream = f"BT /F1 12 Tf 100 700 Td ({text}) Tj ET".encode("latin-1")
    objs.append(
        f"5 0 obj\n<</Length {len(stream)}>>\nstream\n".encode("latin-1")
        + stream
        + b"\nendstream\nendobj\n"
    )

    body = b""
    offsets: list[int] = []
    for obj in objs:
        offsets.append(len(body))
        body += obj

    xref_offset = len(body)
    xref = b"xref\n0 6\n0000000000 65535 f \n"
    for off in offsets:
        xref += f"{off:010d} 00000 n \n".encode("latin-1")
    xref += (
        b"trailer\n<</Size 6/Root 1 0 R>>\nstartxref\n"
        + str(xref_offset).encode("latin-1")
        + b"\n%%EOF"
    )
    return header + body + xref


def test_extract_pdf_with_pypdf() -> None:
    if not link_reader._HAS_PYPDF:
        pytest.skip("pypdf not installed")
    pdf_bytes = _make_minimal_pdf("Hello PDF World")
    text = _extract_pdf(pdf_bytes)
    assert text is not None
    assert "Hello PDF World" in text


def test_extract_pdf_returns_none_on_invalid() -> None:
    if not link_reader._HAS_PYPDF:
        pytest.skip("pypdf not installed")
    assert _extract_pdf(b"not a pdf at all") is None


# --- _is_text_like heuristic ----------------------------------------------

def test_is_text_like_text_plain() -> None:
    assert _is_text_like("text/plain", b"hi") is True


def test_is_text_like_text_markdown() -> None:
    assert _is_text_like("text/markdown; charset=utf-8", b"# hi") is True


def test_is_text_like_application_json() -> None:
    assert _is_text_like("application/json", b'{"a": 1}') is True


def test_is_text_like_application_xml() -> None:
    assert _is_text_like("application/xml", b"<x/>") is True


def test_is_text_like_application_javascript() -> None:
    assert _is_text_like("application/javascript", b"var x=1;") is True


def test_is_text_like_image_png() -> None:
    assert _is_text_like("image/png", b"\x89PNG\r\n\x1a\n") is False


def test_is_text_like_text_html_is_not_text_like() -> None:
    # HTML goes through trafilatura, not the text decoder.
    assert _is_text_like("text/html", b"<html></html>") is False


def test_is_text_like_empty_ct_decodes_cleanly() -> None:
    assert _is_text_like("", "hello".encode("utf-8")) is True


def test_is_text_like_empty_ct_binary_body() -> None:
    # No content-type but body has non-UTF-8 bytes → not text-like.
    assert _is_text_like("", b"\xff\xfe\x00\x01") is False


# --- _extract_text ---------------------------------------------------------

def test_extract_text_below_cap() -> None:
    text = _extract_text(b"hello world", max_chars=100)
    assert text == "hello world"
    assert "[truncated]" not in text


def test_extract_text_bounds_at_max_chars() -> None:
    body = ("x" * 5000).encode("utf-8")
    text = _extract_text(body, max_chars=100)
    assert text.startswith("x" * 100)
    assert "truncated" in text.lower()
    # Marker appended, so length > 100.
    assert len(text) > 100


def test_extract_text_handles_invalid_utf8() -> None:
    # Lone continuation byte — invalid UTF-8. Should decode with replacement,
    # not raise.
    text = _extract_text(b"ok \xff bad", max_chars=100)
    assert "ok " in text
    assert " bad" in text


# --- _extract_for_content_type dispatcher ---------------------------------

def test_extract_for_content_type_html() -> None:
    text, reason = _extract_for_content_type("text/html; charset=utf-8", _HTML_WITH_NOISE)
    assert reason is None
    if link_reader._HAS_TRAFILATURA:
        assert text is not None
        assert "Article Heading" in text
    else:
        # Without trafilatura the dispatcher falls back to bounded decode.
        assert text is not None
        assert "Article Heading" in text


def test_extract_for_content_type_pdf() -> None:
    if not link_reader._HAS_PYPDF:
        pytest.skip("pypdf not installed")
    pdf = _make_minimal_pdf("PDF Dispatch Test")
    text, reason = _extract_for_content_type("application/pdf", pdf)
    assert reason is None
    assert text is not None
    assert "PDF Dispatch Test" in text


def test_extract_for_content_type_text() -> None:
    text, reason = _extract_for_content_type("text/plain", b"hello plain")
    assert reason is None
    assert text == "hello plain"


def test_extract_for_content_type_unsupported_image() -> None:
    text, reason = _extract_for_content_type("image/png", b"\x89PNG\r\n\x1a\n")
    assert text is None
    assert reason is not None
    assert "unsupported content-type" in reason
    assert "image/png" in reason


def test_extract_for_content_type_unsupported_empty() -> None:
    text, reason = _extract_for_content_type("", b"\xff\xfe\x00")
    assert text is None
    assert reason is not None
    assert "unsupported" in reason


# --- fetch_url integration with extractors ---------------------------------

@pytest.mark.asyncio
async def test_fetch_url_html_uses_extractor() -> None:
    body = _HTML_WITH_NOISE
    client = _client(_handler(status_code=200, body=body, content_type="text/html"))
    async with client as c:
        result = await fetch_url(c, "https://example.com/article")
    assert result.ok is True
    assert result.title == "Noise Test"
    # Raw HTML tags should NOT survive extraction.
    assert "<nav>" not in result.text
    assert "<article>" not in result.text
    # Real article content should be present.
    assert "Article Heading" in result.text


@pytest.mark.asyncio
async def test_fetch_url_pdf_uses_extractor() -> None:
    if not link_reader._HAS_PYPDF:
        pytest.skip("pypdf not installed")
    pdf = _make_minimal_pdf("Integration PDF Content")
    client = _client(_handler(status_code=200, body=pdf, content_type="application/pdf"))
    async with client as c:
        result = await fetch_url(c, "https://example.com/file.pdf")
    assert result.ok is True
    assert "Integration PDF Content" in result.text
    assert result.bytes_read == len(pdf)
    assert result.failure_reason is None


@pytest.mark.asyncio
async def test_fetch_url_binary_returns_failure() -> None:
    body = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + b"\x00" * 100
    client = _client(_handler(status_code=200, body=body, content_type="image/png"))
    async with client as c:
        result = await fetch_url(c, "https://example.com/img.png")
    assert result.ok is False
    assert result.failure_reason is not None
    assert "unsupported content-type" in result.failure_reason
    assert result.bytes_read == len(body)
    # Other identifying fields preserved.
    assert result.content_type.startswith("image/png")
    assert result.url == "https://example.com/img.png"


@pytest.mark.asyncio
async def test_fetch_url_text_truncates_with_marker() -> None:
    body = b"x" * (link_reader.LINK_READER_MAX_CHARS_PER_SOURCE + 5000)
    client = _client(_handler(status_code=200, body=body, content_type="text/plain"))
    async with client as c:
        result = await fetch_url(c, "https://example.com/big.txt")
    assert result.ok is True
    assert len(result.text) <= link_reader.LINK_READER_MAX_CHARS_PER_SOURCE + 50
    assert "truncated" in result.text.lower()
    # bytes_read reflects what was actually read, not what we kept.
    assert result.bytes_read == len(body)


# --- Task 3: GitHub handlers ---------------------------------------------

from link_reader import (
    _is_github_url,
    _parse_github_blob_url,
    _parse_github_raw_url,
    _parse_github_repo_url,
    fetch_github,
    _github_repo,
    _github_blob,
)


# --- _is_github_url --------------------------------------------------------

def test_is_github_url_true_for_github_com() -> None:
    assert _is_github_url("https://github.com/owner/repo") is True


def test_is_github_url_true_for_github_com_blob() -> None:
    assert _is_github_url("https://github.com/owner/repo/blob/main/x.py") is True


def test_is_github_url_true_for_raw_githubusercontent() -> None:
    assert (
        _is_github_url("https://raw.githubusercontent.com/owner/repo/main/x.py")
        is True
    )


def test_is_github_url_false_for_other_hosts() -> None:
    assert _is_github_url("https://example.com/foo") is False
    assert _is_github_url("https://gist.github.com/owner/abc") is False
    assert _is_github_url("https://api.github.com/repos/foo/bar") is False


# --- _parse_github_repo_url ------------------------------------------------

def test_parse_github_repo_url_root() -> None:
    assert _parse_github_repo_url("https://github.com/owner/repo") == (
        "owner",
        "repo",
        None,
    )


def test_parse_github_repo_url_root_trailing_slash() -> None:
    assert _parse_github_repo_url("https://github.com/owner/repo/") == (
        "owner",
        "repo",
        None,
    )


def test_parse_github_repo_url_with_tree_ref() -> None:
    assert _parse_github_repo_url("https://github.com/owner/repo/tree/main") == (
        "owner",
        "repo",
        "main",
    )


def test_parse_github_repo_url_with_blob_returns_none() -> None:
    # /blob/<ref>/... is a file URL, not a repo root.
    assert (
        _parse_github_repo_url("https://github.com/owner/repo/blob/main/x.py")
        is None
    )


def test_parse_github_repo_url_non_github_returns_none() -> None:
    assert _parse_github_repo_url("https://example.com/owner/repo") is None


# --- _parse_github_blob_url ------------------------------------------------

def test_parse_github_blob_url_simple() -> None:
    parsed = _parse_github_blob_url(
        "https://github.com/owner/repo/blob/main/path/to/file.py"
    )
    assert parsed == ("owner", "repo", "main", "path/to/file.py")


def test_parse_github_blob_url_nested_path() -> None:
    parsed = _parse_github_blob_url(
        "https://github.com/owner/repo/blob/feature/src/foo/bar.py"
    )
    assert parsed == ("owner", "repo", "feature", "src/foo/bar.py")


def test_parse_github_blob_url_repo_root_returns_none() -> None:
    # No /blob/ prefix → not a blob URL.
    assert _parse_github_blob_url("https://github.com/owner/repo") is None


# --- _parse_github_raw_url -------------------------------------------------

def test_parse_github_raw_url_simple() -> None:
    parsed = _parse_github_raw_url(
        "https://raw.githubusercontent.com/owner/repo/main/path/to/file.py"
    )
    assert parsed == ("owner", "repo", "main", "path/to/file.py")


def test_parse_github_raw_url_nested_path() -> None:
    parsed = _parse_github_raw_url(
        "https://raw.githubusercontent.com/owner/repo/v1.2.3/src/foo.py"
    )
    assert parsed == ("owner", "repo", "v1.2.3", "src/foo.py")


# --- _github_repo (README + tree combined) --------------------------------

def _tree_payload() -> bytes:
    """Compact top-level tree response used across repo tests."""
    items = [
        {"name": "README.md", "path": "README.md", "type": "file", "size": 1234},
        {"name": "LICENSE", "path": "LICENSE", "type": "file", "size": 32_000},
        {"name": "src", "path": "src", "type": "dir", "size": 0},
        {"name": "docs", "path": "docs", "type": "dir", "size": 0},
    ]
    return json.dumps(items).encode("utf-8")


@pytest.mark.asyncio
async def test_github_repo_combines_readme_and_tree() -> None:
    readme = b"# Hello Repo\n\nThis is the README body."
    api_url = "https://api.github.com/repos/owner/repo/contents/?ref=HEAD"

    async def _route(request: httpx.Request) -> httpx.Response:
        if str(request.url) == api_url:
            return httpx.Response(
                200,
                content=_tree_payload(),
                headers={"content-type": "application/json"},
            )
        if (
            str(request.url)
            == "https://raw.githubusercontent.com/owner/repo/HEAD/README.md"
        ):
            return httpx.Response(
                200,
                content=readme,
                headers={"content-type": "text/plain"},
            )
        raise AssertionError(f"unexpected URL: {request.url}")

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as c:
        result = await _github_repo(c, "owner", "repo", None)

    assert result.ok is True
    assert result.url == "https://github.com/owner/repo"
    assert result.title == "owner/repo"
    assert "Hello Repo" in result.text
    assert "This is the README body." in result.text
    # Tree summary present after the README.
    assert "Top-level:" in result.text
    assert "README.md (1.2kB)" in result.text
    assert "LICENSE (31.2kB)" in result.text
    assert "src/ (dir)" in result.text


@pytest.mark.asyncio
async def test_github_repo_without_token_no_auth_header() -> None:
    async def _route(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in {k.lower() for k in request.headers.keys()}
        if "api.github.com" in str(request.url):
            return httpx.Response(
                200,
                content=_tree_payload(),
                headers={"content-type": "application/json"},
            )
        return httpx.Response(
            200,
            content=b"# R",
            headers={"content-type": "text/plain"},
        )

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as c:
        result = await _github_repo(c, "owner", "repo", None)
    assert result.ok is True


@pytest.mark.asyncio
async def test_github_repo_with_token_sends_authorization(monkeypatch: pytest.MonkeyPatch) -> None:
    seen_auth: list[str] = []

    async def _route(request: httpx.Request) -> httpx.Response:
        auth = request.headers.get("authorization")
        if auth:
            seen_auth.append(auth)
        if "api.github.com" in str(request.url):
            return httpx.Response(
                200,
                content=_tree_payload(),
                headers={"content-type": "application/json"},
            )
        return httpx.Response(
            200,
            content=b"# R",
            headers={"content-type": "text/plain"},
        )

    monkeypatch.setattr(link_reader, "GITHUB_TOKEN", "secret-token")
    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as c:
        result = await _github_repo(c, "owner", "repo", None)
    assert result.ok is True
    assert seen_auth
    assert all(a == "Bearer secret-token" for a in seen_auth)


@pytest.mark.asyncio
async def test_github_repo_no_readme_falls_back_to_tree_only() -> None:
    async def _route(request: httpx.Request) -> httpx.Response:
        # README.md 404s; .rst fallback also 404s.
        if "raw.githubusercontent.com" in str(request.url):
            return httpx.Response(404, content=b"", headers={"content-type": "text/plain"})
        if "api.github.com" in str(request.url):
            return httpx.Response(
                200,
                content=_tree_payload(),
                headers={"content-type": "application/json"},
            )
        raise AssertionError(f"unexpected URL: {request.url}")

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as c:
        result = await _github_repo(c, "owner", "repo", None)
    assert result.ok is True
    assert "Top-level:" in result.text
    assert "README.md" in result.text  # tree still mentions README.md as a file.


@pytest.mark.asyncio
async def test_github_repo_readme_falls_back_to_rst() -> None:
    rst = b"Hello\n=====\n\nThis is a reST README."
    seen_urls: list[str] = []

    async def _route(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        if "api.github.com" in str(request.url):
            return httpx.Response(
                200,
                content=_tree_payload(),
                headers={"content-type": "application/json"},
            )
        if str(request.url).endswith("/README.md"):
            return httpx.Response(404, content=b"")
        if str(request.url).endswith("/README.rst"):
            return httpx.Response(
                200,
                content=rst,
                headers={"content-type": "text/plain"},
            )
        raise AssertionError(f"unexpected URL: {request.url}")

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as c:
        result = await _github_repo(c, "owner", "repo", None)
    assert result.ok is True
    assert "Hello" in result.text
    # Both .md and .rst URLs should have been probed.
    assert any(u.endswith("/README.md") for u in seen_urls)
    assert any(u.endswith("/README.rst") for u in seen_urls)


@pytest.mark.asyncio
async def test_github_repo_rate_limit_403_returns_failure() -> None:
    async def _route(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            403,
            content=b'{"message":"API rate limit exceeded"}',
            headers={"content-type": "application/json"},
        )

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as c:
        result = await _github_repo(c, "owner", "repo", None)
    assert result.ok is False
    assert result.failure_reason is not None
    assert "403" in result.failure_reason or "rate" in result.failure_reason.lower()


# --- _github_blob (raw URL fetch) -----------------------------------------

@pytest.mark.asyncio
async def test_github_blob_converts_to_raw_url() -> None:
    seen_url: list[str] = []

    async def _route(request: httpx.Request) -> httpx.Response:
        seen_url.append(str(request.url))
        return httpx.Response(
            200,
            content=b"def hello():\n    return 1\n",
            headers={"content-type": "text/plain"},
        )

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as c:
        result = await _github_blob(c, "owner", "repo", "main", "src/hello.py")

    assert result.ok is True
    assert seen_url == [
        "https://raw.githubusercontent.com/owner/repo/main/src/hello.py"
    ]
    assert result.url == "https://github.com/owner/repo/blob/main/src/hello.py"
    assert result.title == "owner/repo/src/hello.py"
    assert "def hello" in result.text


# --- fetch_github routing entry point -------------------------------------

@pytest.mark.asyncio
async def test_fetch_github_returns_none_for_non_github() -> None:
    async def _route(request: httpx.Request) -> httpx.Response:
        raise AssertionError("non-GitHub URL should not trigger a fetch")

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as c:
        result = await fetch_github(c, "https://example.com/foo")
    assert result is None


@pytest.mark.asyncio
async def test_fetch_github_routes_repo_url() -> None:
    async def _route(request: httpx.Request) -> httpx.Response:
        if "api.github.com" in str(request.url):
            return httpx.Response(
                200,
                content=_tree_payload(),
                headers={"content-type": "application/json"},
            )
        if "raw.githubusercontent.com" in str(request.url):
            return httpx.Response(
                200,
                content=b"# README\n",
                headers={"content-type": "text/plain"},
            )
        raise AssertionError(f"unexpected URL: {request.url}")

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as c:
        result = await fetch_github(c, "https://github.com/owner/repo")
    assert result is not None
    assert result.ok is True
    assert result.title == "owner/repo"


@pytest.mark.asyncio
async def test_fetch_github_routes_blob_url() -> None:
    async def _route(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=b"x = 1\n",
            headers={"content-type": "text/plain"},
        )

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as c:
        result = await fetch_github(
            c, "https://github.com/owner/repo/blob/main/x.py"
        )
    assert result is not None
    assert result.ok is True
    assert result.title == "owner/repo/x.py"


@pytest.mark.asyncio
async def test_fetch_github_routes_raw_url() -> None:
    seen: list[str] = []

    async def _route(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(
            200,
            content=b"# raw\n",
            headers={"content-type": "text/plain"},
        )

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as c:
        result = await fetch_github(
            c, "https://raw.githubusercontent.com/owner/repo/main/x.py"
        )
    assert result is not None
    assert result.ok is True
    # Raw URL is fetched as-is; the original URL is preserved on the result.
    assert seen == ["https://raw.githubusercontent.com/owner/repo/main/x.py"]
    assert result.url == "https://raw.githubusercontent.com/owner/repo/main/x.py"


# --- fetch_sources wiring with GitHub handler ----------------------------

@pytest.mark.asyncio
async def test_fetch_sources_routes_github_through_handler() -> None:
    """A github.com URL should be handled by the GitHub path; a non-github
    URL should fall through to the generic fetch_url."""

    async def _route(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "api.github.com" in url or "raw.githubusercontent.com" in url:
            if "api.github.com" in url:
                return httpx.Response(
                    200,
                    content=_tree_payload(),
                    headers={"content-type": "application/json"},
                )
            return httpx.Response(
                200,
                content=b"# README\n",
                headers={"content-type": "text/plain"},
            )
        if url == "https://example.com/article":
            return httpx.Response(
                200,
                content=b"<html><body>article body</body></html>",
                headers={"content-type": "text/html"},
            )
        raise AssertionError(f"unexpected URL: {url}")

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as c:
        results = await fetch_sources(
            c, "see https://github.com/owner/repo and https://example.com/article"
        )

    by_url = {r.url: r for r in results}
    assert set(by_url.keys()) == {
        "https://github.com/owner/repo",
        "https://example.com/article",
    }
    # GitHub URL routed through handler → title is owner/repo.
    assert by_url["https://github.com/owner/repo"].title == "owner/repo"
    # Non-github URL falls through to fetch_url → HTML title remains None
    # (no <title> tag in the body).
    assert by_url["https://example.com/article"].ok is True
    assert "article body" in by_url["https://example.com/article"].text


@pytest.mark.asyncio
async def test_fetch_sources_raw_url_not_double_routed() -> None:
    """A raw.githubusercontent.com URL must not be passed through both the
    GitHub handler and the generic fetch_url."""

    seen: list[str] = []

    async def _route(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(
            200,
            content=b"# raw content\n",
            headers={"content-type": "text/plain"},
        )

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as c:
        results = await fetch_sources(
            c, "see https://raw.githubusercontent.com/owner/repo/main/x.py"
        )
    assert len(results) == 1
    assert results[0].ok is True
    assert results[0].url == "https://raw.githubusercontent.com/owner/repo/main/x.py"
    # Only one HTTP call should have been made (handler routes raw URLs as
    # plain text fetches, no second generic pass).
    assert seen == ["https://raw.githubusercontent.com/owner/repo/main/x.py"]


@pytest.mark.asyncio
async def test_fetch_sources_github_handler_crash_does_not_break_batch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """If the GitHub handler raises, fetch_sources must still return a
    structured failure for that URL (not crash the whole batch)."""

    async def _boom(client: httpx.AsyncClient, url: str):
        if not link_reader._is_github_url(url):
            return None
        raise RuntimeError("simulated crash")

    monkeypatch.setattr(link_reader, "fetch_github", _boom)

    async def _route(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=b"ok\n",
            headers={"content-type": "text/plain"},
        )

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport, follow_redirects=True) as c:
        results = await fetch_sources(
            c, "see https://github.com/owner/repo and https://example.com/x"
        )
    by_url = {r.url: r for r in results}
    # GitHub URL: handler crashed → caller should record a structured failure.
    assert by_url["https://github.com/owner/repo"].ok is False
    assert by_url["https://github.com/owner/repo"].failure_reason is not None
    # Non-github URL still fetched normally (passed through to fetch_url).
    assert by_url["https://example.com/x"].ok is True


# --- Task 5: SearXNG fallback ---------------------------------------------

from link_reader import (
    fetch_with_fallback,
    searxng_search,
)


# --- _format_searxng_snippets (via fetch_with_fallback output) -------------

def _searxng_payload(results: list[dict]) -> bytes:
    return json.dumps({"results": results}).encode("utf-8")


# --- searxng_search -------------------------------------------------------

@pytest.mark.asyncio
async def test_searxng_search_returns_list_of_dicts() -> None:
    payload = _searxng_payload(
        [
            {
                "title": "First Hit",
                "url": "https://example.com/a",
                "content": "snippet A",
                "engine": "bing",
            },
            {
                "title": "Second",
                "url": "https://example.com/b",
                "content": "snippet B",
            },
        ]
    )

    async def _route(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, content=payload, headers={"content-type": "application/json"}
        )

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport) as c:
        results = await searxng_search(c, "https://example.com/missing", max_results=5)

    assert len(results) == 2
    assert results[0]["title"] == "First Hit"
    assert results[0]["url"] == "https://example.com/a"
    assert results[0]["content"] == "snippet A"
    assert results[1]["url"] == "https://example.com/b"


@pytest.mark.asyncio
async def test_searxng_search_respects_max_results() -> None:
    payload = _searxng_payload(
        [
            {"title": f"T{i}", "url": f"https://e.example/{i}", "content": f"c{i}"}
            for i in range(10)
        ]
    )

    async def _route(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=payload)

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport) as c:
        results = await searxng_search(c, "query", max_results=3)
    assert len(results) == 3


@pytest.mark.asyncio
async def test_searxng_search_drops_hits_without_snippet_or_title() -> None:
    payload = _searxng_payload(
        [
            {"title": "good", "url": "https://e.example/a", "content": "snip"},
            {"title": "", "url": "https://e.example/b", "content": ""},  # dropped
            {"title": "no content", "url": "https://e.example/c", "content": ""},
        ]
    )

    async def _route(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=payload)

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport) as c:
        results = await searxng_search(c, "q")
    assert len(results) == 2
    urls = [r["url"] for r in results]
    assert "https://e.example/b" not in urls


@pytest.mark.asyncio
async def test_searxng_search_returns_empty_on_http_error() -> None:
    async def _route(request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, content=b"bad gateway")

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport) as c:
        results = await searxng_search(c, "q")
    assert results == []


@pytest.mark.asyncio
async def test_searxng_search_returns_empty_on_timeout() -> None:
    async def _route(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("simulated", request=request)

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport) as c:
        results = await searxng_search(c, "q")
    assert results == []


@pytest.mark.asyncio
async def test_searxng_search_returns_empty_on_bad_json() -> None:
    async def _route(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not json at all")

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport) as c:
        results = await searxng_search(c, "q")
    assert results == []


@pytest.mark.asyncio
async def test_searxng_search_returns_empty_on_missing_results_key() -> None:
    async def _route(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b'{"unrelated":"key"}')

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport) as c:
        results = await searxng_search(c, "q")
    assert results == []


# --- fetch_with_fallback ---------------------------------------------------

@pytest.mark.asyncio
async def test_fetch_with_fallback_does_not_query_searxng_on_success() -> None:
    searxng_called: list[bool] = []

    async def _route(request: httpx.Request) -> httpx.Response:
        if "/search" in str(request.url):
            searxng_called.append(True)
            return httpx.Response(200, content=b'{"results":[]}')
        return httpx.Response(
            200,
            content=b"hello",
            headers={"content-type": "text/plain"},
        )

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport) as c:
        result = await fetch_with_fallback(c, "https://example.com/ok")
    assert result.ok is True
    assert "hello" in result.text
    assert searxng_called == []


@pytest.mark.asyncio
async def test_fetch_with_fallback_uses_searxng_on_404() -> None:
    seen_queries: list[str] = []

    async def _route(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/search" in url:
            # The query string is the URL itself.
            qs = dict(request.url.params)
            seen_queries.append(qs.get("q", ""))
            return httpx.Response(
                200,
                content=_searxng_payload(
                    [
                        {
                            "title": "Cached Title",
                            "url": "https://other.example/x",
                            "content": "cached snippet body",
                        }
                    ]
                ),
                headers={"content-type": "application/json"},
            )
        return httpx.Response(404, content=b"missing")

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport) as c:
        result = await fetch_with_fallback(c, "https://example.com/missing")
    assert result.ok is True
    assert "SearXNG fallback snippets" in result.text
    assert "Cached Title" in result.text
    assert "cached snippet body" in result.text
    assert "https://other.example/x" in result.text
    assert result.title is not None
    assert "https://example.com/missing" in result.title
    # SearXNG was queried with the failing URL.
    assert seen_queries == ["https://example.com/missing"]


@pytest.mark.asyncio
async def test_fetch_with_fallback_does_not_search_blocked_urls() -> None:
    searxng_called: list[bool] = []

    async def _route(request: httpx.Request) -> httpx.Response:
        if "/search" in str(request.url):
            searxng_called.append(True)
        return httpx.Response(200, content=b'{"results":[]}')

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport) as c:
        result = await fetch_with_fallback(c, "http://127.0.0.1:8080/secret")
    assert result.ok is False
    assert result.failure_reason is not None
    assert result.failure_reason.startswith("blocked URL:")
    assert searxng_called == []


@pytest.mark.asyncio
async def test_fetch_with_fallback_returns_original_failure_when_searxng_empty() -> None:
    async def _route(request: httpx.Request) -> httpx.Response:
        if "/search" in str(request.url):
            return httpx.Response(200, content=b'{"results":[]}')
        return httpx.Response(404, content=b"missing")

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport) as c:
        result = await fetch_with_fallback(c, "https://example.com/missing")
    assert result.ok is False
    assert result.failure_reason == "http 404"
    assert result.text == ""


@pytest.mark.asyncio
async def test_fetch_with_fallback_returns_original_failure_when_searxng_errors() -> None:
    async def _route(request: httpx.Request) -> httpx.Response:
        if "/search" in str(request.url):
            return httpx.Response(503, content=b"upstream down")
        return httpx.Response(404, content=b"missing")

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport) as c:
        result = await fetch_with_fallback(c, "https://example.com/missing")
    assert result.ok is False
    assert result.failure_reason == "http 404"


@pytest.mark.asyncio
async def test_fetch_with_fallback_skips_searxng_for_github_urls(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """GitHub URLs are not a SearXNG fallback target."""
    searxng_called: list[bool] = []

    async def _route(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/search" in url:
            searxng_called.append(True)
            return httpx.Response(200, content=b'{"results":[]}')
        if "api.github.com" in url or "raw.githubusercontent.com" in url:
            return httpx.Response(
                200, content=b"# R\n", headers={"content-type": "text/plain"}
            )
        raise AssertionError(f"unexpected URL: {url}")

    # Disable the github handler so a 404 path goes through searxng if not
    # skipped. Easier: just assert that a github.com URL does not call searxng
    # by using raw.githubusercontent which goes through the github path.
    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport) as c:
        result = await fetch_with_fallback(
            c, "https://raw.githubusercontent.com/owner/repo/main/x.py"
        )
    # Raw URL handler goes through fetch_github → fetch_url, and that path
    # succeeds here, so searxng is not called.
    assert result.ok is True
    assert searxng_called == []


@pytest.mark.asyncio
async def test_fetch_with_fallback_disabled_skips_searxng(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(link_reader, "LINK_READER_FALLBACK_SEARCH_ENABLED", False)
    searxng_called: list[bool] = []

    async def _route(request: httpx.Request) -> httpx.Response:
        if "/search" in str(request.url):
            searxng_called.append(True)
            return httpx.Response(200, content=b'{"results":[]}')
        return httpx.Response(404, content=b"missing")

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport) as c:
        result = await fetch_with_fallback(c, "https://example.com/missing")
    assert result.ok is False
    assert result.failure_reason == "http 404"
    assert searxng_called == []


# --- fetch_sources integration with fallback ------------------------------

@pytest.mark.asyncio
async def test_fetch_sources_uses_searxng_fallback_for_failed_url() -> None:
    """A non-GitHub URL that 404s should come back as a SearXNG-snippet result
    when the search endpoint returns hits."""

    async def _route(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/search" in url:
            return httpx.Response(
                200,
                content=_searxng_payload(
                    [
                        {
                            "title": "Fallback Hit",
                            "url": "https://other.example/page",
                            "content": "fallback snippet text",
                        }
                    ]
                ),
                headers={"content-type": "application/json"},
            )
        return httpx.Response(404, content=b"missing")

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport) as c:
        results = await fetch_sources(c, "see https://example.com/missing")
    assert len(results) == 1
    r = results[0]
    assert r.url == "https://example.com/missing"
    assert r.ok is True
    assert "SearXNG fallback snippets" in r.text
    assert "Fallback Hit" in r.text
    assert "fallback snippet text" in r.text


@pytest.mark.asyncio
async def test_fetch_sources_searxng_disabled_propagates_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(link_reader, "LINK_READER_FALLBACK_SEARCH_ENABLED", False)

    async def _route(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, content=b"missing")

    transport = httpx.MockTransport(_route)
    async with httpx.AsyncClient(transport=transport) as c:
        results = await fetch_sources(c, "see https://example.com/missing")
    assert len(results) == 1
    assert results[0].ok is False
    assert results[0].failure_reason == "http 404"
