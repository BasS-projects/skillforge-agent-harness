# Search/RAG + Reranker — Implementation Plan (Completed)

## Status

**Completed** — all phases A–F landed and validated on 2026-06-23.

- Commit: `eef7c9e` — search/RAG tests, reranker contract fixes, and docs.
- Tests: `uv run --project pipeline pytest pipeline/tests/` → **150 passed**.
- Design of record: `docs/search-rag-reranker-plan.md`.

## What Was Delivered

| Phase | Scope | Result |
|-------|--------|--------|
| A | Reranker `RERANKER_TOP_N` / `SEARCH_RAG_KEEP_K` contract, direct-URL `keep_k` comment, freshness-regex note | Done in `pipeline/search_rag.py` |
| B | Reranker unit tests (off, reorder, timeout, invalid, bounded payload, fallback) | `pipeline/tests/test_search_rag.py` |
| C | Search decision, SearXNG parsing, heuristic ranking tests | `pipeline/tests/test_search_rag.py` |
| D | Verifier source-rule tests (mocked) | `pipeline/tests/test_verifier.py` |
| E | Mocked end-to-end `retrieve_for_message` paths | `pipeline/tests/test_e2e_search_rag.py` |
| F | README, CODEMAP, design-doc status, config alignment | Done |

## Reranker Contract (final)

- `RERANKER_TOP_N` — how many documents the reranker scores and returns.
- `SEARCH_RAG_KEEP_K` — final source count applied in `retrieve_for_message` for both heuristic and reranked paths.
- Direct URL results are **additive**: `keep_k = SEARCH_RAG_KEEP_K + len(direct_url_results)`.
- `RERANKER_KEEP_K` was removed; do not reintroduce it.

## Known Non-Blocking Gaps (v1 acceptable)

These were noted during review but are not required for v1 closure:

- No full `app.py` `/v1/chat/completions` integration test (module-level E2E covers `retrieve_for_message`).
- Verifier test for "current-fact claim without citation" is not a dedicated case (covered indirectly by prompt rules 6–8).
- Freshness regex intentionally over-triggers on words like `model`, `current`, `update` (documented in code).

## Verification Command

```bash
uv run --project pipeline pytest pipeline/tests/
```

## Out Of Scope (unchanged)

Hosted search/readers, unbounded multi-hop research, whole-site/repo crawling, required GPU, and changes to the visible OpenWebUI model surface.
