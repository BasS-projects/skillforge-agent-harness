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
