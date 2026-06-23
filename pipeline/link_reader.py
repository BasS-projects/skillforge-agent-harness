"""Link reader: detect URLs in user messages, fetch them with bounded resources.

This module is the foundation of the free, self-hosted link-reader pipeline.
Tasks 2 and 3 add content extractors (HTML→text, PDF, GitHub handlers) that
build on the `fetch_url` primitive here.

Public surface:
- SourceResult: structured per-URL outcome.
- extract_urls(text, max_urls) -> list[str]
- fetch_url(client, url, *, timeout, max_bytes) -> SourceResult
- fetch_github(client, url) -> SourceResult | None
- fetch_with_fallback(client, url) -> SourceResult
- searxng_search(client, query, *, max_results) -> list[dict[str, str]]
- fetch_sources(client, text) -> list[SourceResult]
"""

from __future__ import annotations

import asyncio
import ipaddress
import io
import json
import logging
import os
import re
import socket
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

import httpx

try:
    import trafilatura  # type: ignore
    _HAS_TRAFILATURA = True
except ImportError:
    _HAS_TRAFILATURA = False

try:
    import pypdf  # type: ignore
    _HAS_PYPDF = True
except ImportError:
    _HAS_PYPDF = False

log = logging.getLogger("pipeline.link_reader")

# --- Config ---------------------------------------------------------------

LINK_READER_ENABLED = os.environ.get("LINK_READER_ENABLED", "True").lower() in (
    "1",
    "true",
    "yes",
)
LINK_READER_MAX_URLS = int(os.environ.get("LINK_READER_MAX_URLS", "3"))
LINK_READER_MAX_BYTES_PER_SOURCE = int(
    os.environ.get("LINK_READER_MAX_BYTES_PER_SOURCE", str(1024 * 1024))
)  # 1 MiB
LINK_READER_TIMEOUT_SECONDS = float(os.environ.get("LINK_READER_TIMEOUT_SECONDS", "15"))
LINK_READER_MAX_CHARS_PER_SOURCE = int(
    os.environ.get("LINK_READER_MAX_CHARS_PER_SOURCE", "12000")
)
# GITHUB_TOKEN is optional. With it, GitHub API requests are authenticated and
# public rate limits are higher; without it, public API access still works but
# is aggressively rate-limited.
GITHUB_TOKEN = os.environ.get("GITHUB_TOKEN") or None

# SearXNG fallback (Task 5). When a direct fetch fails for a non-GitHub URL,
# `fetch_with_fallback` queries this SearXNG instance's JSON endpoint and
# injects the snippets as a labeled fallback source.
SEARXNG_BASE_URL = os.environ.get(
    "SEARXNG_BASE_URL", "http://searxng:8080"
).rstrip("/")
LINK_READER_FALLBACK_SEARCH_ENABLED = os.environ.get(
    "LINK_READER_FALLBACK_SEARCH_ENABLED", "True"
).lower() in ("1", "true", "yes")
SEARXNG_TIMEOUT_SECONDS = float(
    os.environ.get("SEARXNG_TIMEOUT_SECONDS", "10")
)
LINK_READER_SEARXNG_MAX_RESULTS = int(
    os.environ.get("LINK_READER_SEARXNG_MAX_RESULTS", "5")
)
LINK_READER_MAX_REDIRECTS = int(os.environ.get("LINK_READER_MAX_REDIRECTS", "5"))
LINK_READER_VALIDATE_DNS = os.environ.get("LINK_READER_VALIDATE_DNS", "False").lower() in (
    "1",
    "true",
    "yes",
)


# --- Result type ----------------------------------------------------------

@dataclass
class SourceResult:
    url: str
    title: str | None
    text: str
    content_type: str
    ok: bool
    failure_reason: str | None
    bytes_read: int


# --- URL detection + normalization ---------------------------------------

# Match http(s) URLs up to whitespace / common terminators. We are intentionally
# loose: trailing characters are stripped by `_strip_trailing_punct`.
_URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)
# Characters we always strip from the end of a candidate URL if present.
_TRAILING_PUNCT = ".,);]'"
_BLOCKED_HOSTNAMES = frozenset({"localhost", "localhost.localdomain"})


def _looks_like_url(candidate: str) -> bool:
    """True if `candidate` parses as an http(s) URL with a host."""
    try:
        parsed = urlparse(candidate)
    except ValueError:
        return False
    return parsed.scheme in ("http", "https") and bool(parsed.hostname)


def _is_blocked_ip(ip: ipaddress._BaseAddress) -> bool:
    """Return True for addresses that should never be fetched from user input."""
    return any(
        (
            ip.is_private,
            ip.is_loopback,
            ip.is_link_local,
            ip.is_multicast,
            ip.is_reserved,
            ip.is_unspecified,
        )
    )


def _url_block_reason(url: str) -> str | None:
    """Validate a URL target before fetching it.

    Blocks localhost, private/reserved IP ranges, link-local metadata addresses,
    internal hostnames without dots, and hostnames that resolve to blocked IPs.
    """
    if not _looks_like_url(url):
        return "blocked URL: invalid or unsupported URL"

    parsed = urlparse(url)
    host = parsed.hostname or ""
    host_lc = host.lower().rstrip(".")
    if host_lc in _BLOCKED_HOSTNAMES:
        return f"blocked URL: internal hostname {host_lc}"

    try:
        ip = ipaddress.ip_address(host_lc.strip("[]"))
    except ValueError:
        ip = None
    if ip is not None:
        if _is_blocked_ip(ip):
            return f"blocked URL: private or reserved IP {ip}"
        return None

    # Docker/internal service names are normally single-label names like
    # `openwebui`, `litellm`, or `searxng`. Block them from user-supplied URLs.
    if "." not in host_lc:
        return f"blocked URL: internal hostname {host_lc}"

    if not LINK_READER_VALIDATE_DNS:
        return None

    try:
        infos = socket.getaddrinfo(host_lc, None, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        return f"blocked URL: DNS lookup failed for {host_lc}: {exc}"

    for family, _socktype, _proto, _canonname, sockaddr in infos:
        if family not in (socket.AF_INET, socket.AF_INET6):
            continue
        resolved = ipaddress.ip_address(sockaddr[0])
        if _is_blocked_ip(resolved):
            return f"blocked URL: {host_lc} resolves to private or reserved IP {resolved}"
    return None




def _strip_trailing_punct(url: str) -> str:
    """Strip trailing characters that are unlikely to be part of the URL.

    Examples:
        https://x.com/y.    -> https://x.com/y
        https://x.com/y),   -> https://x.com/y
        https://en.wikipedia.org/wiki/Foo_(bar) -> unchanged
            (removing the trailing ')' would leave an unmatched '(', which is
            a sign the ')' belongs to the URL itself).
    """
    while url and url[-1] in _TRAILING_PUNCT:
        trimmed = url[:-1]

        # Stop if removing a ')' would leave an unmatched '('. The ')' is then
        # part of the URL, not surrounding prose.
        if url[-1] == ")" and trimmed.count("(") > trimmed.count(")"):
            break
        url = trimmed
    return url


def extract_urls(text: str, max_urls: int) -> list[str]:
    """Extract http/https URLs from `text`, normalize, dedupe, cap at `max_urls`.

    Order is preserved by first occurrence. Trailing punctuation that's not
    part of the URL (e.g. a sentence-final period or a closing paren that
    belongs to the surrounding prose) is stripped.
    """
    if not text or max_urls <= 0:
        return []

    seen: set[str] = set()
    out: list[str] = []
    for match in _URL_RE.finditer(text):
        if len(out) >= max_urls:
            break
        candidate = _strip_trailing_punct(match.group(0))
        if not _looks_like_url(candidate):
            continue
        if candidate in seen:
            continue
        seen.add(candidate)
        out.append(candidate)
    return out


# --- Title extraction -----------------------------------------------------

_TITLE_RE = re.compile(rb"<title\b[^>]*>(.*?)</title\s*>", re.IGNORECASE | re.DOTALL)
_WHITESPACE_RE = re.compile(r"\s+")


def _extract_title(html: bytes) -> str | None:
    match = _TITLE_RE.search(html)
    if not match:
        return None
    raw = match.group(1).strip()
    # Decode with replacement so a stray non-UTF-8 byte doesn't kill extraction.
    text = raw.decode("utf-8", errors="replace")
    # Collapse runs of whitespace for a tidy title.
    text = _WHITESPACE_RE.sub(" ", text).strip()
    return text or None


# --- Content extractors (Task 2) -------------------------------------------

# Truncation marker applied when the decoded text exceeds the char cap.
_TRUNCATION_MARKER = "\n\n[...truncated...]"
# Content types we route to `_extract_pdf`. Exact match (no params).
_PDF_CT = "application/pdf"
# Exact content-types that are safe to pass through `_is_text_like`.
_TEXT_LIKE_EXACT = frozenset({
    "application/json",
    "application/xml",
    "application/javascript",
})


def _extract_html(body: bytes) -> str | None:
    """Extract readable text from HTML via trafilatura.

    Returns None if trafilatura isn't installed or extraction yields nothing
    usable. Callers should fall back to text-like decode on None.
    """
    if not _HAS_TRAFILATURA:
        return None
    try:
        text = trafilatura.extract(
            body.decode("utf-8", errors="replace"),
            include_comments=False,
            include_tables=False,
            no_fallback=False,
        )
    except Exception as exc:  # trafilatura can raise on weird inputs
        log.warning("trafilatura extraction failed: %s", exc)
        return None
    if not text:
        return None
    return text.strip() or None


def _extract_pdf(body: bytes) -> str | None:
    """Extract text from PDF bytes via pypdf.

    Returns None if pypdf isn't installed, the body isn't a valid PDF, or
    no text can be extracted.
    """
    if not _HAS_PYPDF:
        return None
    try:
        reader = pypdf.PdfReader(io.BytesIO(body))
        parts = [page.extract_text() or "" for page in reader.pages]
    except Exception as exc:
        log.warning("pypdf extraction failed: %s", exc)
        return None
    text = "\n\n".join(p for p in parts if p)
    return text.strip() or None


def _is_text_like(content_type: str, body: bytes) -> bool:
    """Heuristic: is this content-type / body likely readable text?

    Used to decide whether to apply bounded UTF-8 decode without any
    special-purpose extractor. HTML is excluded because it goes through
    trafilatura.
    """
    ct = content_type.split(";", 1)[0].strip().lower()
    if not ct:
        # No content-type: trust the bytes — try a clean UTF-8 decode.
        try:
            body.decode("utf-8")
        except UnicodeDecodeError:
            return False
        return True
    if ct.startswith("text/"):
        return not ct.startswith("text/html")
    return ct in _TEXT_LIKE_EXACT


def _extract_text(body: bytes, max_chars: int) -> str:
    """Decode `body` as UTF-8 (with replacement) and truncate at `max_chars`.

    Truncation appends a marker so downstream code can detect it.
    """
    text = body.decode("utf-8", errors="replace")
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + _TRUNCATION_MARKER


def _extract_for_content_type(
    content_type: str, body: bytes
) -> tuple[str | None, str | None]:
    """Dispatch extraction by content-type.

    Returns (text, None) on success, (None, None) when no extractor applies,
    or (None, failure_reason) when content is unsupported. `failure_reason`
    is set only for binary content we explicitly refuse to ingest.
    """
    ct = content_type.split(";", 1)[0].strip().lower()

    # HTML-ish → trafilatura, with text-decode fallback.
    if ct.startswith("text/html") or ct == "application/xhtml+xml":
        text = _extract_html(body)
        if text is not None:
            return text, None
        return _extract_text(body, LINK_READER_MAX_CHARS_PER_SOURCE), None

    # PDF → pypdf. No fallback — if extraction fails, that's a failure.
    if ct == _PDF_CT:
        text = _extract_pdf(body)
        if text is not None:
            return text, None
        return None, "pdf extraction failed"

    # Text-like → bounded decode.
    if _is_text_like(content_type, body):
        return _extract_text(body, LINK_READER_MAX_CHARS_PER_SOURCE), None

    # Unsupported binary (image, video, audio, octet-stream, ...).
    label = ct or "unknown"
    return None, f"unsupported content-type: {label}"


# --- GitHub handlers (Task 3) ---------------------------------------------
#
# Three URL shapes we know how to handle:
#   1. Repo root:        https://github.com/<owner>/<repo>[/tree/<ref>]
#   2. Blob (file view): https://github.com/<owner>/<repo>/blob/<ref>/<path>
#   3. Raw content:      https://raw.githubusercontent.com/<owner>/<repo>/<ref>/<path>
#
# Repo reads are bounded: README + a single top-level tree JSON. We do NOT
# recurse into subdirectories or crawl the whole repository.

_GH_HOSTS = frozenset({"github.com", "www.github.com", "raw.githubusercontent.com"})


def _is_github_url(url: str) -> bool:
    """True for github.com / www.github.com / raw.githubusercontent.com URLs."""
    return urlparse(url).netloc.lower() in _GH_HOSTS


def _parse_github_repo_url(url: str) -> tuple[str, str, str | None] | None:
    """Parse a github.com repo URL.

    Accepts:
      - https://github.com/<owner>/<repo>
      - https://github.com/<owner>/<repo>/
      - https://github.com/<owner>/<repo>/tree/<ref>

    Returns (owner, repo, ref_or_None) or None for non-matching URLs (including
    /blob/... URLs, which are file views, not repo roots).
    """
    if not _is_github_url(url):
        return None
    parsed = urlparse(url)
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 2:
        return None
    owner, repo = parts[0], parts[1]
    if len(parts) == 2:
        return owner, repo, None
    if len(parts) == 3 and parts[2] == "tree":
        # /owner/repo/tree → treat as root (no ref branch).
        return owner, repo, None
    if len(parts) >= 4 and parts[2] == "tree":
        return owner, repo, parts[3]
    # /blob/... or anything else is not a repo root.
    return None


def _parse_github_blob_url(url: str) -> tuple[str, str, str, str] | None:
    """Parse a github.com blob URL: /<owner>/<repo>/blob/<ref>/<path...>.

    Returns (owner, repo, ref, path) or None if the URL doesn't match.
    """
    if not _is_github_url(url):
        return None
    parsed = urlparse(url)
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 4 or parts[2] != "blob":
        return None
    owner, repo, _blob, ref = parts[0], parts[1], parts[2], parts[3]
    path = "/".join(parts[4:])
    if not path:
        return None
    return owner, repo, ref, path


def _parse_github_raw_url(url: str) -> tuple[str, str, str, str] | None:
    """Parse a raw.githubusercontent.com URL: /<owner>/<repo>/<ref>/<path...>.

    Returns (owner, repo, ref, path) or None if the URL doesn't match.
    """
    if not _is_github_url(url):
        return None
    parsed = urlparse(url)
    if parsed.netloc.lower() != "raw.githubusercontent.com":
        return None
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) < 3:
        return None
    owner, repo, ref = parts[0], parts[1], parts[2]
    path = "/".join(parts[3:])
    if not path:
        return None
    return owner, repo, ref, path


def _format_size(size: int) -> str:
    """Format a file size compactly: bytes as `B`, kilobytes+ as `kB`."""
    if size >= 1024:
        return f"{size / 1024:.1f}kB"
    return f"{size}B"


def _format_tree(items: list[dict]) -> str:
    """Render a top-level /contents/ JSON payload as a one-line summary."""
    rendered: list[str] = []
    for item in items:
        name = item.get("name", "?")
        kind = item.get("type", "file")
        if kind == "dir":
            rendered.append(f"{name}/ (dir)")
        else:
            size = int(item.get("size", 0) or 0)
            rendered.append(f"{name} ({_format_size(size)})")
    return "Top-level: " + ", ".join(rendered)


def _github_headers() -> dict[str, str] | None:
    """Build the optional Authorization header dict for GitHub calls."""
    if GITHUB_TOKEN:
        return {"Authorization": f"Bearer {GITHUB_TOKEN}"}
    return None


async def _github_json(
    client: httpx.AsyncClient,
    url: str,
) -> tuple[Any | None, str | None, int]:
    """Fetch a bounded GitHub API JSON response without text truncation."""
    try:
        resp = await client.get(
            url,
            headers=_github_headers(),
            timeout=LINK_READER_TIMEOUT_SECONDS,
            follow_redirects=True,
        )
        content = await resp.aread()
        bytes_read = len(content)
        if bytes_read > LINK_READER_MAX_BYTES_PER_SOURCE:
            return None, "response too large", bytes_read
        resp.raise_for_status()
        return resp.json(), None, bytes_read
    except httpx.HTTPStatusError as exc:
        return None, f"http {exc.response.status_code}", len(exc.response.content)
    except Exception as exc:
        return None, str(exc), 0


async def _github_repo(
    client: httpx.AsyncClient,
    owner: str,
    repo: str,
    ref: str | None,
) -> SourceResult:
    """Fetch README + top-level tree for a GitHub repo.

    The original URL is preserved on the result. Title is `owner/repo`. If
    neither README.md nor README.rst can be fetched, the result is still ok=True
    as long as the tree call succeeded — we just include the tree alone.
    """
    original_url = f"https://github.com/{owner}/{repo}"
    if ref is not None:
        # /tree/<ref> is a sub-path view; in v1 we ignore the ref for repo
        # roots and use HEAD, matching the plan ("Do not crawl the whole repo").
        original_url = f"https://github.com/{owner}/{repo}/tree/{ref}"

    head_ref = "HEAD"
    readme_text: str | None = None
    for filename in ("README.md", "README.rst"):
        raw_url = f"https://raw.githubusercontent.com/{owner}/{repo}/{head_ref}/{filename}"
        result = await fetch_url(client, raw_url, extra_headers=_github_headers())
        if result.ok and result.text:
            readme_text = result.text
            break

    # Tree JSON: /repos/<owner>/<repo>/contents/?ref=HEAD
    tree_url = f"https://api.github.com/repos/{owner}/{repo}/contents/?ref={head_ref}"
    items, tree_error, tree_bytes = await _github_json(client, tree_url)
    if tree_error:
        # If we at least got a README, surface it with a heads-up. Otherwise
        # the API failure is the dominant error.
        if readme_text is not None:
            text = readme_text + "\n\n[Tree unavailable: " + tree_error + "]"
            return SourceResult(
                url=original_url,
                title=f"{owner}/{repo}",
                text=text,
                content_type="text/markdown",
                ok=True,
                failure_reason=None,
                bytes_read=tree_bytes,
            )
        return SourceResult(
            url=original_url,
            title=f"{owner}/{repo}",
            text="",
            content_type="application/json",
            ok=False,
            failure_reason=tree_error or "github api unavailable",
            bytes_read=tree_bytes,
        )

    if not isinstance(items, list):
        # Bad JSON from the API — degrade to README-only.
        log.warning("github tree JSON shape unexpected for %s/%s", owner, repo)
        if readme_text is not None:
            return SourceResult(
                url=original_url,
                title=f"{owner}/{repo}",
                text=readme_text,
                content_type="text/markdown",
                ok=True,
                failure_reason=None,
                bytes_read=tree_bytes,
            )
        return SourceResult(
            url=original_url,
            title=f"{owner}/{repo}",
            text="",
            content_type="application/json",
            ok=False,
            failure_reason="github tree JSON shape unexpected",
            bytes_read=tree_bytes,
        )

    tree_summary = _format_tree(items)
    if readme_text is not None:
        combined = readme_text + "\n\n" + tree_summary
    else:
        combined = tree_summary

    return SourceResult(
        url=original_url,
        title=f"{owner}/{repo}",
        text=combined,
        content_type="text/markdown",
        ok=True,
        failure_reason=None,
        bytes_read=tree_bytes,
    )


async def _github_blob(
    client: httpx.AsyncClient,
    owner: str,
    repo: str,
    ref: str,
    path: str,
) -> SourceResult:
    """Convert a blob URL to a raw URL and fetch the file.

    Title is `owner/repo/<path>`. The original blob URL is preserved on
    the result so callers can show the URL the user pasted.
    """
    original_url = f"https://github.com/{owner}/{repo}/blob/{ref}/{path}"
    raw_url = f"https://raw.githubusercontent.com/{owner}/{repo}/{ref}/{path}"
    result = await fetch_url(client, raw_url, extra_headers=_github_headers())
    # Preserve the original blob URL on the result, but keep the fetched text
    # and content-type from the raw response.
    return SourceResult(
        url=original_url,
        title=f"{owner}/{repo}/{path}",
        text=result.text,
        content_type=result.content_type,
        ok=result.ok,
        failure_reason=result.failure_reason,
        bytes_read=result.bytes_read,
    )


async def fetch_github(
    client: httpx.AsyncClient, url: str
) -> SourceResult | None:
    """Routing entry point for GitHub URLs.

    Returns a `SourceResult` for github.com / raw.githubusercontent.com URLs
    (including structured failure results for internal errors), or `None` if
    `url` is not a GitHub URL — in which case the caller falls through to the
    generic `fetch_url`.
    """
    if not _is_github_url(url):
        return None

    # Blob URL → raw content.
    blob = _parse_github_blob_url(url)
    if blob is not None:
        owner, repo, ref, path = blob
        return await _github_blob(client, owner, repo, ref, path)

    # Raw URL → fetch the URL itself directly, preserving the user-supplied
    # raw URL on the result. No special handling beyond auth (when set).
    raw = _parse_github_raw_url(url)
    if raw is not None:
        return await fetch_url(client, url, extra_headers=_github_headers())

    # Repo root → README + top-level tree.
    repo = _parse_github_repo_url(url)
    if repo is not None:
        owner, name, ref = repo
        return await _github_repo(client, owner, name, ref)

    # It's a github.com URL we don't recognize (e.g. issues/, pull/, etc.).
    # Return None so the caller falls through to the generic path.
    return None


# --- Fetch ---------------------------------------------------------------

async def fetch_url(
    client: httpx.AsyncClient,
    url: str,
    *,
    timeout: float = LINK_READER_TIMEOUT_SECONDS,
    max_bytes: int = LINK_READER_MAX_BYTES_PER_SOURCE,
    extra_headers: dict[str, str] | None = None,
) -> SourceResult:
    """Fetch `url` with a total timeout and a hard byte cap.

    Behavior:
    - Non-2xx response: ok=False, failure_reason="http <code>".
    - Content-Length header > max_bytes: abort before reading the body.
    - Streaming body exceeding max_bytes: abort mid-read.
    - Timeout / connect error: ok=False, failure_reason="fetch failed: <reason>".
    - On success: content_type from response headers, title from the first
      <title> tag (HTML only, best-effort), text via content-type-aware
      extraction (trafilatura for HTML, pypdf for PDF, bounded UTF-8 decode
      for text-like, failure_reason for unsupported binary).

    `extra_headers` is an optional dict of additional request headers (used
    by the GitHub handlers to attach an Authorization bearer when a token
    is configured).

    Security note: user-supplied targets are blocked when they point to
    localhost, private/reserved IP ranges, link-local metadata addresses,
    single-label internal hostnames, or DNS names resolving to blocked IPs.
    Redirect locations are validated before following them.
    """
    current_url = url
    headers = extra_headers or None
    try:
        for redirect_count in range(LINK_READER_MAX_REDIRECTS + 1):
            blocked = _url_block_reason(current_url)
            if blocked:
                return SourceResult(
                    url=current_url,
                    title=None,
                    text="",
                    content_type="",
                    ok=False,
                    failure_reason=blocked,
                    bytes_read=0,
                )

            async with client.stream(
                "GET", current_url, timeout=timeout, follow_redirects=False, headers=headers
            ) as resp:
                if 300 <= resp.status_code < 400 and resp.headers.get("location"):
                    if redirect_count >= LINK_READER_MAX_REDIRECTS:
                        return SourceResult(
                            url=current_url,
                            title=None,
                            text="",
                            content_type=resp.headers.get("content-type", ""),
                            ok=False,
                            failure_reason="too many redirects",
                            bytes_read=0,
                        )
                    current_url = urljoin(str(resp.url), resp.headers["location"])
                    continue

                if resp.status_code >= 400:
                    return SourceResult(
                        url=current_url,
                        title=None,
                        text="",
                        content_type=resp.headers.get("content-type", ""),
                        ok=False,
                        failure_reason=f"http {resp.status_code}",
                        bytes_read=0,
                    )

                content_type = resp.headers.get("content-type", "")

                cl = resp.headers.get("content-length")
                if cl:
                    try:
                        declared = int(cl)
                    except ValueError:
                        declared = 0
                    if declared > max_bytes:
                        return SourceResult(
                            url=current_url,
                            title=None,
                            text="",
                            content_type=content_type,
                            ok=False,
                            failure_reason=f"too large: {declared} bytes",
                            bytes_read=0,
                        )

                chunks: list[bytes] = []
                total = 0
                async for chunk in resp.aiter_bytes():
                    total += len(chunk)
                    if total > max_bytes:
                        return SourceResult(
                            url=current_url,
                            title=None,
                            text="",
                            content_type=content_type,
                            ok=False,
                            failure_reason=f"too large: >{max_bytes} bytes",
                            bytes_read=total,
                        )
                    chunks.append(chunk)
                body = b"".join(chunks)
                break
        else:
            return SourceResult(
                url=current_url,
                title=None,
                text="",
                content_type="",
                ok=False,
                failure_reason="too many redirects",
                bytes_read=0,
            )
    except (httpx.TimeoutException, httpx.HTTPError) as exc:
        return SourceResult(
            url=current_url,
            title=None,
            text="",
            content_type="",
            ok=False,
            failure_reason=f"fetch failed: {exc}",
            bytes_read=0,
        )

    title = _extract_title(body) if "html" in content_type.lower() else None
    extracted, failure_reason = _extract_for_content_type(content_type, body)

    if failure_reason is not None:
        return SourceResult(
            url=url,
            title=title,
            text="",
            content_type=content_type,
            ok=False,
            failure_reason=failure_reason,
            bytes_read=len(body),
        )

    # Dispatcher returned text (possibly empty) but no failure.
    text = extracted if extracted is not None else ""
    # Final safety cap: even text-like decodes shouldn't grow unbounded.
    if len(text) > LINK_READER_MAX_CHARS_PER_SOURCE:
        text = text[:LINK_READER_MAX_CHARS_PER_SOURCE] + _TRUNCATION_MARKER

    return SourceResult(
        url=current_url,
        title=title,
        text=text,
        content_type=content_type,
        ok=True,
        failure_reason=None,
        bytes_read=len(body),
    )


# --- SearXNG fallback search (Task 5) --------------------------------------

_SEARXNG_SNIPPET_HEADER = (
    "[SearXNG fallback snippets — not the full page content; "
    "may be stale or off-topic. Treat with skepticism.]"
)


def _format_searxng_snippets(url: str, results: list[dict[str, str]]) -> str:
    """Render SearXNG result dicts as a labeled snippet block.

    The header makes it clear to the downstream model that this is fallback
    metadata, not fetched page body.
    """
    blocks: list[str] = [_SEARXNG_SNIPPET_HEADER, f"Search target URL: {url}"]
    for i, item in enumerate(results, start=1):
        title = item.get("title", "").strip() or "(no title)"
        result_url = item.get("url", "").strip() or "(no url)"
        content = item.get("content", "").strip() or "(no snippet)"
        blocks.append(
            f"\n--- Result {i} ---\n"
            f"Title: {title}\n"
            f"URL: {result_url}\n"
            f"Snippet: {content}"
        )
    return "\n".join(blocks)


async def searxng_search(
    client: httpx.AsyncClient,
    query: str,
    *,
    max_results: int = LINK_READER_SEARXNG_MAX_RESULTS,
) -> list[dict[str, str]]:
    """Query SearXNG's JSON endpoint and return up to `max_results` hits.

    Each hit is a dict with `title`, `url`, and `content` keys (the schema of
    SearXNG's JSON format endpoint). Returns an empty list on any error or
    empty payload — this function never raises, so callers can treat fallback
    as best-effort.
    """
    if not SEARXNG_BASE_URL or not query or max_results <= 0:
        return []
    try:
        resp = await client.get(
            f"{SEARXNG_BASE_URL}/search",
            params={"q": query, "format": "json"},
            timeout=SEARXNG_TIMEOUT_SECONDS,
        )
    except (httpx.TimeoutException, httpx.HTTPError) as exc:
        log.warning("searxng request failed for query %r: %s", query, exc)
        return []
    if resp.status_code >= 400:
        log.warning(
            "searxng returned http %d for query %r", resp.status_code, query
        )
        return []
    try:
        payload = resp.json()
    except (ValueError, TypeError) as exc:
        log.warning("searxng response JSON decode failed: %s", exc)
        return []
    results = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(results, list):
        return []
    out: list[dict[str, str]] = []
    for item in results[:max_results]:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title", "") or "").strip()
        result_url = str(item.get("url", "") or "").strip()
        content = str(item.get("content", "") or "").strip()
        # Drop hits with no snippet AND no title — they're noise.
        if not content and not title:
            continue
        out.append({"title": title, "url": result_url, "content": content})
    return out


async def fetch_with_fallback(
    client: httpx.AsyncClient, url: str
) -> SourceResult:
    """Direct fetch with a SearXNG fallback for non-GitHub URLs.

    Behavior:
    - Calls `fetch_url` first.
    - If that succeeds (ok=True), returns the direct result unchanged.
    - If it fails AND `LINK_READER_FALLBACK_SEARCH_ENABLED` is True AND the
      URL is not a GitHub URL, queries SearXNG for the URL itself and, if
      results come back, returns an ok=True SourceResult whose text is a
      clearly-labeled snippet block.
    - Otherwise (fallback disabled, GitHub URL, or SearXNG empty/errored),
      returns the original failure unchanged.
    """
    direct = await fetch_url(client, url)
    if direct.ok:
        return direct
    if direct.failure_reason and direct.failure_reason.startswith("blocked URL:"):
        return direct
    if not LINK_READER_FALLBACK_SEARCH_ENABLED:
        return direct
    if _is_github_url(url):
        return direct
    snippets = await searxng_search(client, url)
    if not snippets:
        return direct
    return SourceResult(
        url=url,
        title=f"Search snippets for {url}",
        text=_format_searxng_snippets(url, snippets),
        content_type="application/x-searxng-snippets",
        ok=True,
        failure_reason=None,
        bytes_read=0,
    )


async def fetch_sources(
    client: httpx.AsyncClient,
    text: str,
) -> list[SourceResult]:
    """Extract URLs from `text` and fetch them concurrently.

    If the module is disabled (`LINK_READER_ENABLED=False`) or no URLs are
    found, returns an empty list. Otherwise returns one SourceResult per URL,
    capped by `LINK_READER_MAX_URLS`.

    Each URL is first routed through `fetch_github`. If that returns None
    (i.e. the URL isn't a GitHub URL), the request falls through to
    `fetch_with_fallback`, which tries a direct fetch first and consults
    SearXNG as a labeled-snippet fallback when the direct fetch fails.
    """
    if not LINK_READER_ENABLED:
        return []

    urls = extract_urls(text, LINK_READER_MAX_URLS)
    if not urls:
        return []

    async def _fetch_one(url: str) -> SourceResult:
        try:
            gh = await fetch_github(client, url)
            if gh is not None:
                return gh
            return await fetch_with_fallback(client, url)
        except Exception as exc:  # last-resort safety net
            log.warning("fetch crashed for %s: %s", url, exc)
            return SourceResult(
                url=url,
                title=None,
                text="",
                content_type="",
                ok=False,
                failure_reason=f"fetch failed: {type(exc).__name__}",
                bytes_read=0,
            )

    # `return_exceptions=True` so one bad URL never breaks the whole batch.
    # Anything that escapes _fetch_one is converted into a structured failure.
    gathered = await asyncio.gather(
        *(_fetch_one(url) for url in urls),
        return_exceptions=True,
    )
    results: list[SourceResult] = []
    for url, item in zip(urls, gathered):
        if isinstance(item, BaseException):
            log.warning("fetch crashed for %s: %s", url, item)
            results.append(
                SourceResult(
                    url=url,
                    title=None,
                    text="",
                    content_type="",
                    ok=False,
                    failure_reason=f"fetch failed: {type(item).__name__}",
                    bytes_read=0,
                )
            )
        else:
            results.append(item)
    return results
