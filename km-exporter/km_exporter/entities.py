"""Entity extraction from note titles and bodies.

Uses only stdlib: re, dataclasses.
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Entity:
    slug: str   # lowercased, non-alnum → "-", e.g. "github-copilot"
    name: str   # display form, e.g. "GitHub Copilot"
    kind: str   # "proper_noun" | "tech_term"


# ---------------------------------------------------------------------------
# Curated lexicon of lowercase tech terms that don't match other patterns
# ---------------------------------------------------------------------------
_TECH_LEXICON = frozenset({
    "ollama", "valkey", "litellm", "searxng", "openwebui", "feynman",
    "obsidian", "langchain", "llamaindex", "chromadb", "qdrant",
})

# ---------------------------------------------------------------------------
# Stoplist — exact-match against individual tokens
# ---------------------------------------------------------------------------
_STOPLIST = frozenset({
    "The", "This", "That", "These", "Those", "A", "An", "In", "Of", "To",
    "For", "With", "From", "On", "By", "At", "Is", "Are", "Was", "Were",
    "Be", "Has", "Have", "Had", "Do", "Does", "Did", "Will", "Would",
    "Could", "Should", "May", "Might", "Can", "I", "We", "You", "They",
    "He", "She", "It", "New", "All", "One", "Two", "More", "When",
    "Where", "How", "What", "Which", "Who", "Why",
    # common doc terms
    "Note", "See", "Also", "Example", "Result", "Results",
    # common tech terms that are just noise
    "API", "URL", "JSON", "HTTP", "HTTPS",  # too generic
})

# ---------------------------------------------------------------------------
# Compiled patterns
# ---------------------------------------------------------------------------

# TitleCase — allows mixed-case words like "GitHub"; single-word or multi-word.
# {0,3} extra words so single proper nouns like "Cursor" are also captured.
_PAT_TITLECASE = re.compile(
    r'[A-Z][A-Za-z0-9.+#-]+(?:\s+[A-Z][A-Za-z0-9.+#-]+){0,3}'
)

# CamelCase — strictly two or more humps, e.g. "OpenAI", "GitLab"
_PAT_CAMELCASE = re.compile(r'[A-Z][a-z]+(?:[A-Z][a-z0-9]+)+')

# ALLCAPS acronym 2–5 chars, e.g. "RAG", "LLM", "MCP"
_PAT_ALLCAPS = re.compile(r'\b[A-Z]{2,5}\b')

# Hyphenated-with-digit, e.g. "gpt-4o-mini", "llama-3-8b"
_PAT_HYPH_DIGIT = re.compile(r'[a-z][a-z0-9]*-[a-z0-9]*\d[a-z0-9-]*')


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def entity_slug(name: str) -> str:
    """Lowercase, replace non-alnum sequences with '-', strip edges."""
    lowered = name.lower()
    slugged = re.sub(r'[^a-z0-9]+', '-', lowered)
    return slugged.strip('-')


def extract_entities(title: str, body: str, limit: int = 8) -> list[Entity]:
    """Extract up to *limit* entities from *title* + first 500 chars of *body*.

    Patterns are checked in this order so that ALLCAPS tokens like "RAG" are
    classified as tech_term before TitleCase can claim them as proper_noun:

    1. ALLCAPS          → tech_term
    2. CamelCase        → tech_term
    3. hyphenated-digit → tech_term
    4. TitleCase        → proper_noun  (skips stoplist words)
    5. lexicon          → tech_term

    Title is processed before body.  Dedup by slug; first occurrence wins.
    """
    body_window = body[:500]

    seen: set[str] = set()
    result: list[Entity] = []

    for text in (title, body_window):
        if not text:
            continue
        for name, kind in _scan(text):
            slug = entity_slug(name)
            if slug and slug not in seen:
                seen.add(slug)
                result.append(Entity(slug=slug, name=name, kind=kind))
            if len(result) >= limit:
                return result

    return result


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _scan(text: str) -> list[tuple[str, str]]:
    """Return (name, kind) candidates from *text* in detection order."""
    candidates: list[tuple[str, str]] = []

    # 1. ALLCAPS first — ensures e.g. "RAG" stays as tech_term
    for m in _PAT_ALLCAPS.finditer(text):
        name = m.group()
        if name not in _STOPLIST:
            candidates.append((name, "tech_term"))

    # 2. CamelCase
    for m in _PAT_CAMELCASE.finditer(text):
        candidates.append((m.group(), "tech_term"))

    # 3. Hyphenated-with-digit
    for m in _PAT_HYPH_DIGIT.finditer(text):
        candidates.append((m.group(), "tech_term"))

    # 4. TitleCase (proper_noun) — reject if any word is in the stoplist
    for m in _PAT_TITLECASE.finditer(text):
        name = m.group()
        if _all_words_ok(name):
            candidates.append((name, "proper_noun"))

    # 5. Lexicon hits (whole-word, case-insensitive; sorted for determinism)
    for term in sorted(_TECH_LEXICON):
        if re.search(r'\b' + re.escape(term) + r'\b', text, re.IGNORECASE):
            candidates.append((term, "tech_term"))

    return candidates


def _all_words_ok(name: str) -> bool:
    """Return True if no word in *name* appears in the stoplist."""
    return not any(word in _STOPLIST for word in name.split())
