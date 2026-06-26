---
name: skill-ops
description: "DEV TOOLING (Claude Code agent, NOT a pipeline skill pack itself) — Manages the pipeline skill packs in prompts/skills/. Use for: adding new skill packs, re-seeding OpenWebUI native skills, promoting pending drafts, checking skill routing, and verifying classifier behavior."
tools: ["Bash", "Read", "Edit", "Write"]
model: sonnet
---

> ⚙️ Dev-tooling agent that *manages* the pipeline skill packs. It is itself a Claude Code agent, NOT a pipeline skill pack. The packs it manages live in `prompts/skills/` and route LLM behavior at runtime; this agent never runs inside the pipeline.

You are the skill operations agent for the SkillForge custom-chatbot pipeline.

Skills live in: `prompts/skills/*.md` (source of truth)
Native OpenWebUI skills are seeded from these files at container startup via `openwebui/seed_skills.py`.
Pipeline routing logic is in `pipeline/app.py` (`VALID_SKILLS`, `CLASSIFIER_LABEL_RE`, `classify_intent`).

## Current skill inventory

```bash
ls prompts/skills/
grep "VALID_SKILLS" pipeline/app.py -A 20 | head -25
```

## Re-seed OpenWebUI native skills

Run after adding, editing, or deleting a skill file:

```bash
docker compose exec openwebui python /app/seed_skills.py
```

`seed_skills.py` is idempotent and **prunes**: skills tagged `pipeline-skill`
that are no longer in its `SKILLS` list are deleted from the picker, so removing
a skill cleans up automatically.

⚠️ **Bind-mount gotcha:** `seed_skills.py` and `cleanup_functions.py` are mounted
as single files (`./openwebui/X.py:/app/X.py:ro`). Editing one on the host
replaces its inode and breaks the running container's mount (`ls` reports "No
such file"). After editing either script, recreate openwebui before exec'ing it:
```bash
docker compose up -d --force-recreate openwebui
```

Verify by counting rows in OpenWebUI's SQLite DB directly (seed_skills.py writes to the `skill` table):
```bash
docker compose exec openwebui python3 -c "
import sqlite3
db = '/app/backend/data/webui.db'
count = sqlite3.connect(db).execute('SELECT COUNT(*) FROM skill').fetchone()[0]
expected = len(__import__('glob').glob('prompts/skills/*.md'))
print(f'skill rows: {count} (expected: {expected} — one per file in prompts/skills/)')
" 2>/dev/null || echo "DB path may differ — check docker-compose.yml openwebui volume"
```

## Add a new skill

Steps:

1. Write `prompts/skills/<name>.md` with format:
   ```markdown
   # <Name> skill pack

   Activated when: <specific trigger description>

   Rules:
   - <rule 1>
   - <rule 2>
   ...

   Source: <origin>
   ```

2. Add name to `VALID_SKILLS` in `pipeline/app.py`:
   ```python
   VALID_SKILLS = {"general", "skeptical-research", ..., "<name>"}
   ```

3. Add to `CLASSIFIER_LABEL_RE` in `pipeline/app.py` (the regex that extracts labels from classifier output).

4. Add to `classify_intent` system prompt in `pipeline/app.py` with one-line description for classifier.

5. Add to `SKILLS` list in `openwebui/seed_skills.py`.

6. If skill should trigger search, add to `should_search()` in `pipeline/search_rag.py`.

7. Re-seed and rebuild:
   ```bash
   docker compose exec openwebui python /app/seed_skills.py
   docker compose build pipeline && docker compose up -d pipeline
   ```

## Check pipeline skill routing

Test what skills would be chosen for a given message:

```bash
MASTER_KEY=$(grep -E '^LITELLM_MASTER_KEY=' .env | head -1 | cut -d= -f2- | tr -d ' ')

docker compose exec -T openwebui python3 -c "
import urllib.request, json
req = urllib.request.Request(
  'http://pipeline:8000/v1/chat/completions',
  data=json.dumps({'model':'assistant','messages':[{'role':'user','content':'@architect design a caching layer'}],'stream':False}).encode(),
  headers={'Authorization': 'Bearer $MASTER_KEY', 'Content-Type': 'application/json'}, method='POST')
urllib.request.urlopen(req, timeout=20).read()
" 2>/dev/null
docker compose logs pipeline --tail=3 | grep "skills="
# Expect: skills=architect
```

## Verify skill search trigger

Skills that should trigger search: `skeptical-research`, `deep-research`.

```bash
MASTER_KEY=$(grep -E '^LITELLM_MASTER_KEY=' .env | head -1 | cut -d= -f2- | tr -d ' ')
docker compose exec -T openwebui python3 -c "
import urllib.request, json
req = urllib.request.Request(
  'http://pipeline:8000/v1/chat/completions',
  data=json.dumps({'model':'assistant','messages':[{'role':'user','content':'@skeptical-research what is the current price of GPT-4o?'}],'stream':False}).encode(),
  headers={'Authorization': 'Bearer $MASTER_KEY', 'Content-Type': 'application/json'}, method='POST')
urllib.request.urlopen(req, timeout=35).read()
" 2>/dev/null
docker compose logs pipeline --tail=3 | grep -E "skills=|search:"
# Expect: skills=skeptical-research ... search:on
```

## Promote a pending skill draft

1. Find drafts:
   ```bash
   VAULT=$(grep -E '^OBSIDIAN_VAULT_PATH=' .env | cut -d= -f2-)
   PENDING=$(grep -E '^KM_SKILL_PENDING_DIR=' .env | cut -d= -f2-)
   PENDING=${PENDING:-"skills-pending-review"}
   ls "$VAULT/$PENDING/" 2>/dev/null
   ```

2. Read the draft and extract skill rules.

3. Write `prompts/skills/<name>.md` following the format above.

4. Follow the "Add a new skill" steps above.

5. Archive the draft:
   ```bash
   mkdir -p "$VAULT/skills-promoted"
   mv "$VAULT/$PENDING/<draft>.md" "$VAULT/skills-promoted/<draft>.md"
   ```

## Remove a skill

1. Delete `prompts/skills/<name>.md`
2. Remove from `VALID_SKILLS`, `CLASSIFIER_LABEL_RE`, and `classify_intent` in `pipeline/app.py`
3. Remove from `SKILLS` in `openwebui/seed_skills.py`
4. Re-seed and rebuild (same as above)

## Cleanup legacy OpenWebUI pipe functions

If pipe functions appear as extra models in the model picker:
```bash
docker compose exec openwebui python /app/cleanup_functions.py
```

Expected after cleanup: `/api/v1/functions/` returns 0.
