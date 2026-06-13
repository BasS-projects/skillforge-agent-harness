# OpenWebUI Models — Findings

Historical snapshot. The user-facing model surface changed since this file was written — see `docs/pipeline-architecture.md` for the current flow.

## What changed

Previously the user saw 4 aliases in the OpenWebUI picker: `chat-small`, `chat-research`, `chat-coding`, `verifier`. The user had to pick the right one; wrong pick = wrong behavior. All four aliased the same backend model.

Now the user sees 1 model: `assistant`. A new `pipeline/` service handles skill routing, classifier, and verifier in the background. LiteLLM now exposes 3 internal aliases (`assistant`, `classifier`, `verifier`); `classifier` and `verifier` are hidden from the user picker.

## Historical model surface (kept for reference, no longer in code)

| Alias            | Backed by env var                  | Status    |
|------------------|------------------------------------|-----------|
| `chat-small`     | `LITELLM_CHAT_SMALL_MODEL`         | removed   |
| `chat-research`  | `LITELLM_CHAT_RESEARCH_MODEL`      | removed   |
| `chat-coding`    | `LITELLM_CHAT_CODING_MODEL`        | removed   |
| `verifier`       | `LITELLM_VERIFIER_MODEL`           | kept (now internal) |

The skill-specific behavior of `chat-research` and `chat-coding` moved into `prompts/skills/{research,code}.md` and is now applied by the pipeline based on classifier output or `@skill` prefix.

## Admin-only `arena` model (still relevant)

| Alias   | Origin                                             |
|---------|----------------------------------------------------|
| `arena` | Added via OpenWebUI Admin UI → Settings → Models  |

Persists in OpenWebUI's SQLite DB inside the `openwebui-data` Docker volume. Survives restarts. Lost on `docker compose down -v`. Not in any tracked file.

### How to find what `arena` points at

1. Open `http://<OPENWEBUI_BIND_ADDR>:<OPENWEBUI_PORT>`.
2. Log in as the first/owner account.
3. Click the profile icon (bottom-left) → **Admin Panel** → **Settings** → **Models**.
4. Look for the `arena` row. It shows the base URL, model id, and API key source.

To version-control it:
- `litellm/config.yaml` → new `model_name: arena` entry
- `.env.example` → new `LITELLM_ARENA_MODEL=...` and any new keys
- `docker-compose.yml` → pass the new env var into the `litellm` service

Note: if `arena` is moved into LiteLLM, it will appear in `/v1/models`. To keep it admin-only, leave it in OpenWebUI's admin DB.

## See also

- `docs/pipeline-architecture.md` — current flow, skill packs, classifier, verifier, tag, toggle.
- `prompts/assistant-system.md` — base system prompt applied to every turn.
- `prompts/verifier.md` — verifier system prompt.
- `prompts/skills/` — one `.md` per skill (`general`, `research`, `code`).
- `litellm/config.yaml` — current 3-alias setup (`assistant`, `classifier`, `verifier`).
- `pipeline/app.py` — pipeline service code.
