# SkillForge P0–P4 Implementation Reference

How each phase works, where to find it, how to verify it, and how to extend it.

---

## P0 — Source Ledger + Typed Vault Notes

**What it does:** Every search-grounded pipeline answer carries a machine-readable ledger
block (HTML comment). km-exporter parses it to write typed vault notes with freshness metadata.

### Pipeline side (`pipeline/`)

`app.py` — `attach_source_ledger()` appends the ledger after each grounded turn:

```
<!-- skillforge-ledger
url: https://example.com/page
source_type: official_docs
checked_at: 2026-06-25T10:00:00Z
ttl_days: 90
---
url: https://news.ycombinator.com/item?id=...
source_type: community
checked_at: 2026-06-25T10:00:00Z
ttl_days: 7
-->
```

Source type inference and TTL table live in `search_rag.py` (`infer_source_type()`, `SOURCE_TTL_DAYS`).

Ledger is only appended when `used_urls` is non-empty (actual sources). Ungrounded answers get no ledger.

**Search trigger:** `should_search()` in `search_rag.py` fires on freshness-keyword regex or research
skills (`@skeptical-research`, `@deep-research`). Plain questions without those
signals do not trigger search.

### km-exporter side (`km-exporter/`)

`extractor.py`:
- `parse_ledger(text)` → list of `{url, source_type, checked_at, ttl_days}` dicts
- `strip_ledger(text)` → removes block before note body is written
- `_candidate_from_text()` uses ledger's first entry for `source_type`/`checked_at`/`ttl_days`
- Note type promoted to `source` if ledger present + URL in body; `claim` if only ledger

`writer.py`:
- `compute_freshness(candidate)` → `{expires_at, status}` from `ttl_days` + `checked_at`
- Notes written to `<vault>/<notes_dir>/<note_type>/` subfolders
- Freshness frontmatter: `source_type`, `checked_at`, `expires_at`, `status` (fresh/expiring/stale)

### Verify

```bash
# Ask a freshness question, check for ledger in response
# Then run exporter and check that typed subdirs exist with freshness frontmatter
docker compose run --rm -e KM_EXPORT_ONCE=true km-exporter
ls $OBSIDIAN_VAULT_PATH/"AI Chat KM"/source/
```

---

## P1 — Vault-Aware Pipeline Retrieval

**What it does:** The pipeline queries an OpenWebUI Knowledge collection (populated by km-exporter)
alongside web search, injecting fresh personal notes into the assistant context.

### Files

`pipeline/vault_rag.py` — `query_vault(client, query, ...)` → list of `[Vault: title]\nbody` snippets.

`pipeline/app.py` — vault context injected into `sources_text` alongside web search results.

### Configuration

| Env var | Default | Purpose |
|---|---|---|
| `VAULT_KNOWLEDGE_ID` | _(empty)_ | Knowledge collection UUID from OpenWebUI. Feature disabled when empty. |
| `VAULT_OPENWEBUI_BASE_URL` | `http://openwebui:8080` | Base URL for the Knowledge API |
| `VAULT_OPENWEBUI_API_KEY` | _(empty)_ | API key (uses pipeline's `LITELLM_MASTER_KEY` flow if blank) |
| `VAULT_MAX_RESULTS` | `3` | Max vault snippets to inject per turn |

`VAULT_RAG_ENABLED = bool(VAULT_KNOWLEDGE_ID)` — reads at import time. Restart pipeline after setting.

Stale vault notes (frontmatter `status: stale`) are filtered out at retrieval time.

### Verify

```bash
# Check enabled state
docker exec custom_chatbot-pipeline-1 python3 -c "import vault_rag; print('enabled:', vault_rag.VAULT_RAG_ENABLED)"

# With VAULT_KNOWLEDGE_ID set, ask about something in your vault:
# "What does my second brain say about LiteLLM?"
```

### Multi-user isolation (NOT enforced today)

The current instance is single-user, so the vault is **one shared collection**
(`VAULT_KNOWLEDGE_ID`) — every request sees every note. The plumbing for
per-user isolation exists but is inert:

- Exported notes carry `source_user_id` in frontmatter (from the chat's owner).
- The pipeline routes through `vault_rag.resolve_vault_collection(payload)` — the
  single seam where per-user mapping plugs in. With `VAULT_MULTI_USER` unset it
  returns the shared collection; when set it keys on `payload["user"]["id"]` and
  **fails closed** (returns `None` → no vault results) for any unresolvable identity.

To actually enforce isolation: (1) provision real OpenWebUI accounts (today there
is one shared `admin@local`), (2) set `ENABLE_FORWARD_USER_INFO_HEADERS=true` so
the pipeline receives `user.id`, (3) create per-user Knowledge collections, and
(4) set `VAULT_MULTI_USER=1` and populate `_VAULT_USER_COLLECTIONS`
(`user_id → collection_id`) in `vault_rag.py`. Until all four are done, leave
`VAULT_MULTI_USER` unset.

---

## P2 — Skill Suggestion Loop

**What it does:** After each export run, km-exporter scores sessions by note-type density.
Sessions above threshold get a draft `SKILL.md` written to `skills-pending-review/` for human review.

### Files

`km-exporter/km_exporter/suggester.py`:
- `detect_skill_candidates(candidates, written, vault, state, min_notes, min_score)` → list of `SkillCandidate`
- `write_skill_candidates(vault, pending_dir, candidates, state, manifest)` → list of draft paths
- Score weights: decision=2, source=2, claim=2, comparison=1, note=0
- Each chat is scored once per export state; re-scored after `KM_SKILL_MIN_NOTES` days

### Configuration

| Env var | Default | Purpose |
|---|---|---|
| `KM_SKILL_SUGGEST_ENABLED` | `true` | Enable/disable entirely |
| `KM_SKILL_PENDING_DIR` | `skills-pending-review` | Subdirectory under vault root |
| `KM_SKILL_MIN_NOTES` | `3` | Min notes in a session to qualify |
| `KM_SKILL_MIN_SCORE` | `3` | Min total score to qualify |

### Draft file format

```markdown
---
skillforge-skill-candidate: true
chat_id: <id>
chat_title: <title>
dominant_type: decision
structure_score: 6
---

# Skill Draft: <chat title>

Review this draft and promote to `prompts/skills/` when ready.

## Notes from this session
...
```

### Verify

```bash
docker exec custom_chatbot-km-exporter-1 python3 -c "
from km_exporter.suggester import detect_skill_candidates, write_skill_candidates
from km_exporter.extractor import NoteCandidate
import time, tempfile
from pathlib import Path

c = [NoteCandidate('id1','Decided to use LiteLLM','body',['decision'],'chat-1','Review',int(time.time()),'decision'),
     NoteCandidate('id2','Decided on vault','body',['decision'],'chat-1','Review',int(time.time()),'decision')]
with tempfile.TemporaryDirectory() as t:
    v = Path(t)
    state = {'suggested_chat_ids': []}
    found = detect_skill_candidates(c, [], v, state, min_notes=1, min_score=2)
    print('candidates:', len(found))
"
```

---

## P3 — Knowledge Graph

**What it does:** SQLite + FTS5 graph of entities extracted from vault notes.
Wikilinks added to `## Related` footer of each note. CLI for rebuild and search.

### Files

`km-exporter/km_exporter/entities.py`:
- `extract_entities(title, body, limit=8)` → `list[Entity]`
- Sources: ALLCAPS tokens (filtered by stoplist) + TitleCase bigrams + tech lexicon
- Tech lexicon: `ollama`, `litellm`, `searxng`, `openwebui`, `feynman`, `obsidian`, `chromadb`, etc.

`km-exporter/km_exporter/graph.py`:
- `GraphStore(db_path)` — opens/creates SQLite; creates FTS5 (falls back to FTS4 if needed)
- `upsert_note(note_id, title, note_type, path, source_chat_id, source_type, confidence, checked_at, expires_at, entities, body)` → list of wikilink strings
- `search(query, limit=5)` → list of `{note_id, title, path, snippet}` dicts
- `notes_for_entity(slug)` → list of note dicts
- `stale_claims(now_iso)` → claims past `expires_at`
- `rebuild_from_manifest(db_path, manifest_path)` — full rebuild from `note_written` events

### CLI

```bash
python -m km_exporter graph rebuild          # rebuild from manifest
python -m km_exporter graph query "LiteLLM"  # FTS search
```

### Graph upsert is best-effort

`writer.py` wraps `graph.upsert_note()` in `try/except` and logs a warning on failure.
Graph failures never block vault writes.

### Configuration

| Env var | Default | Purpose |
|---|---|---|
| `KM_GRAPH_ENABLED` | `true` | Enable/disable graph |
| `KM_GRAPH_DB_PATH` | `/state/skillforge-graph.db` | SQLite path inside container |
| `KM_MAX_ENTITIES_PER_NOTE` | `8` | Entity cap per note |

---

## P4 — Note Privacy

**What it does:** Suppresses OpenWebUI Knowledge upload for private notes.
Vault writes always happen.

### Signals

Two ways to mark a note private:

1. **Global**: `KM_NOTE_PRIVACY=private` in `.env` — suppresses upload for all notes
2. **Per-note**: include `#private` (any case) anywhere in the message body — suppresses upload for that note only

### Implementation

`extractor.py`:
- `NoteCandidate.private: bool = False`
- `_candidate_from_text()` sets `private=True` when `"#private" in clean.lower()`

`runner.py`:
```python
if settings.note_privacy == "private" or not settings.openwebui_knowledge_id:
    uploadable = []
else:
    private_ids = {c.note_id for c in candidates if c.private}
    uploadable = [p for p in written if not any(nid in str(p) for nid in private_ids)]
```

### Configuration

| Env var | Default | Purpose |
|---|---|---|
| `KM_NOTE_PRIVACY` | `public` | `public` or `private`. Invalid values fall back to `public`. |

---

## Adding a New Skill (for contributors)

1. Drop `prompts/skills/<name>.md` — system-prompt fragment
2. Add name to `VALID_SKILLS` in `pipeline/app.py`
3. Add label to `CLASSIFIER_LABEL_RE` in `pipeline/app.py`
4. Add to `SKILLS` list in `openwebui/seed_skills.py`
5. Reseed: `docker compose exec openwebui python /app/seed_skills.py`
6. If the skill should trigger search, add it to `should_search()` in `search_rag.py`

## Extending Source Type Inference

Edit `SOURCE_TTL_DAYS` dict and `infer_source_type()` in `pipeline/search_rag.py`.
Default TTLs: `official_docs=90`, `community=14`, `news=7`, `other=14`.
