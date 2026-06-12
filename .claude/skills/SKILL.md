---
name: rag-stack-debug
description: Self-hosted RAG stack (OpenWebUI + SearXNG + LiteLLM) debug playbook. Symptom → layer map (SearXNG / web loader / embedding / prompt injection / model), and the 3 places a config knob must live (compose env, container env, runtime config). Trigger when the user runs self-hosted OpenWebUI chat, says "no source found", "web search broken", "RAG returns nothing", or pastes an OpenWebUI SearXNG config.
---

# RAG Stack Debug

Self-hosted stack: **OpenWebUI → SearXNG (search) → web loader (fetch pages) → embedding model (vectorize) → vector DB (retrieve) → model (answer)**. Plus **LiteLLM** in front as the LLM gateway.

When "web search returns nothing" / "No Source found" / "model answers from training data, not search" — walk the layers **top to bottom, fastest test first**.

## Symptom → likely layer

| Symptom | Top suspect |
|---|---|
| "No Source found", 13 sites searched, 0 sources injected | **Embedding layer** — Thai↔English mismatch, or empty vector DB. See Layer 3. |
| "No Source found" but SearXNG returns 36 hits directly | **Web loader** — page fetcher fails (403, timeout, redirect). See Layer 2. |
| SearXNG returns 0 results | **SearXNG itself** — wrong engine, no internet, JSON format missing. See Layer 1. |
| Snippets present, model ignores them | **Prompt injection** — `get_source_context` not appending `<source>` tags. See Layer 4. |
| Model hallucinates, no `<source>` in response | **Config wired wrong** — env not passed to container. See "3 places a config lives" below. |
| 401 / 403 / connection refused from OpenWebUI to SearXNG | **Network** — wrong host, port bound to wrong interface, Tailscale routing. See "Network gotchas" below. |

## 3 places a config knob must live (ALL THREE)

OpenWebUI uses a `ConfigVar(env, db)` pattern: **env wins over DB over default**. A value in `.env` does nothing unless compose passes it into the container, AND the container was restarted to pick it up.

```text
1. .env file             (you wrote it)
2. docker-compose.yml    (compose `environment:` block — only here is it injected)
3. container restart     (`docker compose up -d --force-recreate <svc>` — only then loaded)
```

**Verify it actually reached the container:**

```bash
docker compose exec openwebui env | grep MY_VAR
```

**`--force-recreate` is required** when only env changed — compose skips recreation if no service config changed.

## Layer 1 — SearXNG (fastest test, 1 command)

```bash
# Test SearXNG directly. Strip the <query> from the URL OpenWebUI uses.
curl "http://<host>:<port>/search?q=<query>&format=json" | jq '.results | length'
```

- Returns 0 → SearXNG problem (engines, internet, JSON format enabled in settings.yml).
- Returns 1+ → SearXNG works; problem is downstream.
- 000 / connection refused → **port bound to specific interface, not localhost.** Check `searxng/settings.yml` `bind_address`. If `100.83.42.9:18084`, you must curl that exact host:port, not `127.0.0.1:18084`.

## Layer 2 — Web loader (page fetcher)

Default behavior: SearXNG snippets → fetch each URL → embed page text → store in vector DB → retrieve top-k.

**Why it fails:** target site 403s bot UA (dev.to does), times out, redirects, returns HTML that strips.

**Test directly:**

```bash
# From inside the openwebui container
docker compose exec openwebui wget -qO- "https://github.com/ollama/ollama/issues" | head -50
```

If 403/timeout → web loader will fail. **Bypass it:**

```yaml
environment:
  BYPASS_WEB_SEARCH_WEB_LOADER: "True"
```

Effect: use SearXNG snippets directly as the `Document` text, skip page fetch.

## Layer 3 — Embedding (most common "No Source found")

Default model: `sentence-transformers/all-MiniLM-L6-v2` — **English only**.

Symptoms of English-only embedding + multilingual queries:
- Snippets retrieved from SearXNG: 5+
- After vector retrieval: **0**
- Final injection: empty
- User sees: "No Source found"

The model can't find Thai/Chinese/Japanese/Korean queries semantically close to English snippets → 0 RAG hits.

**Two fixes (pick one):**

### Fix A — Skip embedding entirely (fastest, no GPU/RAM cost)

```yaml
environment:
  BYPASS_WEB_SEARCH_EMBEDDING_AND_RETRIEVAL: "True"
```

Effect: SearXNG snippets → injected directly into prompt as `<source>` blocks. No vector DB, no embedding model needed.

**Trade-off:** No semantic ranking. You get the top-N SearXNG hits verbatim. Fine for "5 results is enough" use case.

### Fix B — Multilingual embedding model

```yaml
environment:
  RAG_EMBEDDING_MODEL: "BAAI/bge-m3"   # 2GB, multilingual, 100+ langs
```

Pulls the model on first request. ~2GB download, then ~1GB RAM.

**Trade-off:** Better semantic ranking, supports cross-language retrieval. Adds startup time and memory.

## Layer 4 — Prompt injection (snippets present, model ignores)

In OpenWebUI source, `utils/middleware.py`:

- `chat_web_search_handler` (L1494) — orchestrates search + inject
- `get_source_context` (L931) — builds `<source id="N" name="...">snippet</source>` blocks
- `apply_source_context_to_messages` (L975) — appends to system or user message

**Test:** after a search, look at the assistant message in the DB:

```bash
docker compose exec openwebui sqlite3 /app/backend/data/webui.db \
  "SELECT content FROM message WHERE role='assistant' ORDER BY created_at DESC LIMIT 1;"
```

- Contains `### Task: Respond... ### Sources:` but no actual source blocks → config wiring.
- No `### Sources:` at all → `apply_source_context_to_messages` never called. Check that the search flag reached the request handler.

## Network gotchas (Tailscale, LAN, Docker)

- **Container binds to 0.0.0.0:PORT** → reachable from Tailscale, but mobile still needs the Tailscale IP, not localhost.
- **SearXNG binds to one interface** (e.g. `100.83.42.9`) → other containers must use that exact host or the service name. `searxng` works via Docker DNS; `localhost` does not.
- **OpenWebUI uses service name for SEARXNG_QUERY_URL** — set it to `http://searxng:8080/search?q=<query>`, not the Tailscale IP. Service DNS only resolves inside the compose network.
- **Tailscale access from mobile** — make sure `OPENWEBUI_BIND_ADDR` is the Tailscale IP (e.g. `100.83.42.9`), not `127.0.0.1`, or mobile can't reach it.

## LiteLLM (the LLM gateway, often overlooked)

- OpenWebUI talks to LiteLLM, not directly to the model provider. If chat works but responses are short or wrong, check LiteLLM.
- Models configured via env: `LITELLM_CHAT_SMALL_MODEL`, `LITELLM_CHAT_RESEARCH_MODEL`, `LITELLM_CHAT_CODING_MODEL`. **The model name string must be `provider/model`** (e.g. `openai/qwen3.6-35b-a3b`) or LiteLLM will reject.
- `LITELLM_MASTER_KEY` must match `OPENAI_API_KEY` in OpenWebUI or auth fails.

## Reproduction recipe (always before fixing)

```bash
# 1. Capture the failing query
QUERY="<exact user query>"

# 2. Layer 1: SearXNG direct
curl -s "http://<searxng-host>:<port>/search?q=${QUERY}&format=json" | jq '.results | length'

# 3. Layer 2: web loader (only if Layer 1 returned > 0)
docker compose exec openwebui wget --timeout=10 -qO- "<first-result-url>" | wc -c

# 4. Layer 3: inspect DB after a real chat request
docker compose exec openwebui sqlite3 /app/backend/data/webui.db \
  "SELECT content FROM message WHERE role='user' ORDER BY created_at DESC LIMIT 1;"

# 5. Check the assistant's response for sources
docker compose exec openwebui sqlite3 /app/backend/data/webui.db \
  "SELECT json_extract(content, '\$.sources') FROM message WHERE role='assistant' ORDER BY created_at DESC LIMIT 1;"
```

## The 3-2-1 rule for env-driven config

1. **3 places**: `.env`, `docker-compose.yml` `environment:` block, container restart.
2. **2 commands to verify**: `docker compose exec <svc> env | grep X` + `docker compose logs <svc> | grep X` on next request.
3. **1 myth to kill**: "I changed .env, why doesn't it work?" — compose doesn't re-read .env on its own. `--force-recreate` is not optional.

## Ledger format (one line per debug run)

```text
| N | What changed | What I expected | What happened | Next step |
```

| N | What changed | What I expected | What happened | Next step |
|---|--------------|------------------|----------------|-----------|
| 1 | curl localhost:18084 | SearXNG JSON | HTTP 000 | Use Tailscale IP, not localhost |
| 2 | docker compose up -d openwebui | Container restart | Same PID, env not reloaded | Add --force-recreate |
| 3 | Added BYPASS_WEB_SEARCH_WEB_LOADER | Pages skipped, snippets used | User: "still same" | Embedding layer next |
| 4 | Added BYPASS_WEB_SEARCH_EMBEDDING_AND_RETRIEVAL | Snippets injected direct | (awaiting user re-test) | Verify with DB query |

**Before declaring a hypothesis correct:** walk the ledger. Does it hold for every prior row, not just the most recent?
