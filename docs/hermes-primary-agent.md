# Hermes Primary Learning Chat Agent

Hermes can replace normal chat behavior while OpenWebUI stays the UI/auth/history surface. In this mode Hermes is the primary agent runtime for conversation, memory, and skill learning. OpenWebUI still routes through the pipeline so pasted URLs, GitHub repos, skill routing, compaction, and verifier tags run before Hermes receives the request. The existing pipeline `assistant` model remains available as a fallback.

## Runtime Shape

```text
OpenWebUI -> pipeline -> Hermes Agent API -> Hermes memory + skills + selected safe tools
          -> pipeline -> LiteLLM -> provider API (fallback assistant)
          -> SearXNG for OpenWebUI web search

km-exporter -> OpenWebUI export API -> Obsidian vault
            -> optional OpenWebUI Knowledge upload
```

Hermes intentionally runs outside Docker with a dedicated profile home:

```bash
export HERMES_HOME=/Users/you/.hermes/profiles/openwebui
```

Keep this profile separate from any Hermes CLI, Discord, or machine-control experiments.

## Configure Hermes

Install Hermes separately, then create and configure the OpenWebUI profile:

```bash
hermes --version
hermes profile create openwebui --clone --description "Primary OpenWebUI learning-chat profile."
openwebui tools disable terminal file code_execution computer_use cronjob delegation browser image_gen tts
```

For this profile, enable only conversation-safe capabilities:

- memory
- session search
- skills
- web/search or browser tools only if you want research inside Hermes
- clarify/todo if useful for ordinary chat

Leave these disabled for the OpenWebUI learning-chat profile:

- terminal
- file
- process
- patch
- Docker/local shell backends
- broad MCP servers
- code execution
- delegation that can reach machine-control tools
- cron jobs until the profile is trusted

Keep approvals on manual even if execution tools are later added:

```bash
hermes config set approvals.mode manual
```

Enable and start the API server using the same key as `.env`:

```bash
openwebui config set API_SERVER_ENABLED true
openwebui config set API_SERVER_HOST 127.0.0.1
openwebui config set API_SERVER_PORT 8642
openwebui config set API_SERVER_KEY "$HERMES_API_SERVER_KEY"
openwebui config set API_SERVER_MODEL_NAME hermes-agent
openwebui gateway install
openwebui gateway start
```

For this project, point Hermes at the existing local LiteLLM gateway so it reuses the stack's provider routing:

```bash
openwebui config set model.provider custom
openwebui config set model.default assistant
openwebui config set model.base_url http://127.0.0.1:4000/v1
openwebui config set model.api_key "$LITELLM_MASTER_KEY"
openwebui gateway restart
```

## Start OpenWebUI With Hermes Primary

Use the override file so the normal compose file remains a safe pipeline-first fallback:

```bash
docker compose -f docker-compose.yml -f docker-compose.hermes.yml up -d portal litellm searxng pipeline openwebui
```

The override keeps OpenWebUI on one OpenAI-compatible endpoint:

- pipeline at `http://pipeline:8000/v1`

The pipeline exposes `hermes-agent` and `assistant`. New chats should default to `hermes-agent`; the pipeline injects retrieved URL/GitHub source context and then forwards the request to Hermes at `http://host.docker.internal:8642/v1`. The old `assistant` model remains selectable for rollback.

## Memory Boundaries

Hermes may remember:

- stable user preferences
- recurring projects
- research habits
- writing style
- durable facts the user wants carried across sessions
- reusable conversational workflows

Hermes should not remember:

- API keys, passwords, tokens, private keys, or credentials
- raw private data dumps
- transient moods or one-off sensitive content
- medical, legal, or financial details unless explicitly requested and appropriate
- facts that are easy to rediscover and not user-specific

OpenWebUI chat history remains the transcript store. Hermes memory is the curated long-term learning layer.

## Skill Boundaries

Let Hermes learn skills from repeated usage first. Do not auto-import every existing `prompts/skills/*.md` file.

Port a pipeline skill into Hermes only when it is still useful as a procedural workflow in the Hermes profile. Prefer research, writing, and conversation workflows before anything operational.

## Web Search

Hermes ships a native `web_search` tool (SearXNG, Brave, Firecrawl, DDGS, etc.).
Configure it in the Hermes profile — do **not** route search through the pipeline.

### Hermes native SearXNG (recommended)

Set the search backend in profile config and put the instance URL in the profile
`.env` (Hermes reads `SEARXNG_URL` from `.env` only):

```bash
openwebui config set web.search_backend searxng

# ~/.hermes/profiles/openwebui/.env
# SEARXNG_PORT defaults to 8080; this project often uses 18084 on OrbStack.
SEARXNG_URL=http://127.0.0.1:18084

openwebui gateway restart
```

Hermes reads `web.search_backend` first, then falls back to `web.backend`.

SearXNG is search-only. Pair it with an extract backend if you need full pages:

```bash
openwebui config set web.extract_backend firecrawl
# or tavily, exa, parallel — set the matching API key in the profile .env
```

Verify the tool is active:

```bash
openwebui config show
openwebui config check
openwebui tools list | rg -i 'web_search|searxng'
curl -s "http://127.0.0.1:${SEARXNG_PORT:-8080}/search?q=test&format=json" | jq '.results | length'
```

### OpenWebUI + pipeline pre-search

OpenWebUI still has its own SearXNG integration (`SEARXNG_QUERY_URL` in
`docker-compose.yml`) and the pipeline may inject `search_rag` context before
forwarding to Hermes. That is separate from Hermes calling `web_search` during
a multi-turn conversation.

The pipeline advertises `capabilities: {web_search: true}` on `hermes-agent` so
OpenWebUI shows the globe toggle. The pipeline service is **not** published on a
host port — only OpenWebUI (`3000`), SearXNG (`SEARXNG_PORT`), and Hermes
(`8642`) are reachable from the host.

### Smoke checks

```bash
# 1. SearXNG reachable from host
curl -s "http://127.0.0.1:${SEARXNG_PORT:-8080}/search?q=test&format=json" | jq '.results | length'

# 2. Hermes profile has search backend configured
openwebui config show
openwebui config check
# Confirm web.search_backend is searxng and SEARXNG_URL is set in profile .env

# 3. Ask Hermes to search in OpenWebUI
# Expected: Hermes calls native web_search and reports results
```

## Smoke Checks

Hermes API:

```bash
curl http://127.0.0.1:8642/health
curl http://127.0.0.1:8642/v1/models
```

OpenWebUI model surface:

```bash
docker compose exec -T openwebui python - <<'PY'
import json, os, urllib.request
payload=json.dumps({"email": os.environ["OPENWEBUI_ADMIN_EMAIL"], "password": os.environ["OPENWEBUI_ADMIN_PASSWORD"]}).encode()
req=urllib.request.Request("http://127.0.0.1:8080/api/v1/auths/signin", data=payload, headers={"Content-Type":"application/json"})
with urllib.request.urlopen(req) as r:
    token=json.loads(r.read())["token"]
req=urllib.request.Request("http://127.0.0.1:8080/api/models", headers={"Authorization":"Bearer "+token})
with urllib.request.urlopen(req) as r:
    models=json.loads(r.read()).get("data", [])
print([m.get("id") or m.get("name") for m in models])
PY
```

Expected rollout shape:

```text
models include: hermes-agent, assistant
default model: hermes-agent
function rows: 0
skill rows: 10
```

Restricted-capability checks:

- Ask Hermes to run a local shell command. It should refuse, ask for approval, or report no tool.
- Ask Hermes to remember a harmless preference. Start a new session and confirm recall.
- Repeat a small workflow several times and ask Hermes to create or reuse a conversational skill.

## Rollback

Stop the Hermes gateway or start the normal compose file without the override:

```bash
docker compose up -d portal litellm searxng pipeline openwebui
```

Then select `assistant` in OpenWebUI.
