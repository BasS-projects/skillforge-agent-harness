# SkillForge Agent Harness CODEMAP

This map reflects the implemented `skillforge-chat-harness` milestone inside
the broader SkillForge Agent Harness vision. Graph-guided knowledge and
session-to-skill review workflows remain future work unless listed below.

## Runtime Flow

```text
OpenWebUI -> pipeline -> LiteLLM -> provider API
          -> SearXNG + Valkey for reliable web search
          -> OpenWebUI SQLite volume for users, chats, API keys, native skills

Optional Hermes-primary mode:
OpenWebUI -> pipeline -> external Hermes Agent API -> Hermes memory + skills + safe tools
          -> pipeline -> LiteLLM -> provider API (fallback assistant)

Optional Feynman research tools:
Feynman -> SearXNG -> cached search results

km-exporter -> OpenWebUI export API -> Obsidian vault
            -> optional OpenWebUI Knowledge upload
```

## Top-Level Files

| Path | Purpose |
|------|---------|
| `docker-compose.yml` | Defines `litellm`, `pipeline`, `openwebui`, `valkey`, `searxng`, `portal`, `feynman`, `km-exporter`, and `reranker`; mounts prompts, search configuration, and seed scripts into containers. |
| `docker-compose.hermes.yml` | Optional compose override that makes `hermes-agent` the default OpenWebUI model while keeping OpenWebUI routed through the pipeline. |
| `.env.example` | Environment contract for ports, Tailscale bind addresses, provider keys, model aliases, auth, compaction, and KM exporter settings. |
| `README.md` | Project positioning and operator guide: current scope, quick start, auth, skills, services, and smoke checks. |
| `litellm/config.yaml` | LiteLLM aliases: `assistant`, `classifier`, `verifier`, all backed by env-selected provider models. |
| `pyproject.toml` | Test configuration for `km-exporter/tests`. |
| `tailscale/serve.sh` | Optional Tailscale container boot wrapper; starts Tailscale and serves portal, OpenWebUI, and SearXNG on the tailnet. |

## Pipeline

| Path | Purpose |
|------|---------|
| `pipeline/app.py` | FastAPI OpenAI-compatible service. Exposes `/v1/models` with `hermes-agent` and `assistant`, and `/v1/chat/completions`. Handles auth, link reading, skill selection, pipeline-owned search/RAG orchestration, classifier fallback, verifier tags, token estimates, compaction, and Hermes forwarding. |
| `pipeline/search_rag.py` | Pipeline-owned search orchestration, bounded query cache, concurrent-request de-duplication, candidate normalization, heuristic pre-rank, deep-fetch orchestration, and optional reranking. |
| `pipeline/Dockerfile` | Builds the pipeline service image with `uvicorn`. |
| `pipeline/requirements.txt` | Runtime Python dependencies for the pipeline. |

Pipeline skill resolution order:

1. Leading text prefixes like `@architect @skeptical-research ...`.
2. Native OpenWebUI skill markers: `PIPELINE_SKILL_ID: <skill>`.
3. Classifier model returns one to three labels.

Native skill injected prompts are stripped before the LiteLLM call; the canonical prompt pack is loaded from `prompts/skills/*.md`.

## Prompts

| Path | Purpose |
|------|---------|
| `prompts/assistant-system.md` | Base assistant system prompt. |
| `prompts/verifier.md` | Verifier prompt used after assistant responses and for compaction summaries. |
| `prompts/skills/*.md` | Canonical skill prompt packs. These are the source of truth for native OpenWebUI skill seeding and pipeline composition. |

Current skill ids and OpenWebUI origin tags:

```text
general: imported
skeptical-research: admin-written
deep-research: imported
research-ops: imported
architect: imported
architect-patterns: imported
product-design: imported
article-writing: imported
caveman: imported
content-engine: imported
```

Future Hermes/AI-authored admin skills should use `ai-admin-written`. When adding a repo-sourced skill, assume `imported` but ask the user to confirm the origin if it is not obvious.

## OpenWebUI Integration

| Path | Purpose |
|------|---------|
| `openwebui/seed.sh` | Startup script run before OpenWebUI starts. Seeds user/API key, removes legacy pipe functions, then seeds native skills. |
| `openwebui/seed_user.py` | Creates or reuses the admin user, leaves existing password untouched, refreshes one API key row, and seeds the web-search UI default. |
| `openwebui/print_jwt.py` | Prints a raw JWT for Conduit/mobile Token login. Output intentionally does not include `Bearer `. |
| `openwebui/cleanup_functions.py` | Deletes the legacy skill pipe function rows so they do not appear as extra models. |
| `openwebui/seed_skills.py` | Clones `prompts/skills/*.md` into OpenWebUI's native `skill` table with `PIPELINE_SKILL_ID` markers. |

Important behavior:

- OpenWebUI native skills work in the OpenWebUI web UI.
- Conduit does not render OpenWebUI native skills because it uses OpenWebUI as an OpenAI-compatible chat server.
- In Conduit, use text prefixes such as `@architect @skeptical-research ...`.
- Do not restore `openwebui/functions/*.py` pipe functions unless you intentionally want skills to appear as models again.
- Hermes-primary mode uses OpenWebUI's OpenAI-compatible connection list, not OpenWebUI pipe functions.
- Keep the Hermes OpenWebUI profile at `HERMES_HOME=/Users/you/.hermes/profiles/openwebui` and disable terminal/file/system-control toolsets for normal chat-learning use.
- `OPENWEBUI_DEFAULT_WEB_SEARCH=always` seeds `settings.webSearch=always`.
- `DEFAULT_MODEL_METADATA.defaultFeatureIds=["web_search"]` is what turns the visible chat web-search toggle on by default for selected models.

## Hermes Primary Mode

| Path | Purpose |
|------|---------|
| `docs/hermes-primary-agent.md` | Runbook for using Hermes as the primary learning-chat agent with pipeline rollback. |
| `docker-compose.hermes.yml` | Override for `OPENAI_API_BASE_URLS`, `OPENAI_API_KEYS`, `DEFAULT_MODELS`, and `DEFAULT_PINNED_MODELS`. |

Start with:

```bash
docker compose -f docker-compose.yml -f docker-compose.hermes.yml up -d portal litellm searxng pipeline openwebui
```

Expected model surface in Hermes-primary mode:

```text
models: hermes-agent and assistant
default model: hermes-agent
function rows: 0
skill rows: 10
```

## Portal

| Path | Purpose |
|------|---------|
| `portal/index.html` | Static launcher shell. |
| `portal/app.js` | Loads `portal/services.json`, resolves `{host}`, renders service cards. |
| `portal/services.json` | User-facing links for OpenWebUI and SearXNG. |
| `portal/styles.css` | Static launcher styling. |

## Reranker

| Path | Purpose |
|------|---------|
| `reranker/app.py` | Optional reranker sidecar service using a cross-encoder model to score relevance. |
| `reranker/Dockerfile` | Builds the reranker service image. |

## KM Exporter

| Path | Purpose |
|------|---------|
| `km-exporter/km_exporter/config.py` | Reads exporter settings from env. |
| `km-exporter/km_exporter/runner.py` | Main loop: export chats, extract candidates, write notes, optional Knowledge upload. |
| `km-exporter/km_exporter/openwebui.py` | OpenWebUI API client for chat export, file upload, and Knowledge attachment. |
| `km-exporter/km_exporter/extractor.py` | Extracts durable note candidates from OpenWebUI chat export data. |
| `km-exporter/km_exporter/writer.py` | Writes markdown notes, state, and manifest records. |
| `km-exporter/tests/` | Exporter tests and fixtures. |

## Current Verification Commands

```bash
python3 -m py_compile pipeline/app.py pipeline/link_reader.py pipeline/search_rag.py openwebui/cleanup_functions.py openwebui/print_jwt.py openwebui/seed_skills.py openwebui/seed_user.py
uv run --project pipeline pytest pipeline/tests
uv run --with pytest --with requests pytest km-exporter/tests
docker compose ps
```

OpenWebUI expected DB/API surface:

```text
function rows: 0
skill rows: 10
models: assistant plus any manually created admin models
```

Hermes-primary checks:

```bash
curl http://127.0.0.1:8642/health
curl http://127.0.0.1:8642/v1/models
docker compose -f docker-compose.yml -f docker-compose.hermes.yml config
```
