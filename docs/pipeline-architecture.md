# Pipeline Architecture

The user-facing model surface in OpenWebUI is one model: `assistant` (with the friendly display name of whatever backend is plugged in, e.g. `Qwen 3.6 35B-A3B`). Skill routing, classifier, verifier, and compaction stay inside the pipeline. OpenWebUI native skills are available as optional user-called skill prompts, not extra models.

## Flow per turn

```
User
  └─> OpenWebUI  (auth on; model picker: assistant)
        └─> Pipeline  :8000  (this service)
              ├─ if user typed /compact: summarize and short-circuit
              ├─ if input > COMPACT_THRESHOLD_TOKENS: auto-compact
              ├─ detect @skill prefix in user message
              ├─ else detect native OpenWebUI PIPELINE_SKILL_ID marker(s)
              ├─ else: classify intent via LiteLLM "classifier" into 1-3 labels
              ├─ load selected skill pack(s) (prompts/skills/<name>.md)
              ├─ detect URLs in the latest user message and fetch them
              │     (GitHub repo/blob, HTML, PDF, text-like, with a SearXNG
              │      snippet fallback on direct-fetch failure)
              ├─ call LiteLLM "assistant" with composed system prompt
              │     (+ injected source context as an untrusted user-role reference message)
              ├─ call LiteLLM "verifier" with user_msg + answer
              └─ return answer + verdict tag + token-count tag to OpenWebUI
                    │
                    └─> LiteLLM :4000
                          └─> Provider (e.g. https://gateway.9arm.co/v1)
```

The pipeline is OpenAI-API compatible. OpenWebUI points at it (`OPENAI_API_BASE_URL=http://pipeline:8000/v1`) and never knows LiteLLM exists.

### Link reader

When the latest user message contains `http(s)://` URLs, the pipeline fetches them before calling the assistant. See [Free Self-Hosted Link Reader](link-reader.md) for behavior, supported sources, env vars, and known limits. The verifier sees the original user message + answer, not the injected source text; the OpenWebUI model surface is unchanged.

## Auth

`WEBUI_AUTH=True`, `ENABLE_SIGNUP=False`, `ENABLE_LOGIN_FORM=True`, and `ENABLE_PERSISTENT_CONFIG=False` on the `openwebui` service. Startup seeds one admin user from `OPENWEBUI_ADMIN_EMAIL` / `OPENWEBUI_ADMIN_PASSWORD`.

Browser login uses email + password. Clients with a Token tab that reject OpenWebUI API keys need a session JWT:

```bash
docker compose exec openwebui python /app/print_jwt.py
```

Paste the full `eyJ...` output. `OPENWEBUI_AUTH_KEY` is still seeded as an API key for API-compatible routes, but it is not the JWT required by stricter streaming clients.

## Models in this stack

### Sourced from LiteLLM (3, all internal — user never picks them)

| Alias        | Backed by env var              | Purpose                    |
|--------------|--------------------------------|----------------------------|
| `assistant`  | `LITELLM_ASSISTANT_MODEL`      | main answer generation     |
| `classifier` | `LITELLM_CLASSIFIER_MODEL`     | intent → skill label       |
| `verifier`   | `LITELLM_VERIFIER_MODEL`       | post-answer JSON verdict + `/compact` summaries |

All three currently point at `openai/qwen3.6-35b-a3b` through `GATEWAY_API_BASE` in `.env`. Default in `docker-compose.yml` is `openai/gpt-4o-mini`. Swap any of the three independently in `.env` without touching the pipeline code.

`/v1/models` on the pipeline returns only `assistant` (with a `name` field for the picker label) — that's why `classifier` and `verifier` stay hidden. The pipeline calls them directly via HTTP, not through the user-facing model surface.

### Sourced from OpenWebUI native skills (10, one per skill)

`openwebui/seed_skills.py` clones `prompts/skills/*.md` into OpenWebUI's native `skill` table. Each native skill starts with `PIPELINE_SKILL_ID: <skill>`. The pipeline detects one or more markers, strips the native injected prompts from the message list, and applies the canonical pipeline prompt packs once. Legacy pipe functions are removed by `openwebui/cleanup_functions.py` so they do not appear as extra models.

Adding a new skill: drop the matching `.md` in `prompts/skills/`, add the name to `VALID_SKILLS` and the classifier label regex in `pipeline/app.py`, and add the row to `openwebui/seed_skills.py`. Also set or confirm its origin tag in `openwebui/seed_skills.py`: repo-sourced skills default to `imported`, local admin-authored skills use `admin-written`, and Hermes/AI-authored admin skills use `ai-admin-written`. If a new skill appears to come from another repo, assume `imported` but ask the user to confirm.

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

| Bucket     | Skill (`@name`)         | Origin tag       | File                                    | One-liner |
|------------|-------------------------|------------------|-----------------------------------------|-----------|
| default    | `general`               | `imported`       | `prompts/skills/general.md`             | base behavior, no overlay |
| research   | `skeptical-research`    | `admin-written`  | `prompts/skills/skeptical-research.md`  | evidence-driven, citation discipline, source ranking |
| research   | `deep-research`         | `imported`       | `prompts/skills/deep-research.md`       | broad multi-source synthesis on an open topic |
| architect  | `architect`             | `imported`       | `prompts/skills/architect.md`           | system/solution design, ADRs, top-level tradeoffs |
| architect  | `architect-patterns`    | `imported`       | `prompts/skills/architect-patterns.md`  | backend component shape, layering, contracts |
| architect  | `product-design`        | `imported`       | `prompts/skills/product-design.md`      | PRD -> capability, non-goals, handoff |
| daily      | `article-writing`       | `imported`       | `prompts/skills/article-writing.md`     | long-form content, real voice, proof not adjectives |
| daily      | `content-engine`        | `imported`       | `prompts/skills/content-engine.md`      | adapt source material into platform-native content |

`prompts/assistant-system.md` is the compacted local-first/evidence-first base prompt (~570 words, terse). It lists the available skills so the user sees them in every chat reply and states the conflict-resolution rules (base prompt > skill pack; retrieved evidence > skill pack; explicit `@skill` override wins for routing only). Multiple native skill markers or multiple leading `@skill` prefixes can combine packs. Adding a new skill = drop a new `.md` in `prompts/skills/`, then update the label set in `pipeline/app.py` (`VALID_SKILLS` + the classifier system prompt in `classify_intent`) and the origin tag in `openwebui/seed_skills.py`.

### Direct skill call vs auto-classify

| User writes                       | Pipeline does                                              |
|-----------------------------------|------------------------------------------------------------|
| `@architect multi-tenant billing` | Skip classifier, use `architect` skill, strip `@architect` |
| `@architect @skeptical-research options` | Skip classifier, use both listed skill packs |
| `@skeptical-research Linear vs Jira` | Skip classifier, use `skeptical-research`, strip prefix |
| `@unknown foo`                    | Classifier runs, `unknown` prefix is dropped silently      |
| native skill `PIPELINE_SKILL_ID: architect` | Strip native prompt, use `architect` skill          |
| multiple native skill markers | Strip native prompts, use all selected skill packs |
| `compare Linear vs Jira`          | Classifier labels it, picks `skeptical-research`          |
| `design a billing system`         | Classifier labels it, picks `architect`                    |
| `summarize this article`          | Classifier labels it, picks `general` or `article-writing` |

Classifier is a single cheap call to the `classifier` alias: low temperature, returns one to three labels. Falls back to `general` on any failure (network, parse, timeout, or no label that matches `VALID_SKILLS`).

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

To toggle: Profile (bottom-left) → Settings → the relevant setting. If OpenWebUI doesn't expose a per-user toggle UI, edit the SQLite DB directly:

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
docker-compose.yml   # pipeline service; openwebui → pipeline :8000; WEBUI_AUTH=True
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
  headers={'Authorization':'Bearer '+os.environ['LITELLM_MASTER_KEY'],'Content-Type':'application/json'})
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
  headers={'Authorization':'Bearer '+os.environ['LITELLM_MASTER_KEY'],'Content-Type':'application/json'})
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

## Images / files (current behavior)

- **Images are NOT interpreted.** The pipeline forwards multimodal `messages`
  (OpenAI `content` arrays, incl. `image_url` parts) upstream unchanged, but the
  assistant model (`LITELLM_ASSISTANT_MODEL`, e.g. `qwen3.6-35b-a3b`) is
  text-only, so images are dropped/ignored by the provider.
- **Pipeline helpers read text parts only.** `_msg_text` (and therefore the
  search trigger, link reader, classifier, and compaction) extract only
  `{"type": "text"}` parts. An image-only message looks empty to them — no
  search, no routing.
- **File uploads work as text.** OpenWebUI extracts uploaded-file text and injects
  it into the message before the pipeline sees it, so file content arrives as
  plain text and flows through normally.
- **To add real vision later:** alias a vision-capable model in
  `litellm/config.yaml`, route image-containing requests to it, and make the
  text-extraction helpers tolerate image-only content.
