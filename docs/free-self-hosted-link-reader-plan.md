# Free Self-Hosted Link Reader Plan

## Status

Implemented and verified in the pipeline.

- Source of truth: `docs/link-reader.md`, `pipeline/link_reader.py`, and the `link_reader.fetch_sources` call in `pipeline/app.py`.
- Verified: `uv run --project pipeline pytest pipeline/tests/test_link_reader.py pipeline/tests/test_app_integration.py pipeline/tests/test_search_rag.py` passed with 108 tests on 2026-06-22.
- Remaining items here are Phase 2 options only, not v1 blockers.

## Summary

Build a "paste a link and read it" path inside the `pipeline` service using free, self-hostable components:

- SearXNG for search fallback, already present in this stack.
- `httpx` for direct URL fetching, already present in the pipeline.
- Trafilatura for HTML-to-text extraction.
- GitHub public API and raw URLs for public repo and file reading.
- pypdf for PDF text extraction.

Do not add hosted APIs as required dependencies in v1. Jina Reader, Firecrawl Cloud, Exa, Perplexity, or Gemini can stay as optional future fallbacks, but the first version should work without paid services or external hosted quotas.

## Current State

The stack has OpenWebUI web search through SearXNG, plus a pipeline-owned link reader for direct URLs pasted into chat. OpenWebUI web search remains optimized for snippets:

- `ENABLE_WEB_SEARCH=True`
- `WEB_SEARCH_ENGINE=searxng`
- `BYPASS_WEB_SEARCH_WEB_LOADER=True`
- `BYPASS_WEB_SEARCH_EMBEDDING_AND_RETRIEVAL=True`

Direct URL reading is now handled inside the pipeline before the assistant call. If a user pastes a GitHub repo, PDF, static HTML/docs page, or text-like URL, the pipeline fetches bounded content, extracts readable text, and injects it as untrusted user-role reference material. Direct-fetch failures fall back to SearXNG snippets when safe.

## Key Changes

Add a retrieval layer inside `pipeline` before the assistant call:

- Detect URLs in the latest user message.
- Fetch content directly with bounded timeouts and byte limits.
- Extract readable text from supported content types.
- Inject extracted source context into the assistant prompt.
- Preserve the current single user-facing OpenWebUI model: `assistant`.
- Fall back to SearXNG snippets when direct fetch fails.

Supported v1 handlers:

- Static HTML/docs/blog/article pages through `httpx` + Trafilatura.
- GitHub repo root URLs by reading README plus a bounded top-level tree summary.
- GitHub blob URLs by converting to raw content and reading the selected file.
- GitHub raw URLs as plain text.
- PDFs through pypdf.
- Plain text, Markdown, JSON, and code files through direct bounded text extraction.

## Configuration

Add environment variables with conservative defaults:

```env
LINK_READER_ENABLED=True
LINK_READER_MAX_URLS=3
LINK_READER_MAX_BYTES_PER_SOURCE=1048576
LINK_READER_MAX_CHARS_PER_SOURCE=12000
LINK_READER_TIMEOUT_SECONDS=15
GITHUB_TOKEN=
```

`GITHUB_TOKEN` is optional. Without it, public GitHub API access still works but is rate-limited more aggressively. With it, public API rate limits are much higher and private repos can be supported later if intentionally enabled.

## Implementation Tasks

1. Add a small retrieval module to `pipeline`
   - Detect URLs from text.
   - Normalize and dedupe URLs.
   - Fetch with `httpx` using timeout, redirect, and size limits.
   - Return structured source results: URL, title if available, extracted text, and failure reason.

2. Add extractors
   - HTML: Trafilatura.
   - PDF: pypdf.
   - Text-like content: bounded UTF-8 decode with replacement.
   - Unsupported binary content: return a clear failure reason.

3. Add GitHub handlers
   - Repo root: fetch README and top-level tree metadata.
   - Blob URL: convert to raw URL and fetch the file.
   - Raw URL: fetch directly.
   - Keep repo reads bounded; do not crawl whole repositories in v1.

4. Wire retrieval into chat flow
   - Run after compaction and skill routing.
   - Inject source context as an untrusted user-role reference message before calling the assistant.
   - Keep verifier behavior unchanged.
   - Keep the OpenWebUI model surface unchanged.

5. Add fallback search
   - If direct URL fetch fails, query SearXNG JSON.
   - Inject search snippets with an explicit label that they are snippets, not fetched page body.
   - Do not change the existing OpenWebUI web search settings in v1.

6. Update documentation
   - Document link reader behavior, supported sources, limits, and env vars.
   - Document known limits: login-required pages, CAPTCHA/Cloudflare blocks, JS-heavy pages, private repos without token, and scanned PDFs.

## Test Plan

Unit tests:

- URL detection handles one URL, multiple URLs, duplicate URLs, and no URLs.
- HTML extraction removes script/style/nav-heavy noise.
- GitHub repo root reads README plus bounded tree summary.
- GitHub blob URL maps to raw content.
- PDF extraction returns bounded text.
- Failed fetch returns structured failure without breaking chat.

Integration tests:

- `/v1/chat/completions` with `https://github.com/companion-inc/feynman`.
- `/v1/chat/completions` with a static docs/article URL.
- `/v1/chat/completions` with a sample PDF URL or mocked PDF response.
- `/v1/chat/completions` with no URL still behaves as before.

Manual verification:

- Start the stack.
- Paste a GitHub repo URL in OpenWebUI.
- Confirm the answer uses README/tree context and names the source.
- Paste a normal article/docs URL.
- Confirm the answer uses fetched page content.
- Paste an unsupported or blocked URL.
- Confirm the assistant says what could not be read instead of pretending.

## Assumptions

- v1 is self-hosted/free only.
- Public web and public GitHub are the primary targets.
- Private GitHub support is optional and should require `GITHUB_TOKEN`.
- JS-heavy pages, login-required pages, CAPTCHA/Cloudflare-blocked pages, YouTube/social extraction, and scanned PDFs are out of scope for v1.
- The goal is useful source grounding, not full website or full repository crawling.

## Phase 2 Options

Add only if v1 proves insufficient:

- Crawl4AI as a local crawler/extractor for harder pages.
- Playwright for JS-rendered pages.
- Optional hosted fallbacks such as Jina Reader or Firecrawl Cloud behind explicit env flags.
- Per-source citations in the assistant response metadata.
- Cache fetched source text by URL and content hash.
