# SkillForge — Gap Analysis & Prioritized Roadmap

**Date:** 2026-06-25
**Scope:** What is missing from the full SkillForge vision and in what order to build it
**Priority lens:** Foundation-first (structured notes + freshness before graph / skills / governance)

---

## Current State

`skillforge-chat-harness` (Phase 1) is complete. All features downstream of Phase 1 are partial or missing.

| Phase | Feature | Status | Evidence |
|---|---|---|---|
| 1 | Chat + web research + verifier + Hermes-primary | **DONE** | `pipeline/app.py`, `pipeline/search_rag.py` |
| 2 | Markdown second brain | **PARTIAL** | Notes export with basic frontmatter + tags (`km-exporter/km_exporter/writer.py:58–69`); no type separation (claims/decisions/sources), no freshness fields, no wikilinks |
| 3 | RAG over vault | **PARTIAL** | km-exporter uploads to OpenWebUI Knowledge (`runner.py:26–29`); pipeline is vault-blind; retrieval only if client manually attaches the collection |
| 4 | Knowledge graph | **MISSING** | No graph, entity, wikilink, or relation code anywhere |
| 5 | Skill lifecycle + governance | **MISSING** | Skills are static `prompts/skills/*.md`; only secret-redaction on export exists (`extractor.py:33–46`) |
| 6 | Personal sidecar | **PARTIAL** | Hermes-primary mode only |

---

## Priority Order

```
P0  Foundation: typed + freshness-stamped notes        ← next milestone
P1  Vault-aware pipeline retrieval                      depends on P0 freshness
P2  Skill suggestion → draft → review loop              stated #1 differentiator
P3  Lightweight knowledge graph                         wikilinks + SQLite FTS
P4  Private / public / team governance                  only when sharing is near-term
```

**Why this order:** Freshness must exist before vault-RAG can be trusted (P1), before claims can be flagged stale in a graph (P3), and before a skill can cite credible sources (P2). P4 only matters at export/share time, which is furthest out.

---

## P0 — Foundation Milestone (detailed)

### Goal

Every source-grounded answer produces typed, freshness-stamped notes in the Obsidian vault — organised into `claims/`, `sources/`, `decisions/`, `comparisons/`, `notes/` subfolders, with YAML frontmatter fields: `checked_at`, `expires_at`, `status`, `confidence`, `source_type`.

### Key architectural decision: freshness originates in the pipeline, not the exporter

| Option | Problem |
|---|---|
| Exporter infers freshness from prose | Only sees text after the fact; can only guess source type and fetch time |
| **Pipeline emits a source ledger** | Knows exactly what was fetched, from where, and when — at fetch time |

Pipeline wins. The exporter parses the ledger.

### P0a — Pipeline emits a source ledger

When `search_rag` or `link_reader` supply source context, append a machine-readable ledger block to the assistant turn (reusing the verifier-tag append mechanism at `pipeline/app.py:758`, `attach_verdict_tag`).

Ledger content per source:
- `url`
- `source_type` — inferred: `official_docs | community | news | other`
- `checked_at` — timestamp at fetch time
- `ttl_days` — static table by source_type (official_docs: 30, community: 7, news: 3, other: 14)

Ledger format: fenced `skillforge-ledger` block (or HTML comment) so it is machine-parseable but does not pollute the visible answer.

**Files to change:**
- `pipeline/app.py` — ledger emission after grounded turns; reuse `attach_verdict_tag` path
- `pipeline/search_rag.py` — `source_type` inference + `ttl_days` helper (pure function, small)
- `prompts/assistant-system.md` — instruct model not to echo the ledger block in prose

### P0b — km-exporter consumes the ledger

Extend the exporter to parse the ledger and write typed notes with freshness frontmatter into type-specific subfolders. Fall back to today's keyword-tag heuristics when no ledger is present (handles older chats).

Frontmatter additions:
```yaml
type: claim | source | decision | comparison | note
source_type: official_docs | community | news | other
checked_at: 2026-06-25
expires_at: 2026-07-25
status: fresh | expiring | stale
confidence: high | medium | low
```

Subfolder routing:
```
vault/
  claims/
  sources/
  decisions/
  comparisons/
  notes/        ← fallback for unclassifiable
```

**Files to change:**
- `km-exporter/km_exporter/extractor.py` — ledger parser; promote existing signal detection (`decision`, `preference`, `source-link` tags) to a `type` field; `redact_secrets` unchanged
- `km-exporter/km_exporter/writer.py` — type field, freshness frontmatter (`checked_at`, `expires_at`, `status`, `confidence`), subfolder routing

### Hermes path — no extra work required

Verified against `pipeline/app.py`:

- All pre-call enrichment (link_reader, search_rag, skill injection, compaction) runs **before** the model branch at lines 633–701. Both `hermes-agent` and `assistant` paths receive identical sources + system prompt.
- Post-call appends are shared and unconditional: verifier tags attach at line 758 (`attach_verdict_tag`) after both paths converge. The ledger append reuses this exact mechanism → **Hermes covered automatically**.
- Both paths force `stream: False` and buffer the full response (`app.py:330`), so appends land correctly.
- Hermes chats still flow OpenWebUI → pipeline → OpenWebUI DB, so km-exporter (P0b) captures them.
- Hermes's own memory / skill-learning loop is Phase 6 — out of scope for P0.

### Out of scope for P0

- Vault retrieval in the pipeline (P1)
- Knowledge graph or wikilinks (P3)
- Skill drafting or review (P2)
- Private/public governance tiers (P4)
- Adaptive/learned TTL — static per-source-type table is sufficient

---

## P1 — Vault-Aware Pipeline Retrieval (outline)

Make the pipeline itself query the exported vault before/alongside live web search, so the assistant answers from the user's second brain without requiring the client to manually attach the Knowledge collection.

Dependencies: P0 (freshness fields needed to filter stale notes at retrieval time).

Mechanism candidates:
- Pipeline calls OpenWebUI Knowledge search API directly (low infra cost; reuses existing upload path)
- Pipeline queries the vault Markdown directly via embedded SQLite FTS (more local-only, no OpenWebUI dep)

Decision deferred to P1 brainstorm.

---

## P2 — Skill Suggestion Loop (outline)

After each session, detect whether the conversation pattern matches a reusable workflow, draft a `SKILL.md` candidate, and queue it for user review/approval.

Dependencies: P0 (typed notes surface "this was a comparison" or "this was a deep-research session" explicitly, making skill-candidate detection easier).

Vision plan section 9 (lines 83–88): manual curated → suggest → draft → review → approve → export.

---

## P3 — Lightweight Knowledge Graph (outline)

Add wikilinks (`[[entity]]`) to vault notes, build a SQLite entity/claim/source relation table, and use it to route retrieval and flag stale/contradicted claims.

Start with Markdown wikilinks + SQLite FTS. Kuzu/Neo4j only if throughput demands it (vision_plan.md decision #7).

Dependencies: P0 typed notes (entities need a typed base to connect to), P1 vault retrieval (graph-guided retrieval only useful once pipeline can hit the vault).

---

## P4 — Governance (outline)

Private/public/team skill separation, export sanitization, approval workflow, skill trust levels.

Only relevant when skill sharing is a near-term activity. The secret-redaction in `km-exporter/km_exporter/extractor.py:33–46` is the current placeholder; P4 builds on it.

---

## Verification for P0

### Unit / integration tests

```bash
# Pipeline tests
uv run --project pipeline pytest pipeline/tests
# Add: ledger emitted on grounded turn; absent on ungrounded turn
# Add: ledger block not visible in user-facing response delta
# Add: source_type inference + ttl_days per type

# Exporter tests
uv run --with pytest --with requests pytest km-exporter/tests
# Add: ledger parsed → typed note in correct subfolder with freshness frontmatter
# Add: no-ledger chat falls back to heuristic tag note
# Add: secret redaction still applied after typing
```

### End-to-end

1. Ask a freshness-sensitive question in OpenWebUI (e.g. "What is the latest release of LiteLLM?")
2. Confirm the assistant reply contains no visible ledger block
3. Run one export: `docker compose run --rm -e KM_EXPORT_ONCE=true km-exporter`
4. Check vault: a note should exist under `sources/` or `claims/` with `checked_at`, `expires_at`, `source_type` in frontmatter
