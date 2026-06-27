"""Vault RAG: query an OpenWebUI Knowledge collection for personal notes.

Module-level constants are read from env at import time (same pattern as search_rag.py).
Call query_vault() to retrieve formatted vault snippets for injection into context.
"""

from __future__ import annotations

import logging
import os
import re

import httpx

log = logging.getLogger(__name__)

# --- Configuration -----------------------------------------------------------

VAULT_OPENWEBUI_BASE_URL = os.environ.get("VAULT_OPENWEBUI_BASE_URL", "http://openwebui:8080").rstrip("/")
VAULT_OPENWEBUI_API_KEY = os.environ.get("VAULT_OPENWEBUI_API_KEY", "")
VAULT_KNOWLEDGE_ID = os.environ.get("VAULT_KNOWLEDGE_ID", "")
VAULT_MAX_RESULTS = int(os.environ.get("VAULT_MAX_RESULTS", "3"))
VAULT_RAG_ENABLED = bool(VAULT_KNOWLEDGE_ID)

# Per-user isolation switch. Off (default): single shared collection — correct
# for a single-user instance. On: vault is keyed on the requesting user's id.
VAULT_MULTI_USER = os.environ.get("VAULT_MULTI_USER", "").lower() in ("1", "true", "yes")
# user_id -> collection_id. Empty until real OpenWebUI accounts are provisioned;
# while empty in multi-user mode every lookup misses and resolve_vault_collection
# returns None (fail closed). Populate when per-user collections exist.
_VAULT_USER_COLLECTIONS: dict[str, str] = {}


def resolve_vault_collection(payload: dict) -> str | None:
    """Pick the vault collection id for a request — the single per-user seam.

    Single-user (default): the shared ``VAULT_KNOWLEDGE_ID``.

    Multi-user (``VAULT_MULTI_USER`` set): keyed on ``payload["user"]["id"]``.
    **Fail closed** — an unresolvable identity (no forwarded user, or no mapping
    entry) returns ``None`` so :func:`query_vault` yields ``[]``. Never falls
    back to a shared collection: a mapping miss must not leak another user's
    notes. Upgrade path: provision accounts + set ``ENABLE_FORWARD_USER_INFO_HEADERS``
    in OpenWebUI + per-user collections, then populate ``_VAULT_USER_COLLECTIONS``.
    """
    if not VAULT_MULTI_USER:
        return VAULT_KNOWLEDGE_ID or None
    user = payload.get("user")
    uid = user.get("id") if isinstance(user, dict) else None
    if not uid:
        return None
    return _VAULT_USER_COLLECTIONS.get(str(uid))

# --- Internals ---------------------------------------------------------------

_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?", re.DOTALL)
_TITLE_FRONTMATTER_RE = re.compile(r"^title:\s*(.+)$", re.MULTILINE | re.IGNORECASE)
_H1_RE = re.compile(r"^#\s+(.+)$", re.MULTILINE)


def _parse_title(content: str, fallback: str) -> str:
    """Extract a display title from note content.

    Priority (per spec):
    1. First ``# Heading`` line anywhere in the document.
    2. ``title:`` field in YAML frontmatter.
    3. ``fallback`` (typically the filename).
    """
    h1_match = _H1_RE.search(content)
    if h1_match:
        return h1_match.group(1).strip()

    fm_match = _FRONTMATTER_RE.match(content)
    if fm_match:
        title_match = _TITLE_FRONTMATTER_RE.search(fm_match.group(1))
        if title_match:
            return title_match.group(1).strip()

    return fallback


def _strip_frontmatter(content: str) -> str:
    """Remove the leading YAML frontmatter block (``---`` … ``---``) if present."""
    return _FRONTMATTER_RE.sub("", content).lstrip("\n")


# OpenWebUI serializes streamed reasoning_content as <details type="reasoning">…
# </details> in saved chats; older vault notes captured that HTML. Strip it from
# retrieved notes so it can't pollute the injected context or the citation title.
_REASONING_RE = re.compile(
    r'<details\b[^>]*\btype=(?:"|\')?reasoning\b.*?</details>',
    re.DOTALL | re.IGNORECASE,
)


def _strip_reasoning(content: str) -> str:
    return _REASONING_RE.sub("", content).strip()


def _clean_title(title: str, fallback: str) -> str:
    """Reject titles that are leftover HTML/markup (e.g. a `<details …>` tag)."""
    t = title.strip()
    if not t or t.startswith("<") or t.startswith("&lt;"):
        return fallback
    return t


# --- Public Interface --------------------------------------------------------


def _format_snippets(payload: dict) -> list[str]:
    """Turn an OpenWebUI retrieval response into ``[Vault: title]\\nbody`` snippets.

    The retrieval API returns parallel nested lists (one inner list per queried
    collection)::

        {"documents": [[doc0, doc1, ...]], "metadatas": [[meta0, meta1, ...]]}

    Stale notes (``status: stale`` in the raw document) are dropped.
    """
    documents = payload.get("documents") or []
    metadatas = payload.get("metadatas") or []
    docs = documents[0] if documents and isinstance(documents[0], list) else []
    metas = metadatas[0] if metadatas and isinstance(metadatas[0], list) else []

    snippets: list[str] = []
    for i, document in enumerate(docs):
        if not isinstance(document, str):
            continue
        # Skip stale notes
        if "status: stale" in document:
            continue

        meta = metas[i] if i < len(metas) and isinstance(metas[i], dict) else {}
        filename = meta.get("name", "") if isinstance(meta, dict) else ""
        fallback = filename or "Vault Note"

        document = _strip_reasoning(document)
        title = _clean_title(_parse_title(document, fallback), fallback)
        body = _strip_frontmatter(document)
        snippets.append(f"[Vault: {title}]\n{body}")

    return snippets


async def query_vault(
    client: httpx.AsyncClient,
    query: str,
    base_url: str = VAULT_OPENWEBUI_BASE_URL,
    api_key: str = VAULT_OPENWEBUI_API_KEY,
    knowledge_id: str = VAULT_KNOWLEDGE_ID,
    max_results: int = VAULT_MAX_RESULTS,
) -> list[str]:
    """Query an OpenWebUI Knowledge collection and return formatted vault snippets.

    Each returned string is formatted as::

        [Vault: {title}]
        {body}

    where *body* has frontmatter stripped and *title* is extracted per
    ``_parse_title`` priority rules.

    Returns ``[]`` if *knowledge_id* is empty, on any HTTP or network error,
    or if all results are stale.
    """
    if not knowledge_id:
        return []

    # Verified against OpenWebUI live API: the per-collection retrieval route
    # (the /api/v1/knowledge/{id}/query route is 405). Response is nested lists.
    url = f"{base_url}/api/v1/retrieval/query/collection"
    headers: dict[str, str] = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    try:
        resp = await client.post(
            url,
            json={"collection_names": [knowledge_id], "query": query, "k": max_results},
            headers=headers,
        )
        resp.raise_for_status()
        payload = resp.json()
    except Exception as exc:
        log.warning("query_vault failed for knowledge_id=%r: %s", knowledge_id, exc)
        return []

    if not isinstance(payload, dict):
        log.warning("vault_rag: unexpected payload type %r; skipping", type(payload))
        return []

    return _format_snippets(payload)
