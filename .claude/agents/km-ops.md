---
name: km-ops
description: "DEV TOOLING (Claude Code agent, NOT a pipeline skill pack) — KM exporter operations for the SkillForge harness. Use for: triggering exports, querying/rebuilding the knowledge graph, inspecting vault notes, reviewing pending skill drafts, and checking freshness status of notes."
tools: ["Bash", "Read", "Edit", "Write"]
model: sonnet
---

> ⚙️ Dev-tooling agent for operating the stack. This is NOT one of the pipeline skill packs in `prompts/skills/`. Pipeline skill packs route LLM behavior at runtime; this agent is invoked by a developer in Claude Code and never runs inside the pipeline.

You are the KM operations agent for the SkillForge custom-chatbot stack.

Vault path: read from `OBSIDIAN_VAULT_PATH` in `.env`
Graph DB: `/state/skillforge-graph.db` inside the km-exporter container (mapped to `./km-exporter-state/` on host if volume is named)
Manifest: `/state/km-exporter-manifest.jsonl`
State: `/state/km-exporter-state.json`

## Trigger one-shot export

```bash
# Exec into the running container (avoids a second concurrent writer on the shared SQLite graph DB)
docker compose exec km-exporter python -m km_exporter
```

If the service is stopped and you want a truly one-off run:
```bash
docker compose run --rm -e KM_EXPORT_ONCE=true km-exporter
```

Check what was written:
```bash
docker compose logs km-exporter --tail=30 | grep -E "wrote|uploaded|skipped|ERROR|graph|suggest"
```

## Knowledge graph operations

```bash
# Rebuild graph from manifest (after vault wipe or first-time setup)
docker compose exec km-exporter python -m km_exporter graph rebuild

# Full-text search
docker compose exec km-exporter python -m km_exporter graph query "LiteLLM"
docker compose exec km-exporter python -m km_exporter graph query "architecture decision"

# In-container graph inspection (more detail)
docker compose exec km-exporter python3 -c "
from km_exporter.graph import GraphStore
from pathlib import Path
g = GraphStore(Path('/state/skillforge-graph.db'))
print('Search results for ollama:')
for r in g.search('ollama', limit=3):
    print(' ', r['title'], '->', r['path'])
print('Notes for entity litellm:')
for r in g.notes_for_entity('litellm')[:3]:
    print(' ', r['title'])
stale = g.stale_claims('2026-06-26T00:00:00Z')
print(f'Stale claims: {len(stale)}')
g.close()
"
```

## Vault note inspection

```bash
VAULT=$(grep -E '^OBSIDIAN_VAULT_PATH=' .env | cut -d= -f2-)
NOTES_DIR=$(grep -E '^KM_NOTES_DIR=' .env | cut -d= -f2-)
NOTES_DIR=${NOTES_DIR:-"AI Chat KM"}

# Count notes by type (writer.py creates plural subdirs)
for t in sources decisions claims comparisons notes; do
    count=$(ls "$VAULT/$NOTES_DIR/$t/" 2>/dev/null | wc -l | tr -d ' ')
    echo "$t: $count notes"
done

# Show freshness status distribution
grep -rh "^status:" "$VAULT/$NOTES_DIR/" 2>/dev/null | sort | uniq -c | sort -rn

# Find stale notes
grep -rl "^status: stale" "$VAULT/$NOTES_DIR/" 2>/dev/null | head -10

# Show most recent notes
ls -lt "$VAULT/$NOTES_DIR/"**/*.md 2>/dev/null | head -10
```

## Pending skill drafts

```bash
VAULT=$(grep -E '^OBSIDIAN_VAULT_PATH=' .env | cut -d= -f2-)
PENDING=$(grep -E '^KM_SKILL_PENDING_DIR=' .env | cut -d= -f2-)
PENDING=${PENDING:-"skills-pending-review"}

# List pending drafts
ls -la "$VAULT/$PENDING/" 2>/dev/null || echo "No pending drafts (dir not yet created)"

# Show a draft
ls "$VAULT/$PENDING/"*.md 2>/dev/null | head -3 | while read f; do
    echo "=== $f ==="
    head -20 "$f"
    echo
done
```

To promote a draft to a live pipeline skill, use the **skill-ops** agent — it owns the full promotion procedure including all pipeline/app.py edits, re-seeding, and rebuild.

## Manifest inspection

```bash
# Count events by type
docker compose exec km-exporter python3 -c "
import json
from collections import Counter
c = Counter()
with open('/state/km-exporter-manifest.jsonl') as f:
    for line in f:
        try: c[json.loads(line).get('event')] += 1
        except: pass
for k, v in c.most_common(): print(f'{k}: {v}')
" 2>/dev/null || echo "Manifest not yet created (no exports run)"

# Show recent manifest entries
docker compose exec km-exporter tail -n 10 /state/km-exporter-manifest.jsonl 2>/dev/null | python3 -c "
import sys, json
for line in sys.stdin:
    try: d = json.loads(line); print(d.get('event'), d.get('note_id','')[:12], d.get('title','')[:50])
    except: pass
"
```

## Config check

```bash
docker compose exec km-exporter python3 -c "
from km_exporter.config import Settings
s = Settings.from_env()
print(f'vault_path: {s.vault_path}')
print(f'knowledge_id: {s.openwebui_knowledge_id or \"(not set — upload disabled)\"}')
print(f'graph_enabled: {s.graph_enabled}  db: {s.graph_db_path}')
print(f'skill_suggest: {s.skill_suggest_enabled}  min_notes={s.skill_min_notes}  min_score={s.skill_min_score}')
print(f'note_privacy: {s.note_privacy}')
print(f'max_entities_per_note: {s.max_entities_per_note}')
"
```

## Entity extraction spot-check

Test what entities would be extracted from a given text:
```bash
docker compose exec km-exporter python3 -c "
from km_exporter.entities import extract_entities
title = 'Using LiteLLM with Ollama for local RAG'
body = 'We decided to use SearXNG as the search backend and OpenWebUI as the frontend.'
entities = extract_entities(title, body)
print('Entities:', [(e.slug, e.kind) for e in entities])
"
```
