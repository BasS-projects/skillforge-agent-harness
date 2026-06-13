# Pipeline Architecture

User sees one model in OpenWebUI: `assistant` (with the friendly display name of whatever backend is plugged in, e.g. `Qwen 3.6 35B-A3B`). Everything else — skill routing, classifier, verifier, compaction — is internal. OpenWebUI is in no-auth mode, so anyone reaching the URL is in.

## Flow per turn

```
User
  └─> OpenWebUI  (model picker: "Qwen 3.6 35B-A3B", no login)
        └─> Pipeline  :8000  (this service)
              ├─ if user typed /compact: summarize and short-circuit
              ├─ if input > COMPACT_THRESHOLD_TOKENS: auto-compact
              ├─ detect @skill prefix in user message
              ├─ else: classify intent via LiteLLM "classifier"
              ├─ load skill pack (prompts/skills/<name>.md)
              ├─ call LiteLLM "assistant" with composed system prompt
              ├─ call LiteLLM "verifier" with user_msg + answer
              └─ return answer + verdict tag + token-count tag to OpenWebUI
                    │
                    └─> LiteLLM :4000
                          └─> Provider (e.g. https://gateway.9arm.co/v1)
```

The pipeline is OpenAI-API compatible. OpenWebUI points at it (`OPENAI_API_BASE_URL=http://pipeline:8000/v1`) and never knows LiteLLM exists.

## Auth

`WEBUI_AUTH=False`, `ENABLE_SIGNUP=False`, `ENABLE_PERSISTENT_CONFIG=False` on the `openwebui` service. Last one forces the env vars to win over the DB-persisted `ConfigVar` values, so rebuilding the image doesn't silently re-enable auth.

**One-time setup:** before first start, wipe the `openwebui-data` volume. OpenWebUI's bootstrap rejects `WEBUI_AUTH=False` if the DB already has users (the only-auth path is locked to fresh DBs).

```bash
docker compose down
docker volume rm custom_chatbot_openwebui-data
docker compose up -d --build
```

This deletes OpenWebUI's saved chats, users, and admin config. Acceptable for a single-user private stack.

## Models in this stack

### Sourced from LiteLLM (3, all internal — user never picks them)

| Alias        | Backed by env var              | Purpose                    |
|--------------|--------------------------------|----------------------------|
| `assistant`  | `LITELLM_ASSISTANT_MODEL`      | main answer generation     |
| `classifier` | `LITELLM_CLASSIFIER_MODEL`     | intent → skill label       |
| `verifier`   | `LITELLM_VERIFIER_MODEL`       | post-answer JSON verdict + `/compact` summaries |

All three currently point at `openai/qwen3.6-35b-a3b` through `GATEWAY_API_BASE` in `.env`. Default in `docker-compose.yml` is `openai/gpt-4o-mini`. Swap any of the three independently in `.env` without touching the pipeline code.

`/v1/models` on the pipeline returns only `assistant` (with a `name` field for the picker label) — that's why the user picker hides `classifier` and `verifier`. The pipeline calls them directly via HTTP, not through the user-facing model surface.

### Sourced from OpenWebUI Pipe functions (10, one per skill)

`openwebui/functions/`. One Python file per skill, each a thin `Pipe` that prepends `@<skillname> ` to the last user message and forwards to `http://pipeline:8000/v1/chat/completions`. The pipeline's `parse_skill_prefix` then routes the call to the matching skill pack. OpenWebUI auto-discovers them as separate model entries in the picker, so the user gets 11 picks: `assistant` (default — pipeline auto-routes) plus one per skill.

The pipe's URL and auth come from the OpenWebUI container env (`PIPELINE_URL`, `PIPELINE_KEY`, fallback `OPENAI_API_KEY` which is already the LiteLLM master key in the openwebui service env). No new env vars required; no image rebuild.

The `.py` files are bind-mounted from the repo into `/app/backend/data/functions/`. On first startup (or after `docker volume rm custom_chatbot_openwebui-data`), the functions are seeded into OpenWebUI's `webui.db` by `docker compose exec openwebui python /tmp/seed_functions.py` (one-shot). After that, OpenWebUI loads them on every container start.

Adding a new skill: write the new file under `openwebui/functions/` mirroring the pattern, drop the matching `.md` in `prompts/skills/`, add the name to `VALID_SKILLS` and the classifier label regex in `pipeline/app.py`, and add the row to `tmp/seed_functions.py` (or just import it through the OpenWebUI Functions UI for new entries without a rebuild).

### Display name in the picker

`pipeline/app.py` reads `LITELLM_ASSISTANT_DISPLAY_NAME` and returns it as the `name` field on `/v1/models`. OpenWebUI's frontend shows that as the picker label, while keeping the id as `assistant` (so chat history stays stable across backend swaps).

```env
LITELLM_ASSISTANT_DISPLAY_NAME=Qwen 3.6 35B-A3B
```

If unset, the label falls back to the raw `LITELLM_ASSISTANT_MODEL` value (e.g. `openai/qwen3.6-35b-a3b` — ugly, set the display name).

### Sourced from OpenWebUI admin (1, unrelated)

| Alias   | Origin                                             |
|---------|----------------------------------------------------|
| `arena` | Added via OpenWebUI Admin UI → Settings → Models   |

Persists in `openwebui-data` Docker volume. Untouched by the pipeline change. See `docs/openwebui-models.md` for how to find what it points at.

## Skill packs

`prompts/skills/`. Each file is a system-prompt fragment the pipeline prepends to `prompts/assistant-system.md`. The registry is **10 skills** organized in **3 buckets** plus a default. There is no skill that writes code — design work is at the architecture layer, not the implementation layer.

| Bucket     | Skill (`@name`)         | File                                    | One-liner |
|------------|-------------------------|-----------------------------------------|-----------|
| default    | `general`               | (no file — base prompt only)            | base behavior, no overlay |
| research   | `skeptical-research`    | `prompts/skills/skeptical-research.md`  | evidence-driven, citation discipline, source ranking |
| research   | `deep-research`         | `prompts/skills/deep-research.md`       | broad multi-source synthesis on an open topic |
| research   | `research-ops`          | `prompts/skills/research-ops.md`        | operator that classifies the ask and picks the lane |
| architect  | `architect`             | `prompts/skills/architect.md`           | system/solution design, ADRs, top-level tradeoffs |
| architect  | `architect-patterns`    | `prompts/skills/architect-patterns.md`  | backend component shape, layering, contracts |
| architect  | `product-design`        | `prompts/skills/product-design.md`      | PRD → capability, non-goals, handoff |
| daily      | `article-writing`       | `prompts/skills/article-writing.md`     | long-form content, real voice, proof not adjectives |
| daily      | `caveman`               | `prompts/skills/caveman.md`             | ultra-compressed replies |
| daily      | `content-engine`        | `prompts/skills/content-engine.md`      | adapt source material into platform-native content |

`prompts/assistant-system.md` is the compacted local-first/evidence-first base prompt (~570 words, terse). It lists the available skills so the user sees them in every chat reply and states the conflict-resolution rules (base prompt > skill pack; retrieved evidence > skill pack; explicit `@skill` override wins for routing only). Adding a new skill = drop a new `.md` in `prompts/skills/`, then update the label set in `pipeline/app.py` (`VALID_SKILLS` + the classifier system prompt in `classify_intent`).

### Direct skill call vs auto-classify

| User writes                       | Pipeline does                                              |
|-----------------------------------|------------------------------------------------------------|
| `@architect multi-tenant billing` | Skip classifier, use `architect` skill, strip `@architect` |
| `@skeptical-research Linear vs Jira` | Skip classifier, use `skeptical-research`, strip prefix |
| `@unknown foo`                    | Classifier runs, `unknown` prefix is dropped silently      |
| `compare Linear vs Jira`          | Classifier labels it, picks `skeptical-research`          |
| `design a billing system`         | Classifier labels it, picks `architect`                    |
| `summarize this article`          | Classifier labels it, picks `general` or `article-writing` |

Classifier is a single cheap call to the `classifier` alias: low temperature, `max_tokens=8`, returns one of 10 labels. Falls back to `general` on any failure (network, parse, timeout, or label that does not match `VALID_SKILLS`).

## Verifier

`prompts/verifier.md` is the system prompt for the `verifier` alias. Pipeline sends the user's last message and the assistant's answer as two turns; verifier returns:

```json
{ "pass": true, "problems": [], "required_fix": "" }
```

Pipeline parses the JSON envelope, tolerates ```json fences, defaults to `pass=true` on parse failure (don't block the user on a broken verifier).

## Context window + compaction

Pipeline estimates input size on every turn (`approx_tokens` = chars // 4 + role overhead) and surfaces it as a tag. When the input exceeds `COMPACT_THRESHOLD_TOKENS` (default 6000), the pipeline silently rewrites the message list to `[system, summary(old turns), ...recent K turns]` before the assistant call. User never sees it happen, but the tag shows it.

The same `verifier` alias is reused as the compactor — it's already a cheap JSON-friendly model, and summarization is a trivial task for it.

### Env vars

| Var                          | Default | Effect                                                          |
|------------------------------|---------|-----------------------------------------------------------------|
| `COMPACT_THRESHOLD_TOKENS`   | 6000    | auto-compact fires above this estimate                          |
| `COMPACT_RECENT_TURNS`       | 6       | keep this many most recent turns (non-system) after compaction  |
| `COMPACT_MAX_SUMMARY_TOKENS` | 600     | max output tokens for the summary call                          |

### Manual `/compact` command

If the last user message starts with `/compact` (case-insensitive, optional trailing text), the pipeline short-circuits: skips skill routing and the assistant call, summarizes the current transcript, and returns the summary as the assistant reply. The tag for that reply looks like `🧹 compacted 12 turns · 📊 ~4.2k`.

Use it when the chat is getting long and you want a fresh turn that still remembers the early decisions.

### Token-count tag

Every assistant reply carries a `📊 ~<count>` segment in its tag. e.g. `✅ verified · 📊 ~1.2k` or `🧹 compacted 3 turns · 📊 ~280`. The count is the estimate of the input message list at the start of the turn, so the user can see context size before it crosses the auto-compact threshold.

### Auto-compact tag

When the input crossed the threshold, the tag gets an extra `🧹 auto-compacted N turns` segment. Visible inline, no separate UI.

## Verdict + token tag (combined)

The tag string on every assistant message is built as:

```
{verdict} · 📊 {approx_tokens}{auto_compact_note}
```

Three verdict states:

| Verifier   | Verdict           | Tag component                              |
|------------|-------------------|--------------------------------------------|
| on         | `pass=true`       | `✅ verified`                              |
| on         | `pass=false`      | `⚠️ unverified: <required_fix or first problem>` |
| off        | (not called)      | `🔕 verifier off`                          |

So a normal turn with the verifier on and no compaction looks like:

```
✅ verified · 📊 ~1.2k
```

A long chat that auto-compacted looks like:

```
✅ verified · 📊 ~7.4k · 🧹 auto-compacted 8 turns
```

### Verifier toggle

`verifier_enabled` is a per-user setting in OpenWebUI (default `true`). Pipeline reads it from the request payload under `user.metadata.verifier_enabled` (or `user.verifier_enabled` depending on OpenWebUI version).

To toggle in no-auth mode: there's only one user (the auto-created owner). Profile (bottom-left) → Settings → the relevant setting. If OpenWebUI doesn't expose a per-user toggle UI, edit the SQLite DB directly:

```bash
docker compose exec openwebui sqlite3 /app/backend/data/webui.db \
  "UPDATE user SET settings = json_set(coalesce(settings,'{}'), '\$.verifier_enabled', json('false'));"
```

## Files

```
pipeline/
├── Dockerfile        # python:3.12-slim, uvicorn on :8000
├── requirements.txt  # fastapi, uvicorn, httpx, pydantic
└── app.py            # OpenAI-compatible FastAPI service
prompts/
├── assistant-system.md   # base system prompt + skills list + /compact hint
├── verifier.md           # verifier system prompt (also used as compactor)
└── skills/
    ├── general.md
    ├── research.md
    └── code.md
litellm/
└── config.yaml      # 3 aliases: assistant, classifier, verifier
docker-compose.yml   # pipeline service; openwebui → pipeline :8000; WEBUI_AUTH=False
```

## Smoke checks

Pipeline health:
```bash
docker compose exec -T pipeline python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:8000/health').read())"
```

Pipeline models (lists only `assistant`, with display name):
```bash
docker compose exec -T pipeline python -c "import urllib.request,json; print(json.dumps(json.loads(urllib.request.urlopen('http://localhost:8000/v1/models').read()), indent=2))"
```

End-to-end through pipeline (verifier + token tag + verifier tag):
```bash
docker compose exec -T pipeline python <<'PY'
import urllib.request, json
req = urllib.request.Request('http://localhost:8000/v1/chat/completions',
  data=json.dumps({
    'model':'assistant',
    'messages':[{'role':'user','content':'Say ok in one word.'}]
  }).encode(),
  headers={'Authorization':'Bearer sk-change-me-local-litellm','Content-Type':'application/json'})
resp = json.loads(urllib.request.urlopen(req,timeout=60).read())
print('tags:', resp['choices'][0]['message']['metadata']['tags'])
PY
```

`/compact` end-to-end:
```bash
docker compose exec -T pipeline python <<'PY'
import urllib.request, json
req = urllib.request.Request('http://localhost:8000/v1/chat/completions',
  data=json.dumps({
    'model':'assistant',
    'messages':[
      {'role':'user','content':'My name is Bas. I live in Bangkok.'},
      {'role':'assistant','content':'Got it.'},
      {'role':'user','content':''},
      {'role':'user','content':'/compact'},
    ]
  }).encode(),
  headers={'Authorization':'Bearer sk-change-me-local-litellm','Content-Type':'application/json'})
resp = json.loads(urllib.request.urlopen(req,timeout=60).read())
print('tags:', resp['choices'][0]['message']['metadata']['tags'])
print('summary:', resp['choices'][0]['message']['content'][:200])
PY
```

## Open follow-ups

- **Streaming.** Pipeline still does non-stream. Add SSE passthrough so OpenWebUI's token-by-token rendering works the same as before.
- **Verdict tag rendering in older OpenWebUI.** The exact field name OpenWebUI uses for inline tags has shifted across versions. If tags don't show, check `docker logs openwebui` for the field it actually reads.
- **Caching classifier labels per turn.** If the per-turn latency matters, cache the classifier label keyed on the user's last message.
- **Per-skill backend routing.** Today all three LiteLLM aliases point at the same provider model. For real behavioral diff, point `classifier` and `verifier` at cheap models, `assistant` at the strong one.
- **Real token counts.** `approx_tokens` is a `len // 4` heuristic, off by ~20% for non-English. LiteLLM returns `usage.prompt_tokens` from the upstream provider — switch to that once the per-turn cost matters.
