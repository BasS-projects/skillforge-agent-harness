# Search/RAG + Reranker — Implementation Plan (Remaining Work)

**STATUS: COMPLETED** (All phases executed and validated on 2026-06-23)
## Purpose

`docs/search-rag-reranker-plan.md` is the design of record. The core flow is
already built (`pipeline/search_rag.py`, `pipeline/app.py` wiring, the
`reranker` sidecar, the `research` compose profile, `SEARCH_RAG_*` /
`RERANKER_*` env defaults, and the verifier source rules).

This document is the actionable plan for the work that is **not yet closed**:
test/validation coverage, a few code-consistency fixes, and the docs update.
It does not redefine the design — read the design doc for behavior intent.

Do not implement directly from this file in one pass. Land it phase by phase,
running the test suite after each phase.

## Baseline (already implemented — do not rebuild)

- `should_search`, `build_queries`, `search_searxng`, `heuristic_rank`,
  `deep_fetch`, `call_reranker`, `assemble_context`, `retrieve_for_message` in
  `pipeline/search_rag.py`.
- `app.py` orchestration: direct-URL link reader first, then
  `retrieve_for_message`, then fallback to `format_retrieved_sources`, then the
  `· search:<on/off> · sources:<n> · reranker:<status>` response tag.
- `reranker/app.py` cross-encoder sidecar exposing `POST /rerank` + `/health`.
- `docker-compose.yml` `reranker` service behind the `research` profile.
- `prompts/verifier.md` checks 6–8 (cited URLs from retrieved sources,
  freshness answers must use provided sources, conflict resolution).

## Gaps To Close

### A. Code-consistency fixes (small, do first)

These are minor mismatches found while reading the implemented code. Fix them
before writing tests so the tests assert the intended behavior, not the bug.

1. **Reranker keep/top-n confusion.** `call_reranker` sends `top_k =
   RERANKER_KEEP_K` and truncates to `RERANKER_KEEP_K`, while `RERANKER_TOP_N`
   is defined but unused, and the heuristic path keeps `SEARCH_RAG_KEEP_K`.
   Decide one contract:
   - Reranker scores all valid fetched sources, returns the top `RERANKER_TOP_N`.
   - Final selection in `retrieve_for_message` applies `SEARCH_RAG_KEEP_K`
     (plus direct-URL count) uniformly for both reranked and heuristic paths.
   - Either use `RERANKER_TOP_N` or delete it; do not leave a dead knob.
2. **`keep_k` for direct URLs.** Confirm `keep_k = SEARCH_RAG_KEEP_K +
   len(direct_url_results)` is intended (direct URLs are additive, not
   counted against the search budget). Add a comment stating the intent.
3. **`should_search` regex breadth.** The freshness regex matches very common
   words (`model`, `current`, `update`). Document this as intentional v1
   over-triggering, or tighten it. Whatever is chosen must be covered by a
   decision test (see C-1) so future edits are intentional.

Target file: `pipeline/search_rag.py`.

### B. Reranker tests

Target file: `pipeline/tests/test_search_rag.py`.

- `RERANKER_ENABLED=False` → `call_reranker` returns `None` and is never
  called over HTTP.
- Valid reranker response reorders sources by score and respects the keep
  contract from A-1.
- Reranker timeout (`httpx.TimeoutException`) → returns `None`,
  `retrieve_for_message` sets `reranker_status="fallback"`, chat still
  completes with heuristic order.
- Invalid reranker response (missing `results`, non-numeric `score`, wrong
  shape) → treated as failure → `fallback`.
- Reranker called with short text only (`title + snippet + first chunk`),
  never full bodies; assert payload `text` length is bounded.

### C. Search decision / parsing / ranking tests

Target file: `pipeline/tests/test_search_rag.py`.

1. Decision:
   - Research skill (`skeptical-research` / `deep-research` / `research-ops`)
     triggers search.
   - Freshness wording triggers search.
   - Plain chat does not.
   - `SEARCH_RAG_ENABLED=False` disables search but the direct-URL path in
     `app.py` still works (covered in E).
2. SearXNG parsing/normalization:
   - JSON results normalize into `SearchCandidate`.
   - Duplicate/canonicalized URLs deduped (UTM stripping, trailing slash).
   - Non-`http(s)` and binary/media URLs dropped.
   - `time_range` param sent when `SEARCH_RAG_TIME_RANGE` set, omitted when empty.
   - Malformed entries skipped, request does not crash.
   - `SEARCH_RAG_MAX_RESULTS` cap respected.
3. Ranking:
   - `github.com` / `huggingface.co` / `docs.*` / registries outrank generic.
   - Dated result wins on similar relevance.
   - SEO/aggregator domains de-prioritized.
   - Output truncated to `SEARCH_RAG_FETCH_TOP_N`.

### D. Verifier source-rule tests

Target file: `pipeline/tests/test_app_integration.py` (or a focused
`test_verifier.py` if cleaner).

- Freshness-sensitive answer with no retrieved sources → verifier fails.
- Current-fact claim without citation → fails.
- Cited URL absent from retrieved context → fails.
- Conflicting sources without resolution → fails.
- Mock the verifier model response; assert `render_verdict_tag` reflects the
  verdict. Do not call a live model.

### E. End-to-end integration tests (mocked HTTP)

Target file: `pipeline/tests/test_app_integration.py`.

Use `httpx.MockTransport` to stub SearXNG, fetched pages, reranker, assistant,
and verifier in one request:

- Mixed SearXNG results → normalize → rank → fetch (HTML/GitHub/PDF/text) →
  assemble → assistant receives the source context message **before** the user
  messages.
- Reranker-on path: sorted scores applied, tag shows `reranker:used`.
- Reranker-down path (`RERANKER_ENABLED=True`, sidecar 503/timeout): chat
  completes, tag shows `reranker:fallback`.
- All-fetch-fail path: falls back to snippet-only evidence, tag still
  `search:on` with `sources:>0`.
- Search-off path: tag shows `search:off · sources:0 · reranker:off`.
- Direct-URL + search merge: direct URL sources appear first in context.

### F. Docs update (last)

- Update `README.md` and `CODEMAP.md` to describe the pipeline-owned
  search/RAG flow and the optional `research` profile reranker.
- Flip the `## Status` block in `docs/search-rag-reranker-plan.md` once B–E
  pass, marking the test plan closed and listing final coverage counts.
- Note any deviation from the design (e.g. the A-1 keep contract) in the
  design doc so the two files stay consistent.

## Execution Order

1. Phase A — code-consistency fixes in `search_rag.py`.
2. Phase B — reranker unit tests.
3. Phase C — decision/parsing/ranking unit tests.
4. Phase D — verifier source-rule tests.
5. Phase E — mocked end-to-end integration tests.
6. Phase F — README/CODEMAP + status flip.

Run after each phase:

```bash
uv run --project pipeline pytest \
  pipeline/tests/test_link_reader.py \
  pipeline/tests/test_app_integration.py \
  pipeline/tests/test_search_rag.py
```

## Acceptance Criteria

- All phases A–E land with green tests; no reduction in the existing suite.
- Reranker failure modes (off / used / timeout / invalid) all proven to fall
  back without failing the chat request.
- One mocked request proves the full SearXNG → fetch → rerank → context →
  assistant → verifier path, including source-context ordering.
- No secrets, auth headers, or full source bodies appear in logs (assert log
  fields where practical).
- Design doc `## Status` reflects reality after Phase F.

## Out Of Scope

Everything the design doc lists as a v1 non-goal: hosted search/readers,
unbounded multi-hop research, whole-site/repo crawling, required GPU, and any
change to the visible OpenWebUI model surface. No new retrieval features here —
this plan only closes validation and consistency gaps.
