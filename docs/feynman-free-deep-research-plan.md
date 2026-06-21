# Feynman Free Deep Research Plan

## Summary

Use Feynman as a research backend for the local OpenWebUI stack, with alphaXiv for paper research and repo-local SearXNG for web search. Do not use Exa, Perplexity, Gemini, Modal, or RunPod.

The target path is:

```text
OpenWebUI -> pipeline -> Feynman research backend -> LiteLLM/local model
                                      |
                                      +-> SearXNG for web search
                                      +-> alphaXiv for paper/source research
```

## Prerequisites

- LiteLLM remains the model gateway.
  - Host URL: `http://127.0.0.1:4000/v1`
  - Docker URL: `http://litellm:4000/v1`

- SearXNG remains the free web search backend.
  - Host URL: `http://127.0.0.1:18084/search`
  - Docker URL: `http://searxng:8080/search`
  - JSON output must stay enabled in `searxng/settings.yml`.

- alphaXiv is the only required external account/auth setup.
  - Run `feynman alpha login`.
  - Needs network access to alphaXiv, arXiv, GitHub, and cited source URLs.

- Hugging Face token is optional.
  - Public metadata and small public files can work without a token.
  - Use `HF_TOKEN` or `HUGGINGFACE_HUB_TOKEN` only for gated/private repos or rate-limit relief.

- Not required:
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
  - alphaXiv configured
  - web search provider set to SearXNG
- Run one deep research query and confirm source URLs appear.
- Run one paper/literature query and confirm alphaXiv tools work.
- Confirm no Exa, Perplexity, Gemini, Modal, or RunPod credentials are needed.

## Assumptions

- Feynman runs as a sidecar/backend rather than being embedded directly in the Python pipeline process.
- Existing LiteLLM remains the model provider.
- Existing SearXNG remains the only web search provider.
- alphaXiv login is acceptable as the only required external account setup.
- Hugging Face auth remains optional.
