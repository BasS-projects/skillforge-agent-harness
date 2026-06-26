# SkillForge Agent Harness CODEMAP

This map reflects the current implemented state: `skillforge-chat-harness` milestone plus SkillForge phases P0–P4 (typed notes, vault RAG, skill suggestion, knowledge graph, privacy).

## Runtime Flow

```text
OpenWebUI -> pipeline -> LiteLLM -> provider API
          -> SearXNG + Valkey for reliable web search
          -> OpenWebUI SQLite volume for users, chats, API keys, native skills

Pipeline per-turn retrieval (freshness-triggered or research skills):
  pipeline -> search_rag.py -> SearXNG -> deep-fetch pages -> optional reranker
           -> vault_rag.py  -> OpenWebUI Knowledge API (personal vault, if VAULT_KNOWLEDGE_ID set)
           -> answer + <!-- skillforge-ledger --> block (url/source_type/checked_at/ttl_days per source)

Optional Hermes-primary mode:
OpenWebUI -> pipeline -> external Hermes Agent API -> Hermes memory + skills + safe tools
          -> pipeline -> LiteLLM -> provider API (fallback assistant)

Optional Feynman research tools:
Feynman -> SearXNG -> cached search results

km-exporter (scheduled) -> OpenWebUI export API
  -> extractor.py: parse ledger + classify note type (source/decision/claim/comparison/note)
  -> writer.py: typed subfolders, freshness frontmatter, entity-based wikilinks
  -> Obsidian vault (always)
  -> OpenWebUI Knowledge upload (skipped when KM_NOTE_PRIVACY=private or #private tag)
  -> graph.py: upsert to SQLite FTS5 knowledge graph
  -> suggester.py: draft SKILL.md to skills-pending-review/ when session qualifies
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
| `pipeline/app.py` | FastAPI OpenAI-compatible service. Handles auth, link reading, skill selection, search/RAG, vault RAG, source ledger emission, verifier tags, token estimates, compaction, and Hermes forwarding. |
| `pipeline/search_rag.py` | Pipeline-owned search: SearXNG query, bounded cache, de-duplication, heuristic pre-rank, deep-fetch, optional reranking. `should_search()` triggers on freshness keywords or research skills. `SOURCE_TTL_DAYS` table used for ledger. |
| `pipeline/vault_rag.py` | Queries an OpenWebUI Knowledge collection for personal vault notes. `VAULT_RAG_ENABLED = bool(VAULT_KNOWLEDGE_ID)`. Skips stale notes (`status: stale` in frontmatter). Returns formatted `[Vault: {title}]` snippets. |
| `pipeline/link_reader.py` | Fetches URLs found in user messages with bounded timeouts/bytes. |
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
- Keep the Hermes OpenWebUI profile at
  `HERMES_HOME=$HOME/.hermes/profiles/openwebui` and disable
  terminal/file/system-control toolsets for normal chat-learning use.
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
| `km-exporter/km_exporter/config.py` | Reads all exporter settings from env. See env vars table in `CLAUDE.md` for full list. |
| `km-exporter/km_exporter/runner.py` | Main loop: export chats → extract → write notes → upload (privacy-filtered) → graph upsert → skill suggestion. |
| `km-exporter/km_exporter/extractor.py` | Extracts typed `NoteCandidate` objects. Parses `<!-- skillforge-ledger -->` blocks for `source_type`/`checked_at`/`ttl_days`. Detects `#private` tag (case-insensitive). |
| `km-exporter/km_exporter/writer.py` | Writes typed vault notes to `<type>/` subfolders. Computes `expires_at`/`status` freshness frontmatter. Appends `## Related` wikilinks from entity extraction. Graph upsert is best-effort (wrapped in try/except, never blocks write). |
| `km-exporter/km_exporter/entities.py` | Regex + lexicon-based entity extraction. Returns `Entity(slug, name, kind)` list. Tech lexicon covers `ollama`, `litellm`, `searxng`, `openwebui`, etc. ALLCAPS tokens before TitleCase in priority order. |
| `km-exporter/km_exporter/graph.py` | SQLite + FTS5 knowledge graph. `GraphStore.upsert_note()` → entities + notes + relations tables + FTS index. `search()`, `notes_for_entity()`, `stale_claims()`. `rebuild_from_manifest()` for full index rebuild. |
| `km-exporter/km_exporter/suggester.py` | Detects qualifying sessions for skill drafting. Score weights: decision=2, source=2, claim=2, comparison=1, note=0. Writes `skills-pending-review/<chat-id>.md` with `skillforge-skill-candidate` frontmatter marker. |
| `km-exporter/km_exporter/openwebui.py` | OpenWebUI API client for chat export, file upload, and Knowledge attachment. |
| `km-exporter/km_exporter/__main__.py` | CLI entrypoint. `python -m km_exporter` runs the export loop. `python -m km_exporter graph rebuild\|query <terms>` operates the graph. |
| `km-exporter/tests/` | Exporter tests and fixtures. |

## Current Verification Commands

```bash
# Syntax check all pipeline and openwebui Python
python3 -m py_compile pipeline/app.py pipeline/link_reader.py pipeline/search_rag.py pipeline/vault_rag.py openwebui/cleanup_functions.py openwebui/print_jwt.py openwebui/seed_skills.py openwebui/seed_user.py

# Unit tests
uv run --project pipeline pytest pipeline/tests
uv run --with pytest --with requests pytest km-exporter/tests

# Services up
docker compose ps
```

P0 ledger smoke check (freshness keyword triggers search + ledger):

```bash
MASTER_KEY=$(grep LITELLM_MASTER_KEY .env | head -1 | cut -d= -f2-)
docker exec custom_chatbot-openwebui-1 python3 -c "
import urllib.request, json
req = urllib.request.Request('http://pipeline:8000/v1/chat/completions',
  data=json.dumps({'model':'assistant','messages':[{'role':'user','content':'What is the latest version of Python?'}],'stream':False}).encode(),
  headers={'Authorization': 'Bearer $MASTER_KEY', 'Content-Type': 'application/json'}, method='POST')
c = json.loads(urllib.request.urlopen(req, timeout=35).read())['choices'][0]['message']['content']
print('ledger:', '<!-- skillforge-ledger' in c)
"
```

P1 vault RAG smoke check (requires VAULT_KNOWLEDGE_ID set):

```bash
docker exec custom_chatbot-pipeline-1 python3 -c "import vault_rag; print('enabled:', vault_rag.VAULT_RAG_ENABLED)"
```

P3 graph CLI:

```bash
docker compose exec km-exporter python -m km_exporter graph rebuild
docker compose exec km-exporter python -m km_exporter graph query "LiteLLM"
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
