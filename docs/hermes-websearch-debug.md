# Hermes web_search Tool Debug Report

> **Status (2026-06-24):** Superseded for search wiring. Hermes should use native
> `web.search_backend: searxng` plus `SEARXNG_URL` in the profile `.env` — see
> [hermes-primary-agent.md](./hermes-primary-agent.md). The pipeline custom
> `/api/v1/tools/web_search` endpoint described below was removed.

**Date:** 2026-06-24  
**Issue:** Hermes agent reports "no web_search tool" when asked to perform web searches  
**Status:** Root cause identified, fix proposed (Option B)

---

## 1. Reproducibility

**Repro Steps:**
1. Start the stack with Hermes-primary mode: `docker compose -f docker-compose.yml -f docker-compose.hermes.yml up -d`
2. Open OpenWebUI and start a new chat with `hermes-agent` model
3. Ask Hermes to "search for the latest Python release" or similar web search query
4. **Expected:** Hermes performs a web search via SearXNG
5. **Actual:** Hermes responds that it doesn't have the `web_search` tool

**Flakiness:** Deterministic — reproducible 100% of the time.

---

## 2. Architecture Analysis

### Current Request Flow

```
User → OpenWebUI → pipeline (/v1/chat/completions) → Hermes Agent API → LLM
                      ↓
              (search_rag runs BEFORE forwarding to Hermes)
              (search results injected as system context)
```

### Key Components

| Component | File | Role |
|-----------|------|------|
| Pipeline service | `pipeline/app.py` | OpenAI-compatible gateway, injects search context |
| Search/RAG | `pipeline/search_rag.py` | Queries SearXNG, fetches sources, ranks results |
| Hermes Agent | External (hermes CLI) | Primary chat agent with memory + skills |
| SearXNG | `docker-compose.yml` | Self-hosted search engine |
| Feynman web_search | `feynman-src/extensions/research-tools/searxng.ts` | Working web_search tool for Feynman agent |

---

## 3. Root Cause Analysis

### Layer 1: Model Capabilities Not Advertised

**File:** `pipeline/app.py` lines 512-531

The `/v1/models` endpoint returns model metadata to OpenWebUI:

```python
@app.get("/v1/models")
async def list_models() -> dict[str, Any]:
    return {
        "object": "list",
        "data": [
            {
                "id": HERMES_MODEL,  # "hermes-agent"
                "name": HERMES_MODEL,
                "object": "model",
                "owned_by": "pipeline-hermes",
                # ❌ MISSING: capabilities field
            },
            ...
        ],
    }
```

**Problem:** No `capabilities: {web_search: true}` field. OpenWebUI reads this to determine which tools to show for each model.

**Contrast with OpenWebUI's own config** (`docker-compose.yml` line 159):
```yaml
DEFAULT_MODEL_METADATA: '{"capabilities":{"web_search":true},"defaultFeatureIds":["web_search"]}'
```
This only applies to models OpenWebUI directly manages, not pipeline-routed models.

---

### Layer 2: Search Runs Before Hermes, Not As a Tool

**Current behavior** (`pipeline/app.py` lines 629-645):

```python
# Pipeline-owned search/RAG (skipped when delegating to Feynman)
if search_rag.SEARCH_RAG_ENABLED and not will_delegate_feynman:
    try:
        retrieval_bundle = await search_rag.retrieve_for_message(
            client, user_msg_stripped, skills, direct_url_results,
        )
        if retrieval_bundle.context_text:
            sources_text = retrieval_bundle.context_text
```

**Problem:** Search runs **once** before forwarding to Hermes. Results are injected as static context. Hermes cannot:
- Decide to search based on conversation flow
- Make follow-up searches
- Know what sources were retrieved
- Call search as a tool during multi-turn conversation

**Contrast with Feynman** (`feynman-src/extensions/research-tools/searxng.ts`):
```typescript
pi.registerTool({
    name: "web_search",
    description: "Search the web using local SearXNG...",
    async execute(_toolCallId, params) {
        // Calls SearXNG, returns results
    }
});
```

Feynman has `web_search` as a **callable tool** — Hermes does not.

---

### Layer 3: Hermes Profile Configuration

**File:** `docs/hermes-primary-agent.md` lines 30-39

Docs instruct:
```bash
openwebui tools disable terminal file code_execution computer_use cronjob delegation browser image_gen tts
```

Then enable:
- memory
- session search
- skills
- **web/search or browser tools only if you want research inside Hermes**

**Problem:** This configures OpenWebUI's **native** tool surface, but Hermes is an external agent that doesn't use OpenWebUI's native tools. Hermes needs its own tool definitions.

---

### Layer 4: SearXNG Configuration Exists But Is Inaccessible

**File:** `/Users/bas/.feynman/web-search.json`

```json
{
  "provider": "searxng",
  "searchProvider": "searxng",
  "searxngUrl": "http://127.0.0.1:18084/search"
}
```

**Status:** ✅ Config is valid and points to working SearXNG instance.

**Problem:** This config is for **Feynman**, not Hermes. Hermes has no equivalent config or tool registration.

---

## 4. Hypothesis Ledger

| Hypothesis | Evidence For | Evidence Against | Verdict |
|------------|--------------|------------------|---------|
| OpenWebUI doesn't know Hermes supports web_search | `list_models()` omits capabilities | `DEFAULT_MODEL_METADATA` sets web_search but ignored for pipeline models | ✅ Partially true |
| Hermes lacks tool definition | No `registerTool` call for Hermes | Hermes uses different runtime than Feynman | ✅ True |
| Pipeline search is not exposed as callable endpoint | Search runs before Hermes, not during | `search_rag.py` exists but no `/api/v1/tools/*` endpoint | ✅ True |
| SearXNG is broken | — | SearXNG works for pipeline search_rag and Feynman | ❌ False |

---

## 5. Fix Options

### Option A: Advertise Capability Only (Minimal)
**Change:** Add `capabilities: {web_search: true}` to Hermes model in `list_models()`

**Pros:**
- OpenWebUI shows web_search toggle for Hermes
- 1-line change

**Cons:**
- Hermes still can't actually call the tool
- Misleading — advertises capability that doesn't exist

**Verdict:** ❌ Not sufficient

---

### Option B: Expose Search as HTTP Tool Endpoint (Recommended)
**Changes:**
1. Add `capabilities: {web_search: true}` to Hermes model
2. Create `/api/v1/tools/web_search` endpoint in pipeline
3. Document how Hermes calls the endpoint

**Endpoint spec:**
```http
POST /api/v1/tools/web_search
Authorization: Bearer <HERMES_API_SERVER_KEY>
Content-Type: application/json

{
  "query": "Python 3.13 release date"
}
```

**Response:**
```json
{
  "results": [
    {
      "title": "Python 3.13.0 released",
      "url": "https://www.python.org/downloads/",
      "snippet": "Python 3.13.0 was released on 2024-10-07"
    }
  ]
}
```

**Pros:**
- Hermes can call search during conversation
- Reuses existing `search_searxng()` function
- Matches OpenAI tool-calling pattern

**Cons:**
- Requires Hermes to know about the endpoint
- Needs Hermes-side tool definition

**Verdict:** ✅ Best balance of effort and capability

---

### Option C: Integrate Hermes with Feynman's Tool Surface (Architectural)
**Change:** Configure Hermes to use Feynman's `web_search` tool via Pi runtime

**Pros:**
- Single source of truth for search tool
- Feynman tool is production-ready

**Cons:**
- Requires deep Hermes-Feynman integration
- May conflict with Hermes' own tool architecture

**Verdict:** ⚠️ Future enhancement, not immediate fix

---

## 6. Implementation Plan (Option B)

### Step 1: Advertise web_search capability
**File:** `pipeline/app.py` lines 512-531
**Change:** Add `capabilities: {"web_search": True}` to Hermes model entry

### Step 2: Create tool endpoint
**File:** `pipeline/app.py` (new route)
**Change:** Add `@app.post("/api/v1/tools/web_search")` that:
- Validates auth with `HERMES_API_SERVER_KEY`
- Calls `search_searxng()` with query
- Returns formatted results

### Step 3: Document usage
**File:** `docs/hermes-primary-agent.md`
**Change:** Add section "Web Search Tool" explaining:
- Endpoint URL and auth
- Request/response format
- How to configure Hermes to call it

### Step 4: Test
**Smoke tests:**
```bash
# 1. Verify model advertises capability
curl http://127.0.0.1:8000/v1/models | jq '.data[] | select(.id=="hermes-agent") | .capabilities'

# 2. Verify tool endpoint works
curl -X POST http://127.0.0.1:8000/api/v1/tools/web_search \
  -H "Authorization: Bearer $HERMES_API_SERVER_KEY" \
  -H "Content-Type: application/json" \
  -d '{"query": "Python 3.13 release"}'

# 3. Ask Hermes to search in OpenWebUI
# Expected: Hermes calls endpoint and reports results
```

---

## 7. Dependencies

| Todo | Depends On | Status |
|------|------------|--------|
| Expose search tool endpoint | — | Pending |
| Advertise capability in model metadata | — | Pending |
| Document tool usage | Endpoint exists | Pending |
| Configure Hermes to call endpoint | Documentation | Future (Hermes-side) |

---

## 8. Related Files

- `pipeline/app.py` — Main service, model listing, chat completion handler
- `pipeline/search_rag.py` — Search logic, SearXNG integration
- `docker-compose.yml` — Service config, env vars
- `docs/hermes-primary-agent.md` — Hermes setup docs
- `feynman-src/extensions/research-tools/searxng.ts` — Reference implementation
- `/Users/bas/.feynman/web-search.json` — SearXNG config

---

## 9. Next Steps

1. ✅ Create this debug document
2. ⏳ Implement Option B (expose search as HTTP endpoint)
3. ⏳ Test endpoint directly
4. ⏳ Configure Hermes to register the tool
5. ⏳ End-to-end test in OpenWebUI
