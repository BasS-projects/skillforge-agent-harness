# Feynman Free Deep Research Plan

## Status

Implemented and tests passing.

- Implemented structurally: `feynman/server.js`, `feynman/Dockerfile`, the `feynman` compose service, Feynman SearXNG web-search provider code, and pipeline delegation for `@deep-research` when `FEYNMAN_API_BASE` is set.
- Validation status: Passing for the changed SearXNG provider surface as of 2026-06-23. In `feynman-src`, `npm run typecheck` passes and `node --import tsx --test --test-concurrency=1 tests/searxng.test.ts` passes 3 tests. The broader `npm test -- --test-name-pattern searxng` command still reports unrelated existing failures outside `tests/searxng.test.ts`, so do not use it as the proof for this change.
- This plan is marked as code-complete. A sidecar deep-research run should be verified manually after a docker rebuild.

## Summary

Use Feynman as a research backend for the local OpenWebUI stack, with repo-local SearXNG for web search. Do not use alphaXiv, Exa, Perplexity, Gemini, Modal, or RunPod.

The target path is:

```text
OpenWebUI -> pipeline -> Feynman research backend -> LiteLLM/local model
                                      |
                                      +-> SearXNG for web search
```

## Prerequisites

- LiteLLM remains the model gateway.
  - Host URL: `http://127.0.0.1:4000/v1`
  - Docker URL: `http://litellm:4000/v1`

- SearXNG remains the free web search backend.
  - Host URL: `http://127.0.0.1:18084/search`
  - Docker URL: `http://searxng:8080/search`
  - JSON output must stay enabled in `searxng/settings.yml`.

- No external research account is required.
  - Do not run `feynman alpha login`.
  - Paper/source discovery should use SearXNG web search and direct public URLs only.

- Hugging Face token is optional.
  - Public metadata and small public files can work without a token.
  - Use `HF_TOKEN` or `HUGGINGFACE_HUB_TOKEN` only for gated/private repos or rate-limit relief.

- Not required:
  - alphaXiv account/login
  - `EXA_API_KEY`
  - `PERPLEXITY_API_KEY`
  - `GEMINI_API_KEY`
  - `MODAL_TOKEN_ID`
  - `MODAL_TOKEN_SECRET`
  - `RUNPOD_API_KEY`

## Key Changes

- Add `searxng` as a Feynman/Pi web-access provider.
  - Accept `provider/searchProvider: "searxng"`.
  - Read `searxngUrl` from Feynman web-search config.
  - Call SearXNG JSON endpoint.
  - Map SearXNG results into Feynman's normal `web_search` result shape.
  - Prefer SearXNG in `auto` mode before any paid/API search providers.

- Configure Feynman for the free local path.
  - Set provider to `searxng`.
  - Set `workflow: "none"` for non-interactive backend use.
  - Disable Gemini browser fallback.
  - Leave paid provider keys unset.

- Integrate with the existing repo.
  - Keep current OpenWebUI `@deep-research` skill routing.
  - Delegate explicit deep research requests to Feynman when available.
  - Keep the existing prompt-only deep-research path as fallback.

## Test Plan

- Verify SearXNG JSON search works for English and Thai queries.
- Verify Feynman doctor/status shows:
  - model configured through LiteLLM
  - web search provider set to SearXNG
- Run one deep research query and confirm source URLs appear.
- Run one paper/literature query and confirm public source URLs appear through SearXNG.
- Confirm no alphaXiv account/login is needed.
- Confirm no Exa, Perplexity, Gemini, Modal, or RunPod credentials are needed.

## Assumptions

- Feynman runs as a sidecar/backend rather than being embedded directly in the Python pipeline process.
- Existing LiteLLM remains the model provider.
- Existing SearXNG remains the only web search provider.
- Hugging Face auth remains optional.
