# CODEMAP

This map reflects the current stack after the pipeline/native-skill change.

## Runtime Flow

```text
OpenWebUI -> pipeline -> LiteLLM -> provider API
          -> SearXNG for web search
          -> OpenWebUI SQLite volume for users, chats, API keys, native skills

km-exporter -> OpenWebUI export API -> Obsidian vault
            -> optional OpenWebUI Knowledge upload
```

## Top-Level Files

| Path | Purpose |
|------|---------|
| `docker-compose.yml` | Defines `litellm`, `pipeline`, `openwebui`, `searxng`, `portal`, and `km-exporter`; mounts prompts and seed scripts into containers. |
| `.env.example` | Environment contract for ports, Tailscale bind addresses, provider keys, model aliases, auth, compaction, and KM exporter settings. |
| `README.md` | Operator guide: quick start, auth, Conduit limitations, skills, services, smoke checks. |
| `litellm/config.yaml` | LiteLLM aliases: `assistant`, `classifier`, `verifier`, all backed by env-selected provider models. |
| `pyproject.toml` | Test configuration for `km-exporter/tests`. |

## Pipeline

| Path | Purpose |
|------|---------|
| `pipeline/app.py` | FastAPI OpenAI-compatible service. Exposes only `/v1/models` with `assistant` and `/v1/chat/completions`. Handles auth, skill selection, classifier fallback, verifier tags, token estimates, and compaction. |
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

Current skill ids:

```text
general
skeptical-research
deep-research
research-ops
architect
architect-patterns
product-design
article-writing
caveman
content-engine
```

## OpenWebUI Integration

| Path | Purpose |
|------|---------|
| `openwebui/seed.sh` | Startup script run before OpenWebUI starts. Seeds user/API key, removes legacy pipe functions, then seeds native skills. |
| `openwebui/seed_user.py` | Creates or reuses the admin user, leaves existing password untouched, and refreshes one API key row. |
| `openwebui/print_jwt.py` | Prints a raw JWT for Conduit/mobile Token login. Output intentionally does not include `Bearer `. |
| `openwebui/cleanup_functions.py` | Deletes the legacy skill pipe function rows so they do not appear as extra models. |
| `openwebui/seed_skills.py` | Clones `prompts/skills/*.md` into OpenWebUI's native `skill` table with `PIPELINE_SKILL_ID` markers. |

Important behavior:

- OpenWebUI native skills work in the OpenWebUI web UI.
- Conduit does not render OpenWebUI native skills because it uses OpenWebUI as an OpenAI-compatible chat server.
- In Conduit, use text prefixes such as `@architect @skeptical-research ...`.
- Do not restore `openwebui/functions/*.py` pipe functions unless you intentionally want skills to appear as models again.

## Portal

| Path | Purpose |
|------|---------|
| `portal/index.html` | Static launcher shell. |
| `portal/app.js` | Loads `portal/services.json`, resolves `{host}`, renders service cards. |
| `portal/services.json` | User-facing links for OpenWebUI and SearXNG. |
| `portal/styles.css` | Static launcher styling. |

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
python3 -m py_compile pipeline/app.py openwebui/cleanup_functions.py openwebui/print_jwt.py openwebui/seed_skills.py openwebui/seed_user.py
uv run --with pytest --with requests pytest km-exporter/tests
docker compose ps
```

OpenWebUI expected DB/API surface:

```text
function rows: 0
skill rows: 10
models: assistant plus any manually created admin models
```
