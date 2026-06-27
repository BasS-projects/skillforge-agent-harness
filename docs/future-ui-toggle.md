# Future: native GUI toggles (next plan)

## Why we don't have a real toggle switch today

OpenWebUI (pinned, v0.9.6) only renders per-chat toggle controls for **its own
known features** — the web_search globe, image generation, code interpreter —
driven by a model's advertised `capabilities` / `defaultFeatureIds` (see
`DEFAULT_MODEL_METADATA` in `docker-compose.yml` and `/v1/models` in
`pipeline/app.py`). You **cannot** invent an arbitrary labeled toggle (e.g.
"skill-learning", "verifier") and have the OpenWebUI frontend render a switch for
it — the frontend has no generic per-pipeline settings UI.

The toggle-reading helpers in the pipeline — `read_verifier_toggle` and
`read_skill_provenance_toggle` — look for `payload.user.metadata.*_enabled`, but
**nothing populates those fields**: OpenWebUI doesn't forward user metadata to a
custom OpenAI endpoint (and `ENABLE_FORWARD_USER_INFO_HEADERS` is off). They are
inert until a real mechanism feeds them.

## Interim approach (shipped)

Chat commands, which are always visible and need no OpenWebUI support:

- `/help` (or bare `/`) — lists commands.
- `/graph` — link to the knowledge-graph viewer.
- `/learn off|on` — per-conversation skill-learning opt-out (see
  [temp-chat.md](temp-chat.md)).

## The real GUI toggle: migrate to OpenWebUI Pipelines/Valves

To get native switches/sliders rendered in OpenWebUI's UI, the pipeline must be
re-architected onto **OpenWebUI's Pipelines plugin framework**, which exposes
`Valves` (admin-level) and `UserValves` (per-user) that the frontend renders as
real controls and round-trips back to the plugin.

Rough scope of that migration:

- Run the OpenWebUI **`pipelines`** server (separate container) and register this
  logic as a Pipeline plugin (a Python class with `pipe()` + `Valves`/`UserValves`
  Pydantic models) instead of (or in front of) the current FastAPI OpenAI endpoint.
- Map current behavior toggles to valves: `verifier_enabled`, `skill_provenance`,
  `learn` (skill-learning), `vault_rag`, etc. — each becomes a rendered control.
- Decide how it coexists with LiteLLM (Pipelines can call LiteLLM downstream).
- Per-user valves finally give real per-user settings — but per-user data
  isolation still needs identity forwarding (same blocker as per-user vault;
  see `resolve_vault_collection` in `pipeline/vault_rag.py`).

This is deferred: it's a sizable change to the request path and deployment
topology, and the chat-command approach covers the immediate need.
