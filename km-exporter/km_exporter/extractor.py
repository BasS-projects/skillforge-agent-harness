from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable

SECRET_PATTERNS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.DOTALL),
    re.compile(r"\b(?:api[_-]?key|token|secret|password)\s*[:=]\s*['\"]?[^'\"\s]{8,}", re.IGNORECASE),
    re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"),
]

SIGNAL_PATTERNS = [
    re.compile(r"\b(remember|preference|prefer|decision|decided|use|do not|don't|never|always)\b", re.IGNORECASE),
    re.compile(r"\b(architecture|config|endpoint|provider|model|workflow|rule|policy)\b", re.IGNORECASE),
    re.compile(r"https?://\S+", re.IGNORECASE),
]


@dataclass(frozen=True)
class NoteCandidate:
    note_id: str
    title: str
    body: str
    tags: list[str]
    source_chat_id: str
    source_title: str
    source_created_at: int | None
    # New fields
    note_type: str = "note"         # claim|source|decision|comparison|note
    source_type: str | None = None  # from ledger
    checked_at: str | None = None   # ISO UTC string from ledger
    ttl_days: int | None = None     # from ledger
    private: bool = False           # per-note privacy control
    source_user_id: str | None = None  # OpenWebUI user_id; for future per-user isolation


def redact_secrets(text: str) -> tuple[str, int, bool]:
    redacted = text
    count = 0
    too_sensitive = False
    for pattern in SECRET_PATTERNS:
        matches = pattern.findall(redacted)
        if matches:
            count += len(matches)
            if "PRIVATE KEY" in pattern.pattern:
                too_sensitive = True
            redacted = pattern.sub("[REDACTED_SECRET]", redacted)
    if count >= 3:
        too_sensitive = True
    return redacted, count, too_sensitive


_LEDGER_RE = re.compile(r'<!-- skillforge-ledger\n(.*?)\n-->', re.DOTALL)


def parse_ledger(text: str) -> list[dict[str, str | int]]:
    """Extract source entries from a skillforge-ledger HTML comment block."""
    m = _LEDGER_RE.search(text)
    if not m:
        return []
    entries = []
    for chunk in m.group(1).split("\n---\n"):
        entry: dict[str, str | int] = {}
        for line in chunk.strip().splitlines():
            if ": " in line:
                k, v = line.split(": ", 1)
                k = k.strip()
                v = v.strip()
                if k == "ttl_days":
                    try:
                        entry[k] = int(v)
                    except ValueError:
                        entry[k] = 14
                elif k == "checked_at":
                    # Only accept values that look like ISO datetimes
                    if v.startswith("20") and "T" in v:
                        entry[k] = v
                else:
                    entry[k] = v
        if "url" in entry:
            entries.append(entry)
    return entries


def strip_ledger(text: str) -> str:
    """Remove the skillforge-ledger HTML comment block from text."""
    return _LEDGER_RE.sub("", text).rstrip()


# OpenWebUI wraps model reasoning in <details type="reasoning" ...>…</details>.
# That HTML leaked into note bodies and titles (e.g. "<details type=reasoning…").
_REASONING_RE = re.compile(
    r'<details\b[^>]*\btype=(?:"|\')?reasoning\b.*?</details>',
    re.DOTALL | re.IGNORECASE,
)


def strip_reasoning_blocks(text: str) -> str:
    """Remove OpenWebUI <details type="reasoning">…</details> blocks."""
    return _REASONING_RE.sub("", text).strip()


def extract_candidates(export_data: Any, max_notes: int = 50) -> list[NoteCandidate]:
    log = logging.getLogger(__name__)
    candidates: list[NoteCandidate] = []
    for chat in _iter_chats(export_data):
        chat_id = _chat_id(chat)
        title = _chat_title(chat)
        created_at = _created_at(chat)
        user_id = _user_id(chat)
        for role, text in _iter_message_text(chat):
            if len(candidates) >= max_notes:
                return candidates
            try:
                candidate = _candidate_from_text(text, chat_id, title, created_at, role=role, user_id=user_id)
            except Exception as exc:
                log.warning("Skipping malformed message in chat %s: %s", chat_id, exc)
                continue
            if candidate:
                candidates.append(candidate)
    return _dedupe(candidates)


_NOLEARN_RE = re.compile(r"(?im)^\s*/learn\s+off\b")


def nolearn_chat_ids(export_data: Any) -> set[str]:
    """Return chat_ids whose conversation contains a ``/learn off`` command.

    Skill suggestion skips these chats (the user opted this conversation out of
    skill-learning). Note extraction is unaffected.
    """
    out: set[str] = set()
    for chat in _iter_chats(export_data):
        cid = _chat_id(chat)
        for _role, text in _iter_message_text(chat):
            if _NOLEARN_RE.search(text):
                out.add(cid)
                break
    return out


def _iter_chats(export_data: Any) -> Iterable[dict[str, Any]]:
    if isinstance(export_data, list):
        for item in export_data:
            if isinstance(item, dict):
                yield item
    elif isinstance(export_data, dict):
        for key in ("chats", "data", "items"):
            value = export_data.get(key)
            if isinstance(value, list):
                for item in value:
                    if isinstance(item, dict):
                        yield item


def _chat_id(chat: dict[str, Any]) -> str:
    for key in ("id", "chat_id"):
        if chat.get(key):
            return str(chat[key])
    nested = chat.get("chat")
    if isinstance(nested, dict):
        for key in ("id", "chat_id"):
            if nested.get(key):
                return str(nested[key])
    raw = repr(chat)[:500]
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _user_id(chat: dict[str, Any]) -> str | None:
    for key in ("user_id", "user"):
        if chat.get(key):
            return str(chat[key])
    nested = chat.get("chat")
    if isinstance(nested, dict):
        for key in ("user_id", "user"):
            if nested.get(key):
                return str(nested[key])
    return None


def _chat_title(chat: dict[str, Any]) -> str:
    nested = chat.get("chat")
    if isinstance(nested, dict) and nested.get("title"):
        return str(nested["title"])
    return str(chat.get("title") or "Untitled Chat")


def _created_at(chat: dict[str, Any]) -> int | None:
    value = chat.get("created_at")
    if isinstance(value, int):
        return value
    nested = chat.get("chat")
    if isinstance(nested, dict) and isinstance(nested.get("created_at"), int):
        return nested["created_at"]
    return None


def _iter_message_text(chat: dict[str, Any]) -> Iterable[tuple[str, str]]:
    history = chat.get("history")
    nested = chat.get("chat")
    if isinstance(nested, dict):
        history = nested.get("history", history)

    if isinstance(history, dict):
        messages = history.get("messages")
        if isinstance(messages, dict):
            for message in messages.values():
                text = _message_content(message)
                if text:
                    role = message.get("role", "unknown") if isinstance(message, dict) else "unknown"
                    yield role, text
        elif isinstance(messages, list):
            for message in messages:
                text = _message_content(message)
                if text:
                    role = message.get("role", "unknown") if isinstance(message, dict) else "unknown"
                    yield role, text

    for key in ("messages", "chat"):
        value = chat.get(key)
        if isinstance(value, list):
            for message in value:
                text = _message_content(message)
                if text:
                    role = message.get("role", "unknown") if isinstance(message, dict) else "unknown"
                    yield role, text


def _message_content(message: Any) -> str:
    if not isinstance(message, dict):
        return ""
    content = message.get("content") or message.get("text") or ""
    if isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(parts).strip()
    return str(content).strip()


def _candidate_from_text(text: str, chat_id: str, title: str, created_at: int | None, role: str = "assistant", user_id: str | None = None) -> NoteCandidate | None:
    ledger_entries = parse_ledger(text) if role == "assistant" else []
    text_clean = strip_reasoning_blocks(strip_ledger(text))
    clean, secret_count, too_sensitive = redact_secrets(text_clean.strip())
    if too_sensitive or len(clean) < 40:
        return None
    if not any(pattern.search(clean) for pattern in SIGNAL_PATTERNS):
        return None

    clipped = _clip(clean, 900)
    digest = hashlib.sha256(f"{chat_id}:{clipped}".encode("utf-8")).hexdigest()[:12]
    note_title = _title_from_text(clipped, title)
    tags = ["ai-chat-km"]
    if secret_count:
        tags.append("redacted")
    if "decision" in clean.lower() or "decided" in clean.lower():
        tags.append("decision")
    if "prefer" in clean.lower() or "preference" in clean.lower():
        tags.append("preference")
    if "http" in clean.lower():
        tags.append("source-link")
    if "#private" in clean.lower():
        tags.append("private")

    note_type = "note"
    if "source-link" in tags and ledger_entries:
        note_type = "source"
    elif "decision" in tags:
        note_type = "decision"
    elif "preference" in tags:
        note_type = "comparison"
    elif ledger_entries:
        note_type = "claim"

    le = ledger_entries[0] if ledger_entries else {}
    private = "private" in tags

    return NoteCandidate(
        note_id=digest,
        title=note_title,
        body=clipped,
        tags=tags,
        source_chat_id=chat_id,
        source_title=title,
        source_created_at=created_at,
        note_type=note_type,
        source_type=str(le["source_type"]) if "source_type" in le else None,
        checked_at=str(le["checked_at"]) if "checked_at" in le else None,
        ttl_days=int(le["ttl_days"]) if "ttl_days" in le else None,
        private=private,
        source_user_id=user_id,
    )


def _title_from_text(text: str, fallback: str) -> str:
    first_line = re.sub(r"\s+", " ", text.splitlines()[0]).strip()
    first_line = re.sub(r"^[#>*\-\d.\s]+", "", first_line)
    if len(first_line) < 8:
        first_line = fallback
    return _clip(first_line, 72).rstrip(".:")


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."


def _dedupe(candidates: list[NoteCandidate]) -> list[NoteCandidate]:
    seen: set[str] = set()
    result: list[NoteCandidate] = []
    for candidate in candidates:
        if candidate.note_id not in seen:
            result.append(candidate)
            seen.add(candidate.note_id)
    return result


def iso_from_timestamp(value: int | None) -> str:
    if value is None:
        return ""
    return datetime.fromtimestamp(value, tz=timezone.utc).isoformat()
