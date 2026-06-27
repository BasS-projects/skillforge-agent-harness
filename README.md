# SkillForge Agent Harness

SkillForge Agent Harness is a chat-first personal AI harness for current web
research, source-grounded comparison, Markdown knowledge capture, and
reviewable skills.

This repository currently implements the first milestone,
`skillforge-chat-harness`:

OpenWebUI -> pipeline -> LiteLLM -> provider API models

OpenWebUI also uses local SearXNG and Valkey for reliable web search. The
pipeline provides the single user-facing `assistant` model, internal skill
routing, verifier tags, search/RAG, and context compaction. A scheduled Python
exporter reads OpenWebUI chat history, writes curated Obsidian notes, and can
upload those notes into an OpenWebUI Knowledge collection.

The pipeline also reads URLs the user pastes into a message, fetches them with bounded timeouts/bytes, and injects source context into the assistant call. See [Free Self-Hosted Link Reader](docs/link-reader.md).

Optional Hermes-primary mode makes Hermes Agent the default model behind OpenWebUI, but still routes through the pipeline so pasted URLs, GitHub repos, skills, compaction, and verifier tags work. The pipeline `assistant` remains available as a fallback. See [Hermes Primary Learning Chat Agent](docs/hermes-primary-agent.md).

The optional service launcher is a static page with links to user-facing services.

## Scope

A self-hosted, chat-first research and knowledge stack. Current source evidence,
retrieval, graph knowledge, and reviewable skills are kept as separate, inspectable
layers. Everything runs on your own host — there is no shared backend, and each
deployment stores its own chats, notes, and graph locally (see
[Data and Storage](#data-and-storage)).

Implemented now:

- chat-first OpenWebUI experience with model routing and optional Hermes mode
- current web research through SearXNG with rate-limit protection and caching
- deep-fetching search/RAG, pasted-link reading, source context, and verifier tags
- Markdown/Obsidian export and optional OpenWebUI Knowledge upload
- curated native skills and pipeline skill routing
- **P0 — source ledger**: every search-grounded answer carries a `<!-- skillforge-ledger -->` block with per-source `url`, `source_type`, `checked_at`, `ttl_days`; km-exporter consumes it to write typed vault notes (`source/`, `decision/`, `claim/`, `comparison/`, `note/`) with freshness frontmatter
- **P1 — vault RAG**: when `VAULT_KNOWLEDGE_ID` is set, the pipeline queries the OpenWebUI Knowledge collection alongside web search and injects fresh personal notes into context
- **P2 — skill suggestion**: km-exporter detects qualifying sessions (score-weighted by note type) and drafts `SKILL.md` stubs to `skills-pending-review/` for human review
- **P3 — knowledge graph**: SQLite + FTS5; entity extraction; wikilinks in vault note footers; `python -m km_exporter graph rebuild|query` CLI
- **P4 — note privacy**: `KM_NOTE_PRIVACY=private` or `#private` tag in note body skips OpenWebUI Knowledge upload; vault writes always happen
- **Image / vision**: multimodal messages (text + image) are forwarded to the assistant model; on image turns the pipeline skips text retrieval and the text-only verifier (footer shows `🖼 vision`). Needs a vision-capable model behind the `assistant` alias.
- **Knowledge-graph viewer**: km-exporter exports the graph to `graph.json`; the portal serves an interactive force-directed viewer at `:3010/graph.html` (bipartite notes↔entities with a note↔note toggle). Open it from chat with `/graph`.
- **Chat commands**: `/help` (lists commands), `/graph` (viewer link), `/learn off|on` (per-conversation skill-learning opt-out), `/compact` (summarise old turns). See [Chat Commands](#chat-commands).
- **Personal context (SOUL.md)**: `prompts/SOUL.md` is injected into the system prompt as a "User Context (SOUL)" section. See [Personal Context](#personal-context-soulmd).
- **Answer transparency footers**: each answer carries a status footer — verdict (`✅ verified` / `⚠️ unverified` / `🖼 vision`), token count, search status, a `📒 vault: …` citation when personal notes were used, and `🤖 ai-suggested skill` when an AI-origin skill is active.

Not implemented yet:

- **per-user data isolation** — the fail-closed routing seam exists (`resolve_vault_collection`, `VAULT_MULTI_USER`) but enforcement needs real OpenWebUI accounts + user-info forwarding; today the vault is a single shared collection (see `docs/skillforge-phases.md`)
- **native GUI toggles** for pipeline features — the pinned OpenWebUI can't render them; the interim is chat commands (see `docs/future-ui-toggle.md`)
- skill review queue UI, sanitized skill export, and team/public governance tiers
- freshness decay model (currently a static TTL table by source type)

## Data and Storage

All data is **local to your deployment** — nothing is sent to a shared backend.
Each install creates its own stores on first `docker compose up`; you set your
own `OBSIDIAN_VAULT_PATH` and keys in `.env`.

| Data | Where it lives |
|------|----------------|
| Chat history + uploaded images | `openwebui-data` volume (OpenWebUI SQLite) |
| Curated notes (your "second brain") | your Obsidian vault — `OBSIDIAN_VAULT_PATH` on the host |
| Optional Knowledge collection | `openwebui-data` volume (when `OPENWEBUI_KNOWLEDGE_ID` is set) |
| Knowledge graph (nodes/edges) | `skillforge-graph.db` in `km-exporter-state`; exported `graph.json` in `graph-data` |
| Exporter state + audit manifest | `km-exporter-state` volume |

Flow: OpenWebUI saves a chat → km-exporter (batch) reads persisted chats,
extracts **text only**, writes typed Markdown notes to the vault, optionally
uploads to Knowledge, and builds the graph. The pipeline itself is **stateless** —
it only reads the vault for retrieval and forwards to the model.

- **Images stay in OpenWebUI only.** The exporter reads text parts; image data is
  never written to the vault, Knowledge, or the graph. Graph nodes are derived
  from chat *text*, two hops removed (chat → note → entity/note node).
- **Temporary Chats** are never persisted by OpenWebUI, so the exporter never
  sees them — no notes, no graph, no skills (it still reads your vault during the
  chat; the pipeline can't detect temp mode). See [docs/temp-chat.md](docs/temp-chat.md).

## Quick Start

1. Copy env:

   ```bash
   cp .env.example .env
   ```

2. Edit `.env`:

   Generate independent secrets first:

   ```bash
   python3 -c "import secrets; print(secrets.token_urlsafe(32))"
   ```

   - set distinct generated values for `LITELLM_MASTER_KEY`,
     `HERMES_API_SERVER_KEY`, `OPENWEBUI_AUTH_KEY`, and `WEBUI_SECRET_KEY`
   - set provider API key/base, for example `GATEWAY_API_KEY` and `GATEWAY_API_BASE`
   - set `OBSIDIAN_VAULT_PATH`
   - set a strong, unique `OPENWEBUI_ADMIN_PASSWORD`
   - leave `OPENWEBUI_API_KEY` empty for the first boot; it is the exporter's key, separate from browser login, Conduit JWT login, and `OPENWEBUI_AUTH_KEY`

3. Start the UI, LiteLLM, Valkey, and SearXNG:

   ```bash
   docker compose up -d portal litellm valkey searxng openwebui
   ```

   The optional Tailscale sidecar is not part of the default startup path.
   Use host Tailscale DNS/IP with the published ports unless you explicitly
   want a separate container node.

4. Open the launcher:

   <http://localhost:3010>

5. Open OpenWebUI directly:

   <http://localhost:3000>

6. Log in to OpenWebUI. See the [Auth](#auth) section below.

7. OpenWebUI Settings → Account → API Keys. Copy the key into `.env` as `OPENWEBUI_API_KEY` (this is the key the km-exporter uses, distinct from browser password login and JWT token login).

8. Optional: create an OpenWebUI Knowledge collection and set `OPENWEBUI_KNOWLEDGE_ID`.

9. Start the exporter:

   ```bash
   docker compose up -d km-exporter
   ```

## Auth

OpenWebUI runs with `WEBUI_AUTH=True` and a single seeded `admin@local` user. Signup is disabled.

Browser login:

- **Email + password** — `admin@local` / `OPENWEBUI_ADMIN_PASSWORD` from `.env`.

Conduit/mobile Token login:

```bash
docker compose exec openwebui python /app/print_jwt.py
```

Paste the full output. This is a signed OpenWebUI JWT without the `Bearer `
prefix. Do not paste `OPENWEBUI_AUTH_KEY` into clients that say OpenWebUI API
keys are not supported for streaming.

`OPENWEBUI_AUTH_KEY` is still seeded into the OpenWebUI `api_key` table for API-compatible routes and scripts. Override it in `.env` to rotate that API key; rotating is just `docker compose restart openwebui`.

The seed runs from `openwebui/seed.sh` → `openwebui/seed_user.py` at every container start. It is idempotent and **does not rotate the password on re-seed**, so an active JWT session survives `docker compose build openwebui` and `docker compose up -d --build`. To re-create the user from scratch (e.g. after a password change in `.env`), run `docker compose down -v` to wipe the `openwebui-data` volume — this also wipes all chat history.

Sessions, chat history, native skills, and the user row all live in the `openwebui-data` Docker volume. **Do not delete that volume** unless you also want to lose chats.

## Service Launcher

The launcher lives in `portal/` and reads `portal/services.json`.

It is intentionally only a link page:

- no API keys
- no service restart buttons
- no proxying
- no admin actions

By default, every service binds to `127.0.0.1`. For access from another device over Tailscale, bind the user-facing services to all host interfaces:

```env
PORTAL_BIND_ADDR=0.0.0.0
OPENWEBUI_BIND_ADDR=0.0.0.0
SEARXNG_BIND_ADDR=0.0.0.0
```

Then open:

```text
http://100.x.y.z:3010
```

The launcher supports `{host}` in `portal/services.json`, so service buttons automatically use the hostname or Tailscale IP used to open the launcher.

### Tailscale DNS Note

Use the host machine's full MagicDNS name or Tailscale IP for normal access:

```text
http://your-machine.your-tailnet.ts.net:3000/?v=openwebui-0.9.6
http://your-machine.your-tailnet.ts.net:3010
http://your-machine.your-tailnet.ts.net:18084
```

The `?v=` value on the OpenWebUI link is a frontend cache-busting marker. Bump
it when upgrading the pinned OpenWebUI frontend image so Safari and Chrome do
not reuse an incompatible SvelteKit module graph. It does not clear sessions
or chat history.

The previous `custom-chatbot` sidecar DNS node is intentionally not part of the
default flow. The sidecar keeps its Tailscale identity in a Docker volume; if
that state is deleted and the old auth key has expired or was one-off, the
container cannot rejoin and `custom-chatbot` goes offline. Host Tailscale plus
the Docker-published ports is the durable default.

### Tailscale Container

The optional `tailscale` compose service is available only behind the
`tailscale` profile. Use it only if you intentionally want a separate tailnet
node from the host:

```bash
docker compose --profile tailscale up -d tailscale
```

It joins this stack to your tailnet when `TAILSCALE_AUTHKEY` is set. It
persists node state in the `tailscale-state` Docker volume and serves:

```text
portal:    http://<tailscale-sidecar-hostname>:3010
openwebui: http://<tailscale-sidecar-hostname>:3000
searxng:   http://<tailscale-sidecar-hostname>:18084
```

Use a fresh reusable auth key from the Tailscale admin console. If
`TAILSCALE_AUTHKEY` is blank, expired, or one-off and already used, the
container cannot join a tailnet.

## Web Search

OpenWebUI has its own web-search snippet feature. This stack seeds the admin user's UI setting `webSearch=always` and enables the visible chat toggle.

In addition to OpenWebUI's snippet search, the **pipeline** implements a deep-fetching search and RAG flow. When using research skills (`@skeptical-research`) or asking freshness-sensitive questions, the pipeline directly queries SearXNG, heuristically ranks the results, deep-fetches the full page contents, and provides them to the assistant as source context.

If the `research` Docker compose profile is active, an optional cross-encoder reranker is used to score the fetched results before passing them to the model.

This flow is implemented with focused pipeline and frontend regression tests
for caching, request de-duplication, rate limits, empty results, and cache
cleanup. See `docs/search-rag-reranker-plan.md` for design and
`docs/search-rag-reranker-implementation-plan.md` for the completed rollout
checklist.

### Headscale Migration Notes

The core stack does not require Tailscale. Tailscale is only the network layer used to reach Docker-published service ports such as `portal`, `openwebui`, and `searxng`; it can run on the host or through the optional `tailscale` compose service above.

If you ever switch this access path to Headscale, plan the network/control-plane migration first:

- Headscale needs a public HTTPS endpoint that phones and other devices can reach before they join the VPN.
- If Headscale runs on this Mac, the Mac must be online for devices to log in or re-register.
- VPN IPs, MagicDNS names, bookmarks, and mobile shortcuts might change.
- A hard switch creates downtime and is harder to roll back than a pilot.
- Headscale adds ops work: TLS, auth or preauth keys, DB/config backups, upgrades, and logs.
- Cloudflare Tunnel is usually easier than router port forwarding, but it adds a Cloudflare dependency and trust boundary.

Recommendation: test Headscale as a separate pilot first. Do not hard-switch the main access path until mobile access, portal links, and rollback are verified.

## Model Routing

Default mode: OpenWebUI talks only to the local pipeline:

```text
OPENAI_API_BASE_URL=http://pipeline:8000/v1
OPENAI_API_KEY=${LITELLM_MASTER_KEY}
```

The pipeline exposes one user-facing model, `assistant`, and calls LiteLLM's internal aliases directly:

- `assistant`
- `classifier`
- `verifier`

Change the provider model behind each alias in `.env`. Keep the alias names stable so future local 12B/Q3-Q4 models can replace API models without changing OpenWebUI usage.

The old skill pipe functions are intentionally removed from OpenWebUI's `function` table at startup. Do not re-add them to make skills visible in Conduit; they show up as separate models and clutter the picker. The intended model surface is `assistant` only, except for user-created admin models such as `arena-model`.

Hermes-primary mode: run Hermes outside Docker with the `openwebui` profile at
`HERMES_HOME=$HOME/.hermes/profiles/openwebui`, enable its API server on
`127.0.0.1:8642`, then start OpenWebUI with the override:

```bash
docker compose -f docker-compose.yml -f docker-compose.hermes.yml up -d portal litellm searxng pipeline openwebui
```

In this mode OpenWebUI still talks only to `http://pipeline:8000/v1`. The pipeline exposes `hermes-agent` and `assistant`; requests for `hermes-agent` are enriched by the pipeline first, then forwarded to the Hermes API server on `127.0.0.1:8642` via `host.docker.internal`. The Hermes profile is for learning from normal chat, research, preferences, and repeated workflows; keep terminal, file, process, patch, Docker/local shell, broad MCP, code-execution, and cron toolsets disabled unless you intentionally promote the profile to machine-control use. Hermes can use the existing LiteLLM gateway as its custom provider (`http://127.0.0.1:4000/v1`, model `assistant`) so provider keys stay centralized in this stack.

## Skill Packs

The pipeline ships with 8 skill packs organized in 3 buckets plus a default. Source of truth is `prompts/skills/*.md` (system-prompt fragments the pipeline prepends to `prompts/assistant-system.md`). Only standalone domain skills are selectable — internal ops/modes (e.g. terse-output styling, research-lane routing) are not exposed as skills.

| Bucket    | Skills |
|-----------|--------|
| research  | `@skeptical-research`, `@deep-research` |
| architect | `@architect`, `@architect-patterns`, `@product-design` |
| daily     | `@article-writing`, `@content-engine` |
| default   | `@general` |

There is no skill that writes code. The architect bucket is design-only; the assistant is told to redirect code-writing requests to a separate tool.

Two ways to use a skill:

1. **Use a native OpenWebUI skill.** The startup seed clones `prompts/skills/*.md` into OpenWebUI's native `skill` table. Each native skill carries a `PIPELINE_SKILL_ID` marker; the pipeline uses one or more markers for routing, strips the native injected prompts, and applies the canonical prompt packs once.
2. **Type one or more `@<skillname>` prefixes in the chat input.** Example: `@architect @skeptical-research compare these options`. The pipeline strips the prefixes and loads those skill packs.

If you don't prefix or enable a native skill, the pipeline classifier picks one to three skill packs. Adding a new skill: drop a new `.md` in `prompts/skills/`, then update the label set in `pipeline/app.py` (`VALID_SKILLS` + the classifier system prompt in `classify_intent`) and the `SKILLS` list in `openwebui/seed_skills.py`.

Native OpenWebUI skill rows carry origin tags in `meta.tags`:

| Origin tag | Meaning |
|------------|---------|
| `imported` | Skill prompt imported or adapted from another repo/source. Default for existing skills. |
| `admin-written` | Skill prompt written by the local admin. Currently used for `skeptical-research`. |
| `ai-admin-written` | Skill prompt written by Hermes/AI on behalf of the local admin. Use this for future Hermes-authored skills. |

When adding a new skill from another repository, treat it as `imported` by default, but ask the user to confirm the origin if it is not obvious.

### Conduit and Native Skills

Conduit uses OpenWebUI as an OpenAI-compatible chat server. It can authenticate, list models, send chat messages, and stream replies, but it does not render OpenWebUI's native skill picker or workspace skill attachment UI.

Use native skill buttons from the OpenWebUI mobile web UI. In Conduit, use text prefixes instead:

```text
@architect @skeptical-research compare these options
```

If no prefix is provided, the pipeline classifier still picks one to three skill packs automatically. Do not re-add OpenWebUI pipe functions to make skills visible in Conduit; those functions appear as extra models and clutter the picker.

### OpenWebUI Native Skill Setup

The `openwebui/seed.sh` startup script:

1. Seeds the admin user and API key.
2. Removes legacy pipeline pipe functions from the `function` table so they do not appear as extra models.
3. Re-inserts the 8 native skill rows from `prompts/skills/*.md`.

To remove legacy pipe functions manually:

```bash
docker compose exec openwebui python /app/cleanup_functions.py
```

To re-seed native skills manually:

```bash
docker compose exec openwebui python /app/seed_skills.py
```

## Chat Commands

Type these as a chat message; the pipeline answers them directly (no LLM call):

| Command | Effect |
|---------|--------|
| `/help` (or `/`) | List available commands. |
| `/graph` | Link to the knowledge-graph viewer (`:3010/graph.html`) with live node/edge counts. |
| `/learn off` | Opt **this conversation** out of skill-learning. km-exporter skips it when drafting skills (note extraction is unaffected). |
| `/learn on` | Marker for clarity; the opt-out is per-chat — start a fresh chat for a clean slate. |
| `/compact` | Summarise older turns to free up context. |

These are the visible substitute for GUI toggles, which the pinned OpenWebUI image can't render for custom features — see [docs/future-ui-toggle.md](docs/future-ui-toggle.md).

For a conversation that should leave **no trace at all** (no notes, no vault, no skills), use OpenWebUI's **Temporary Chat** — it's never persisted, so the exporter never sees it. See [docs/temp-chat.md](docs/temp-chat.md).

## Personal Context (SOUL.md)

`prompts/SOUL.md` holds durable personal context (who you are, preferences, standing instructions). When non-empty, the pipeline injects it into the system prompt as a `## User Context (SOUL)` section, after the base persona and active skill. It ships as an inert template (a comment block = no injection). Edit it, then reload the pipeline:

```bash
docker compose restart pipeline
```

SOUL is global to the stack today; per-user SOUL is deferred (it needs per-user identity, the same blocker as per-user vault isolation — see `docs/skillforge-phases.md`).

## Knowledge Graph Viewer

km-exporter writes the entity/note graph to `graph.json` (shared `graph-data` volume); the portal serves an interactive force-directed viewer:

```text
http://localhost:3010/graph.html
```

It renders notes + entities (bipartite) with a toggle to collapse to note↔note, color-by-type legend, and name highlight. Refreshes on each export run (or `python -m km_exporter graph rebuild`). Open it from chat with `/graph`.

## Web Search Policy

Use web search or OpenWebUI Knowledge for:

- current facts
- model/provider capability claims
- pricing, TOS, community opinions
- recommendations
- technical docs likely to change

Direct model answers are fine for casual chat, brainstorming, rewriting, and non-factual reasoning.

The prompt templates are in `prompts/`.

## Runtime Services

| Service | Role | User-facing |
|---------|------|-------------|
| `openwebui` | Chat UI, auth, native skills, web search UI, chat history | Yes, port `OPENWEBUI_PORT` |
| external Hermes Agent | Optional primary learning-chat agent, memory, skills, selected safe tools | Via OpenWebUI |
| `pipeline` | OpenAI-compatible gateway for `assistant`, skill routing, pipeline-owned search/RAG, verifier, compaction | No direct UI |
| `litellm` | Provider gateway for `assistant`, `classifier`, `verifier` aliases | No direct UI |
| `searxng` | Local metasearch backend for OpenWebUI web search and pipeline search/RAG | Optional, port `SEARXNG_PORT` |
| `reranker` | Optional cross-encoder scoring sidecar (via `research` profile) | No UI |
| `portal` | Static launcher page for service links | Yes, port `PORTAL_PORT` |
| `km-exporter` | Scheduled chat export to Obsidian and optional OpenWebUI Knowledge upload | No UI |

## KM Exporter

The exporter:

- reads `GET /api/v1/chats/all/db`
- extracts only durable note candidates (typed: source, decision, claim, comparison, note)
- parses `<!-- skillforge-ledger -->` blocks from assistant turns to add freshness metadata
- redacts secret-looking values; skips highly sensitive content such as private keys
- writes markdown to `${OBSIDIAN_VAULT_PATH}/${KM_NOTES_DIR}/<type>/` subfolders with freshness frontmatter
- records processed notes in `KM_STATE_PATH`; appends audit events to `KM_MANIFEST_PATH`
- uploads to `OPENWEBUI_KNOWLEDGE_ID` when configured, skipping private notes
- maintains a SQLite knowledge graph (`KM_GRAPH_DB_PATH`) with entity extraction and FTS search
- drafts `SKILL.md` stubs to `skills-pending-review/` when a session qualifies (P2)

Run one export manually:

```bash
docker compose run --rm -e KM_EXPORT_ONCE=true km-exporter
```

Query the knowledge graph:

```bash
# Rebuild index from manifest
docker compose exec km-exporter python -m km_exporter graph rebuild

# FTS search
docker compose exec km-exporter python -m km_exporter graph query "LiteLLM"
```

Privacy control: set `KM_NOTE_PRIVACY=private` in `.env` to suppress all OpenWebUI uploads, or add `#private` to any message body to suppress just that note.

## Smoke Checks

LiteLLM models endpoint:

```bash
curl -H "Authorization: Bearer $LITELLM_MASTER_KEY" http://localhost:4000/v1/models
```

Pipeline models endpoint:

```bash
docker compose exec -T pipeline python - <<'PY'
import json, urllib.request
print(json.dumps(json.loads(urllib.request.urlopen("http://127.0.0.1:8000/v1/models").read()), indent=2))
PY
```

LiteLLM assistant alias:

```bash
curl http://localhost:4000/v1/chat/completions \
  -H "Authorization: Bearer $LITELLM_MASTER_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model":"assistant","messages":[{"role":"user","content":"Say ok."}]}'
```

OpenWebUI function/skill/model surface:

```bash
docker compose exec -T openwebui python - <<'PY'
import json, os, urllib.request
payload=json.dumps({"email": os.environ["OPENWEBUI_ADMIN_EMAIL"], "password": os.environ["OPENWEBUI_ADMIN_PASSWORD"]}).encode()
req=urllib.request.Request("http://127.0.0.1:8080/api/v1/auths/signin", data=payload, headers={"Content-Type":"application/json"})
with urllib.request.urlopen(req) as r:
    token=json.loads(r.read())["token"]
for path in ["/api/v1/functions/", "/api/v1/skills/", "/api/models"]:
    req=urllib.request.Request("http://127.0.0.1:8080"+path, headers={"Authorization":"Bearer "+token})
    with urllib.request.urlopen(req) as r:
        data=json.loads(r.read())
    if path == "/api/models":
        models=data.get("data") or data.get("models") or []
        print(path, [m.get("id") or m.get("name") for m in models])
    else:
        print(path, len(data))
PY
```

Expected shape: `/api/v1/functions/` is `0`, `/api/v1/skills/` is `8`, and `/api/models` includes `assistant` plus any manually created admin models.

Hermes API, when using Hermes-primary mode:

```bash
curl http://127.0.0.1:8642/health
curl http://127.0.0.1:8642/v1/models
```

Expected Hermes-primary model shape: `/api/models` includes `hermes-agent` and `assistant`, and new chats default to `hermes-agent`.

SearXNG JSON search:

```bash
curl "http://localhost:18084/search?q=openwebui&format=json"
```

OpenWebUI chat through the pipeline:

```bash
curl http://localhost:3000/api/chat/completions \
  -H "Authorization: Bearer $OPENWEBUI_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model":"assistant","messages":[{"role":"user","content":"Use one sentence to say ok."}]}'
```

OpenWebUI Knowledge recall after exporter upload:

```bash
curl http://localhost:3000/api/chat/completions \
  -H "Authorization: Bearer $OPENWEBUI_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"model":"assistant","messages":[{"role":"user","content":"What does my AI chat KM say about LiteLLM aliases?"}],"files":[{"type":"collection","id":"'"$OPENWEBUI_KNOWLEDGE_ID"'"}]}'
```

## Local Tests

```bash
uv run --project pipeline pytest pipeline/tests
uv run --with pytest --with requests pytest km-exporter/tests
```
