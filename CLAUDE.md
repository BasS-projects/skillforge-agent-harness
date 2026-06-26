# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

### Stack lifecycle

```bash
# Core stack (UI + pipeline + LiteLLM + Valkey + SearXNG)
docker compose up -d portal litellm valkey searxng openwebui

# Optional: Hermes-primary mode
docker compose -f docker-compose.yml -f docker-compose.hermes.yml up -d portal litellm searxng pipeline openwebui

# Optional: cross-encoder reranker (--profile research)
docker compose --profile research up -d reranker

# Refresh after code changes (uses layer cache — fast, not a full rebuild)
./refresh.sh                        # pipeline + km-exporter
./refresh.sh pipeline               # single service
./refresh.sh pipeline km-exporter feynman  # explicit list

# Get OpenWebUI token login JWT
docker compose exec openwebui python /app/print_jwt.py
```

### Pipeline tests (run from `pipeline/`)

```bash
cd pipeline
uv run pytest                          # all tests
uv run pytest tests/test_link_reader.py  # single file
uv run pytest -k test_cache            # single test pattern
```

### km-exporter tests (run from repo root)

```bash
uv run pytest                          # uses pyproject.toml testpaths=km-exporter/tests
```

## Architecture

### Request flow

```
User → OpenWebUI → pipeline (FastAPI) → LiteLLM → provider API
                        ↓
                  search_rag.py → SearXNG → deep-fetch pages → reranker (optional)
                  link_reader.py → direct URL fetch (or SearXNG fallback)
                  Feynman sidecar → SearXNG (deep research delegation)
```

OpenWebUI talks only to `http://pipeline:8000/v1`. The pipeline exposes two model IDs: `assistant` and `hermes-agent`. All skill routing, link reading, search/RAG, compaction, and verifier tags happen inside the pipeline before the upstream call.

### Pipeline (`pipeline/app.py`)

Single FastAPI app. Key responsibilities:
- **Auth**: validates `LITELLM_MASTER_KEY` bearer token on every request
- **Input limits**: `MAX_REQUEST_BYTES`, `MAX_MESSAGES`, `MAX_MESSAGE_CHARS`, `MAX_TOTAL_MESSAGE_CHARS`
- **Skill resolution** (in order): `@skill` prefix token → native OpenWebUI `PIPELINE_SKILL_ID:` marker → classifier model fallback
- **Link reader**: detects URLs in the latest user message, fetches with timeouts/byte limits, injects source context
- **Search/RAG**: when `SEARCH_RAG_ENABLED`, queries SearXNG, heuristically ranks, deep-fetches top results, optionally reranks
- **Hermes forwarding**: requests for `hermes-agent` are enriched then forwarded to `host.docker.internal:8642`
- **Compaction**: `/compact` command or auto-trigger at `COMPACT_THRESHOLD_TOKENS` summarises old turns
- **Verifier**: checks the answer (focus, grounding, integrity/garbled, language) and appends an emoji verdict tag (`✅ verified` / `⚠️ unverified` / `🔕 verifier off`). On `pass: false` with a `required_fix`, the pipeline runs **one correction pass** (re-asks the assistant with the problems, then re-verifies) on both the streaming and JSON paths.

Prompts live in `prompts/` (mounted read-only). Skills are `prompts/skills/*.md`. Adding a new skill requires: adding the `.md` file, adding its name to `VALID_SKILLS` in `app.py`, and adding it to `CLASSIFIER_LABEL_RE`.

### ⚠️ Two meanings of "skill" — do not conflate

| Term | What it is | Location | In the running pipeline? |
|------|-----------|----------|--------------------------|
| **Pipeline skill pack** | LLM routing persona (`architect`, `deep-research`, `general`, …) | `prompts/skills/*.md`, wired via `VALID_SKILLS` / `CLASSIFIER_LABEL_RE` / `classify_intent` in `app.py` | ✅ YES — routes LLM behavior at runtime |
| **Claude Code agent** | Dev tooling a developer invokes to operate the stack (`custom-chatbot-ops`, `km-ops`, `skill-ops`) | `.claude/agents/*.md` | ❌ NO — never loaded by the pipeline |

Rule: pipeline skill packs route LLM behavior and live in `prompts/skills/`. `.claude/agents/*` are dev tooling and never run inside the pipeline. When asked whether "the skills work," clarify which sense is meant.

Skill resolution is three-tier (`run_prep` in `app.py`): `@skill` prefix → native OpenWebUI marker → classifier fallback. **Gotcha:** `parse_skill_prefixes` must return `[]` (not `["general"]`) when no prefix is present, otherwise the `if prefix_skills:` branch short-circuits and the classifier tier becomes dead code (every request silently routes to `general`). Regression-tested in `tests/test_app_integration.py`.

### LiteLLM (`litellm/config.yaml`)

Three stable internal aliases: `assistant`, `classifier`, `verifier`. All backed by env-configurable provider models. Change the backing model in `.env`; never change the alias names (OpenWebUI and pipeline hardcode them).

### SearXNG (`searxng/`)

Uses Valkey for caching (`server.limiter: true`). `limiter.toml` controls bot-rate limiting. Internal clients (pipeline, Feynman, OpenWebUI) do not send `X-Forwarded-For`, so they hit SearXNG as the same "user".

### Feynman (`feynman/`)

Node.js Express sidecar wrapping the `feynman-src` TypeScript CLI. Exposes `/health` and `/research`. The pipeline delegates to it for `@deep-research` skills when `FEYNMAN_API_BASE` is reachable. Auth: same `LITELLM_MASTER_KEY` bearer.

### km-exporter (`km-exporter/`)

Scheduled Python service. Reads OpenWebUI chat history via its export API (`OPENWEBUI_API_KEY`), writes curated Markdown to `OBSIDIAN_VAULT_PATH`, optionally uploads to an OpenWebUI Knowledge collection (`OPENWEBUI_KNOWLEDGE_ID`).

## Key env variables

See `.env.example` for the full contract. Critical ones:

| Variable | Purpose |
|----------|---------|
| `LITELLM_MASTER_KEY` | Shared auth token: pipeline ↔ LiteLLM, OpenWebUI ↔ pipeline, Feynman ↔ pipeline |
| `HERMES_API_SERVER_KEY` | Auth for external Hermes API server |
| `OPENWEBUI_AUTH_KEY` | Seeded OpenWebUI API key (for scripts, not browser login) |
| `WEBUI_SECRET_KEY` | Stable JWT signing key; losing it logs out all active sessions |
| `LITELLM_ASSISTANT_MODEL` | Provider model behind the `assistant` alias (e.g. `openai/gpt-4o-mini`) |

## ⛔ Success criteria (HARD RULE — never skip)

**A feature is NOT done until it is running and reachable. Declaring success before SIT is forbidden.**

Before saying "done", "complete", "working", or "fixed" for ANY change to this stack:

1. **Rebuild** — run `./refresh.sh <service>` (or the equivalent build+up command)
2. **Container running** — `docker compose ps` shows the service as healthy/running, not exited
3. **End-to-end reachable** — prove the feature works through the actual stack, not just unit tests:
   - Pipeline change → send a real request via OpenWebUI or `docker compose exec -T openwebui python3 -c "..."` through the internal network
   - km-exporter change → run an actual export and verify output files exist
   - Config/env change → confirm the running container picked it up (check logs)
4. **No silent failure** — check `docker compose logs <service> --tail=20` for errors after the test

Unit tests passing is a **necessary** condition, not a **sufficient** one. Tests run against the source; the container runs against the built image. A build error, missing env var, or wrong mount silently breaks things that tests cannot catch.

**If you cannot complete SIT (stack is not running, external deps unavailable), say so explicitly — do NOT declare success.**

### Blocked? Mark it, don't hide it.

If SIT cannot run because of an environment blocker, report status as:

```
STATUS: NOT COMPLETE — BLOCKED
Blocker: <one-line description>
User action needed: <exact thing the user must do>
Will resume: <what you will do once unblocked>
```

Common blockers and what to ask for:

| Symptom | Blocker | Ask user to |
|---------|---------|-------------|
| `docker: command not found` or `Cannot connect to Docker daemon` | Docker Desktop not running | Open Docker Desktop and wait for the whale icon to show running |
| `docker compose ps` shows containers exited or missing | Stack not started | Run `docker compose up -d` or `./refresh.sh` |
| Tailscale-routed service unreachable (Hermes API, remote LiteLLM) | Tailscale not connected | Run `tailscale up` or open the Tailscale app and connect |
| LiteLLM returns 401/403 on provider calls | Provider API key missing or expired | Check `LITELLM_ASSISTANT_MODEL` and the corresponding API key in `.env` |
| `./refresh.sh` exits with build error | Dockerfile or dependency issue | Share the full build error — do not retry blindly |

Do NOT silently skip SIT and declare success when blocked. Do NOT retry the same failing command more than twice without asking for help. Mark the task incomplete and hand the specific blocker to the user.

## Operational notes

- **Volume warning**: `openwebui-data` holds all chat history, users, native skills. `docker compose down -v` wipes it.
- **`ENABLE_PERSISTENT_CONFIG=False`**: OpenWebUI config is authoritative from env, not the DB. Model list, web search defaults, etc. are all env-driven.
- **Old skill pipe functions**: intentionally removed from the OpenWebUI `function` table at startup. Do not re-add them; they appear as extra models and clutter the picker.
- **Tailscale**: runs on the host by default. The `tailscale` compose profile is only for an explicit separate tailnet node.
- **Reranker**: disabled by default (`RERANKER_ENABLED=False`). Enable via the `research` compose profile.
