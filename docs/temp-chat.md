# Temporary chats & skill-learning opt-out

## Temporary chats leave no trace — automatically

OpenWebUI's **Temporary Chat** is excluded from *all* collection (notes, vault,
knowledge graph, skill drafts, cross-conversation memory) without any special
handling, because of how the stack is wired:

1. **The live pipeline writes nothing.** `pipeline/app.py` only *reads* the vault
   (`query_vault`) to enrich context. It never persists notes/memory/skills.
2. **Every collector is km-exporter**, which ingests via OpenWebUI's
   `GET /api/v1/chats/all/db` — i.e. the **persisted** chat table only.
3. **OpenWebUI never persists a temporary chat** to that table. So a temp chat
   never reaches km-exporter → it never becomes a note, vault upload, skill
   draft, or graph node.

Nothing to disable — temp chats are excluded by never existing downstream.

### Known limitation: temp chats still *read* the vault

The pipeline receives no temp-chat signal (the request body is just
`{model, messages}`; user-info forwarding is off), so it **cannot tell** a temp
chat apart from a normal one. A temporary chat therefore still *reads* your vault
notes into context. The requirement is "don't **collect** (write) to memory",
which holds; reading is consumption, not collection. Full read-isolation would
require a signal OpenWebUI doesn't send to a custom OpenAI endpoint (and we can't
patch the pinned image).

## `/learn off` — opt a *kept* chat out of skill-learning

Different use case from temp chat:

| | Keeps the chat? | Becomes notes/vault? | Becomes a skill draft? |
|---|---|---|---|
| **Temporary Chat** | No | No | No |
| **`/learn off`** | Yes | Yes | **No** |

Send `/learn off` in a conversation you want to keep (and let it contribute
notes/vault) but **not** mine for new skill drafts. The pipeline replies with a
confirmation; the `/learn off` text persists in the saved chat, and km-exporter's
`nolearn_chat_ids()` detects it and skips that chat in `detect_skill_candidates`.

- Scope: suppresses **skill suggestion only**; note extraction is unaffected.
- A single `/learn off` anywhere in the chat opts the whole chat out.
- To get a clean slate, start a fresh conversation (`/learn on` is a no-op marker
  for clarity; the opt-out is per-chat, not toggled back mid-chat).
