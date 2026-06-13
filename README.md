# OpenWebUI + LiteLLM + Web Search + Obsidian KM

Localhost-first chat stack:

OpenWebUI -> LiteLLM -> provider API models

OpenWebUI also uses local SearXNG for web search. A scheduled Python exporter reads OpenWebUI chat history, writes curated Obsidian notes, and can upload those notes into an OpenWebUI Knowledge collection.

The optional service launcher is a static page with links to user-facing services.

## Quick Start

1. Copy env:

   ```bash
   cp .env.example .env
   ```

2. Edit `.env`:

   - set `LITELLM_MASTER_KEY`
   - set provider API key/base, for example `GATEWAY_API_KEY` and `GATEWAY_API_BASE`
   - set `OBSIDIAN_VAULT_PATH`
   - leave `OPENWEBUI_API_KEY` empty for the first boot

3. Start the UI, LiteLLM, and SearXNG:

   ```bash
   docker compose up -d portal litellm searxng openwebui
   ```

4. Open the launcher:

   <http://localhost:3010>

5. Open OpenWebUI directly:

   <http://localhost:3000>

6. Create your OpenWebUI account and API key, then put it in `.env` as `OPENWEBUI_API_KEY`.

7. Optional: create an OpenWebUI Knowledge collection and set `OPENWEBUI_KNOWLEDGE_ID`.

8. Start the exporter:

   ```bash
   docker compose up -d km-exporter
   ```

## Service Launcher

The launcher lives in `portal/` and reads `portal/services.json`.

It is intentionally only a link page:

- no API keys
- no service restart buttons
- no proxying
- no admin actions

By default, every service binds to `127.0.0.1`. For access from another device over Tailscale, set these values in `.env` to the host machine's Tailscale IP:

```env
PORTAL_BIND_ADDR=100.x.y.z
OPENWEBUI_BIND_ADDR=100.x.y.z
SEARXNG_BIND_ADDR=100.x.y.z
```

Then open:

```text
http://100.x.y.z:3010
```

The launcher supports `{host}` in `portal/services.json`, so service buttons automatically use the hostname or Tailscale IP used to open the launcher.

## Model Routing

OpenWebUI talks only to LiteLLM:

```text
OPENAI_API_BASE_URL=http://litellm:4000/v1
OPENAI_API_KEY=${LITELLM_MASTER_KEY}
```

LiteLLM exposes stable capability aliases:

- `chat-small`
- `chat-research`
- `chat-coding`
- `verifier`

Change the provider model behind each alias in `.env`. Keep the alias names stable so future local 12B/Q3-Q4 models can replace API models without changing OpenWebUI usage.

## Skill Packs

The pipeline ships with 10 skill packs organized in 3 buckets plus a default. Source of truth is `prompts/skills/*.md` (system-prompt fragments the pipeline prepends to `prompts/assistant-system.md`).

| Bucket    | Skills |
|-----------|--------|
| research  | `@skeptical-research`, `@deep-research`, `@research-ops` |
| architect | `@architect`, `@architect-patterns`, `@product-design` |
| daily     | `@article-writing`, `@caveman`, `@content-engine` |
| default   | `@general` |

There is no skill that writes code. The architect bucket is design-only; the assistant is told to redirect code-writing requests to a separate tool.

Two ways to use a skill:

1. **Type `@<skillname> <question>` in the chat input.** The pipeline parses the prefix and loads the matching skill pack.
2. **Pick a skill from the OpenWebUI model picker.** Each skill is also exposed as a separate model entry (e.g. `Architect`, `Skeptical Research`) via an OpenWebUI Pipe function. The pipe prepends `@<skillname> ` to the user message and forwards to the pipeline. Source: `openwebui/functions/<skill>.py`.

If you don't prefix or pick a skill, the pipeline's classifier auto-routes to the closest bucket. Adding a new skill: drop a new `.md` in `prompts/skills/`, add a new file in `openwebui/functions/` mirroring the existing pattern, then update the label set in `pipeline/app.py` (`VALID_SKILLS` + the classifier system prompt in `classify_intent`) and the `SKILLS` list in `openwebui/seed_functions.py`.

### First-time setup of the OpenWebUI Pipe functions

OpenWebUI does not auto-discover functions from a directory; they must exist in the `function` table of its SQLite DB. The `openwebui/seed.sh` + `openwebui/seed_functions.py` pair runs at every container start (overridden `command` in `docker-compose.yml`) and:

1. Waits up to 60s for the function table to exist (OpenWebUI's lifespan creates it on first boot, so the first run after `docker volume rm custom_chatbot_openwebui-data` will race with that).
2. Looks up the admin user.
3. Deletes any prior `function` rows and re-inserts the 10 skill pipes from `openwebui/functions/`.

This is idempotent — every container restart rebuilds the function table from the repo's `.py` files.

To re-seed manually (e.g. after editing a pipe file but the container hasn't restarted):

```bash
docker compose exec openwebui python /app/seed_functions.py
```

## Web Search Policy

Use web search or OpenWebUI Knowledge for:

- current facts
- model/provider capability claims
- pricing, TOS, community opinions
- recommendations
- technical docs likely to change

Direct model answers are fine for casual chat, brainstorming, rewriting, and non-factual reasoning.

The prompt templates are in `prompts/`.

## KM Exporter

The exporter:

- reads `GET /api/v1/chats/export`
- extracts only durable note candidates
- redacts secret-looking values
- skips highly sensitive content such as private keys
- writes markdown to `${OBSIDIAN_VAULT_PATH}/${KM_NOTES_DIR}`
- records processed notes in `KM_STATE_PATH`
- appends audit events to `KM_MANIFEST_PATH`
- uploads generated markdown into `OPENWEBUI_KNOWLEDGE_ID` when configured

Run one export manually:

```bash
docker compose run --rm -e KM_EXPORT_ONCE=true km-exporter
```

## Smoke Checks

LiteLLM models endpoint:

```bash
curl -H "Authorization: Bearer $LITELLM_MASTER_KEY" http://localhost:4000/v1/models
```

LiteLLM chat alias:

```bash
curl http://localhost:4000/v1/chat/completions \
  -H "Authorization: Bearer $LITELLM_MASTER_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model":"chat-small","messages":[{"role":"user","content":"Say ok."}]}'
```

SearXNG JSON search:

```bash
curl "http://localhost:18084/search?q=openwebui&format=json"
```

OpenWebUI chat through LiteLLM:

```bash
curl http://localhost:3000/api/chat/completions \
  -H "Authorization: Bearer $OPENWEBUI_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model":"chat-small","messages":[{"role":"user","content":"Use one sentence to say ok."}]}'
```

OpenWebUI Knowledge recall after exporter upload:

```bash
curl http://localhost:3000/api/chat/completions \
  -H "Authorization: Bearer $OPENWEBUI_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model":"chat-small","messages":[{"role":"user","content":"What does my AI chat KM say about LiteLLM aliases?"}],"files":[{"type":"collection","id":"'"$OPENWEBUI_KNOWLEDGE_ID"'"}]}'
```

## Local Tests

```bash
cd km-exporter
python -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
pytest
```
