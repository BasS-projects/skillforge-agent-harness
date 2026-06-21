# OpenWebUI Models

Current user-facing model surface. See `docs/pipeline-architecture.md` for the full request flow.

## Current model surface

OpenWebUI should show one tracked model from this stack:

| Model | Origin | Purpose |
|-------|--------|---------|
| `assistant` | `pipeline/app.py` `/v1/models` | User-facing chat model; pipeline handles skills, classifier, verifier, and compaction. |

LiteLLM still exposes 3 internal aliases, but OpenWebUI does not list them directly:

| Alias | Backed by env var | Purpose |
|-------|-------------------|---------|
| `assistant` | `LITELLM_ASSISTANT_MODEL` | Main answer generation |
| `classifier` | `LITELLM_CLASSIFIER_MODEL` | Intent to one to three skill labels |
| `verifier` | `LITELLM_VERIFIER_MODEL` | Post-answer verdicts and compaction summaries |

## Skills are not models

The 10 skill packs are native OpenWebUI skills plus pipeline prompt packs, not model entries. Startup removes the legacy OpenWebUI pipe functions from the `function` table so they do not show as extra models.

Expected OpenWebUI surface:

```text
/api/v1/functions/ -> 0
/api/v1/skills/    -> 10
/api/models        -> assistant plus any manual admin models
```

Each seeded native skill has `pipeline-skill` plus one origin tag in `meta.tags`. Existing repo-sourced skills are tagged `imported`, `skeptical-research` is tagged `admin-written`, and future Hermes/AI-authored admin skills should be tagged `ai-admin-written`.

Conduit uses OpenWebUI as an OpenAI-compatible chat server and does not render OpenWebUI's native skill picker. In Conduit, call skills with text prefixes, for example:

```text
@architect @skeptical-research compare these options
```

## Admin-only `arena-model`

| Alias   | Origin                                             |
|---------|----------------------------------------------------|
| `arena-model` | Added via OpenWebUI Admin UI → Settings → Models |

Persists in OpenWebUI's SQLite DB inside the `openwebui-data` Docker volume. Survives restarts. Lost on `docker compose down -v`. Not in any tracked file.

### How to find what `arena` points at

1. Open `http://<OPENWEBUI_BIND_ADDR>:<OPENWEBUI_PORT>`.
2. Log in as the first/owner account.
3. Click the profile icon (bottom-left) → **Admin Panel** → **Settings** → **Models**.
4. Look for the `arena-model` row. It shows the base URL, model id, and API key source.

To version-control it:
- `litellm/config.yaml` → new `model_name: arena` entry
- `.env.example` → new `LITELLM_ARENA_MODEL=...` and any new keys
- `docker-compose.yml` → pass the new env var into the `litellm` service

Note: if `arena` is moved into LiteLLM, it will appear in `/v1/models`. To keep it admin-only, leave it in OpenWebUI's admin DB.

## See also

- `README.md` — operator-facing usage and smoke checks.
- `CODEMAP.md` — repository map and source-of-truth pointers.
- `docs/pipeline-architecture.md` — current flow, skill packs, classifier, verifier, tag, toggle.
- `prompts/assistant-system.md` — base system prompt applied to every turn.
- `prompts/verifier.md` — verifier system prompt.
- `prompts/skills/` — one `.md` per skill.
- `litellm/config.yaml` — current 3-alias setup (`assistant`, `classifier`, `verifier`).
- `pipeline/app.py` — pipeline service code.
