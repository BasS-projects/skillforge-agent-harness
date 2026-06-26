"""SQLite graph store with FTS for the knowledge-map exporter."""
from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .entities import Entity, extract_entities

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS entities (
  id            INTEGER PRIMARY KEY,
  slug          TEXT UNIQUE NOT NULL,
  name          TEXT NOT NULL,
  kind          TEXT NOT NULL,
  first_seen    TEXT NOT NULL,
  mention_count INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS notes (
  note_id        TEXT PRIMARY KEY,
  title          TEXT NOT NULL,
  note_type      TEXT NOT NULL,
  path           TEXT NOT NULL,
  source_chat_id TEXT,
  source_type    TEXT,
  confidence     TEXT,
  checked_at     TEXT,
  expires_at     TEXT
);

CREATE TABLE IF NOT EXISTS relations (
  note_id   TEXT NOT NULL REFERENCES notes(note_id),
  entity_id INTEGER NOT NULL REFERENCES entities(id),
  PRIMARY KEY (note_id, entity_id)
);
CREATE INDEX IF NOT EXISTS idx_rel_entity ON relations(entity_id);
CREATE INDEX IF NOT EXISTS idx_rel_note ON relations(note_id);
"""

_FTS_SQL = "CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(note_id UNINDEXED, title, body);"
_FTS_FALLBACK_SQL = "CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts4(note_id, title, body);"


# ---------------------------------------------------------------------------
# GraphStore
# ---------------------------------------------------------------------------

class GraphStore:
    def __init__(self, db_path: str | Path) -> None:
        self._conn = sqlite3.connect(str(db_path))
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA_SQL)
        self._fts_ok: bool = False
        self._fts_version: str | None = None
        self._init_fts()
        self._conn.commit()

    def _init_fts(self) -> None:
        """Try FTS5, fall back to FTS4, log warning if neither is available."""
        # Probe FTS5 on an in-memory connection to avoid leaving junk tables.
        fts5_available = False
        try:
            probe = sqlite3.connect(":memory:")
            probe.execute("CREATE VIRTUAL TABLE t USING fts5(x)")
            probe.close()
            fts5_available = True
        except sqlite3.OperationalError:
            pass

        if fts5_available:
            self._conn.executescript(_FTS_SQL)
            self._fts_ok = True
            self._fts_version = "fts5"
            return

        # Try FTS4 fallback
        try:
            self._conn.executescript(_FTS_FALLBACK_SQL)
            self._fts_ok = True
            self._fts_version = "fts4"
            logger.warning("FTS5 unavailable; using FTS4 fallback for full-text search")
        except sqlite3.OperationalError:
            self._fts_ok = False
            self._fts_version = None
            logger.warning("Full-text search (FTS4/FTS5) not available in this SQLite build")

    def upsert_note(
        self,
        note_id: str,
        title: str,
        note_type: str,
        path: str,
        source_chat_id: str | None,
        source_type: str | None,
        confidence: str | None,
        checked_at: str | None,
        expires_at: str | None,
        entities: list[Entity],
        body: str,
    ) -> list[str]:
        """Insert or replace a note and its entity relations.

        Returns the canonical entity names (for a ``## Related`` wikilink block).
        """
        now_z = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        # ---- notes table ----
        self._conn.execute(
            """
            INSERT OR REPLACE INTO notes
              (note_id, title, note_type, path, source_chat_id,
               source_type, confidence, checked_at, expires_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (note_id, title, note_type, path, source_chat_id,
             source_type, confidence, checked_at, expires_at),
        )

        # ---- FTS table ----
        if self._fts_ok:
            # Remove any existing FTS row, then insert fresh.
            self._conn.execute("DELETE FROM notes_fts WHERE note_id = ?", (note_id,))
            self._conn.execute(
                "INSERT INTO notes_fts (note_id, title, body) VALUES (?, ?, ?)",
                (note_id, title, body),
            )

        # ---- entities + relations ----
        for entity in entities:
            # Ensure entity row exists (no-op if already present).
            self._conn.execute(
                """
                INSERT OR IGNORE INTO entities
                  (slug, name, kind, first_seen, mention_count)
                VALUES (?, ?, ?, ?, 0)
                """,
                (entity.slug, entity.name, entity.kind, now_z),
            )
            # Fetch entity id.
            row = self._conn.execute(
                "SELECT id FROM entities WHERE slug = ?", (entity.slug,)
            ).fetchone()
            if row is None:
                continue
            entity_id = row["id"]

            # Insert relation — only increment mention_count if this is a new link.
            cur = self._conn.execute(
                "INSERT OR IGNORE INTO relations (note_id, entity_id) VALUES (?, ?)",
                (note_id, entity_id),
            )
            if cur.rowcount > 0:
                self._conn.execute(
                    "UPDATE entities SET mention_count = mention_count + 1 WHERE id = ?",
                    (entity_id,),
                )

        self._conn.commit()
        return [entity.name for entity in entities]

    def search(self, query: str, limit: int = 5) -> list[dict]:
        """Full-text search across note titles and bodies.

        Returns a list of note-row dicts.  Returns ``[]`` if FTS is unavailable.
        """
        if not self._fts_ok:
            return []
        if self._fts_version == "fts5":
            sql = (
                "SELECT n.* FROM notes_fts f "
                "JOIN notes n ON n.note_id = f.note_id "
                "WHERE notes_fts MATCH ? "
                "ORDER BY rank "
                "LIMIT ?"
            )
        else:
            # FTS4 has no built-in rank function.
            sql = (
                "SELECT n.* FROM notes_fts f "
                "JOIN notes n ON n.note_id = f.note_id "
                "WHERE notes_fts MATCH ? "
                "LIMIT ?"
            )
        rows = self._conn.execute(sql, (query, limit)).fetchall()
        return [dict(row) for row in rows]

    def notes_for_entity(self, slug: str) -> list[dict]:
        """Return all notes that mention *slug*."""
        rows = self._conn.execute(
            """
            SELECT n.* FROM notes n
            JOIN relations r ON r.note_id = n.note_id
            JOIN entities e ON e.id = r.entity_id
            WHERE e.slug = ?
            """,
            (slug,),
        ).fetchall()
        return [dict(row) for row in rows]

    def stale_claims(self, now_iso: str) -> list[dict]:
        """Return claim notes whose ``expires_at`` is before *now_iso*.

        *now_iso* should be a ``YYYY-MM-DDTHH:MM:SSZ`` string so that
        lexicographic comparison matches chronological order.
        """
        rows = self._conn.execute(
            """
            SELECT * FROM notes
            WHERE note_type = 'claim'
              AND expires_at IS NOT NULL
              AND expires_at < :now
            """,
            {"now": now_iso},
        ).fetchall()
        return [dict(row) for row in rows]

    def export_graph(self) -> dict:
        """Return the full graph as a JSON-serialisable dict for visualisation.

        Nodes are entities + notes; edges are note→entity relations. Note↔note
        links are derived client-side (shared entities), not stored here.
        """
        entities = [
            {
                "id": f"e{row['id']}",
                "slug": row["slug"],
                "name": row["name"],
                "kind": row["kind"],
                "mention_count": row["mention_count"],
            }
            for row in self._conn.execute(
                "SELECT id, slug, name, kind, mention_count FROM entities"
            ).fetchall()
        ]
        notes = [
            {
                "id": f"n{row['note_id']}",
                "note_id": row["note_id"],
                "title": row["title"],
                "note_type": row["note_type"],
                "confidence": row["confidence"],
                "expires_at": row["expires_at"],
            }
            for row in self._conn.execute(
                "SELECT note_id, title, note_type, confidence, expires_at FROM notes"
            ).fetchall()
        ]
        edges = [
            {"source": f"n{row['note_id']}", "target": f"e{row['entity_id']}"}
            for row in self._conn.execute(
                "SELECT note_id, entity_id FROM relations"
            ).fetchall()
        ]
        return {"nodes": {"entities": entities, "notes": notes}, "edges": edges}

    def dump_json(self, json_path: str | Path) -> bool:
        """Write :meth:`export_graph` output to *json_path* (for the portal
        viewer). Best-effort: logs and returns False on failure."""
        try:
            graph = self.export_graph()
            out = Path(json_path)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(graph), encoding="utf-8")
            logger.info(
                "wrote graph json: %d entities, %d notes, %d edges -> %s",
                len(graph["nodes"]["entities"]),
                len(graph["nodes"]["notes"]),
                len(graph["edges"]),
                json_path,
            )
            return True
        except Exception as exc:  # noqa: BLE001 - best-effort, must not break export
            logger.warning("dump_json failed: %s", exc)
            return False

    def close(self) -> None:
        self._conn.commit()
        self._conn.close()


# ---------------------------------------------------------------------------
# Module-level helpers
# ---------------------------------------------------------------------------

def _calc_expires_at(checked_at: str, ttl_days: int) -> str:
    """Return an ISO-Z expiry string from *checked_at* + *ttl_days*."""
    dt = datetime.fromisoformat(checked_at.replace("Z", "+00:00"))
    expires = dt + timedelta(days=ttl_days)
    return expires.strftime("%Y-%m-%dT%H:%M:%SZ")


_CONFIDENCE_MAP: dict[str, str] = {
    "official_docs": "high",
    "community": "medium",
    "news": "low",
    "other": "medium",
}


def rebuild_from_manifest(db_path: str | Path, manifest_path: str | Path) -> None:
    """Rebuild (or update) the graph store from a manifest.jsonl file.

    Only ``note_written`` events are processed.  Each event's ``candidate``
    dict is a serialised ``NoteCandidate``; entities are re-extracted because
    the manifest does not store them.
    """
    store = GraphStore(db_path)
    try:
        manifest_path = Path(manifest_path)
        if not manifest_path.exists():
            return
        with manifest_path.open(encoding="utf-8") as fh:
            for raw in fh:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    event = json.loads(raw)
                except json.JSONDecodeError:
                    logger.warning("Skipping malformed manifest line: %r", raw[:80])
                    continue
                if event.get("event") != "note_written":
                    continue

                candidate = event.get("candidate", {})
                note_id = candidate.get("note_id", "")
                title = candidate.get("title", "")
                note_type = candidate.get("note_type", "note")
                path = event.get("path", "")
                source_chat_id = candidate.get("source_chat_id")
                source_type = candidate.get("source_type")
                checked_at = candidate.get("checked_at")
                ttl_days = candidate.get("ttl_days")
                body = candidate.get("body", "")

                # Defensively clean historical entries written before reasoning-
                # block stripping existed, so the rebuilt graph shows clean labels.
                from .extractor import _title_from_text, strip_reasoning_blocks
                body = strip_reasoning_blocks(body)
                if "<details" in title.lower() or "reasoning" in title.lower():
                    title = _title_from_text(body, candidate.get("source_title") or "Untitled")

                expires_at: str | None = None
                if checked_at and ttl_days:
                    expires_at = _calc_expires_at(checked_at, int(ttl_days))

                confidence: str | None = (
                    _CONFIDENCE_MAP.get(source_type, "medium")
                    if source_type
                    else None
                )

                entities = extract_entities(title, body)

                store.upsert_note(
                    note_id=note_id,
                    title=title,
                    note_type=note_type,
                    path=path,
                    source_chat_id=source_chat_id,
                    source_type=source_type,
                    confidence=confidence,
                    checked_at=checked_at,
                    expires_at=expires_at,
                    entities=entities,
                    body=body,
                )
    finally:
        store.close()


def write_graph_json(db_path: str | Path, json_path: str | Path) -> bool:
    """Open *db_path*, export the graph to *json_path* (for the CLI rebuild
    path). Best-effort. Inside run_once use GraphStore.dump_json on the already
    open store instead of reopening."""
    try:
        store = GraphStore(db_path)
    except Exception as exc:  # noqa: BLE001
        logger.warning("write_graph_json: cannot open %s: %s", db_path, exc)
        return False
    try:
        return store.dump_json(json_path)
    finally:
        store.close()
