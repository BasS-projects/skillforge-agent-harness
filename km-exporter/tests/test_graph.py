"""Tests for km_exporter.graph — SQLite graph store with FTS."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from km_exporter.entities import Entity
from km_exporter.graph import GraphStore, rebuild_from_manifest


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _make_entity(slug: str = "pytest", name: str = "pytest", kind: str = "tech_term") -> Entity:
    return Entity(slug=slug, name=name, kind=kind)


def _simple_upsert(store: GraphStore, note_id: str = "n1", **overrides) -> list[str]:
    defaults = dict(
        note_id=note_id,
        title="Python Testing Guide",
        note_type="note",
        path="/tmp/note.md",
        source_chat_id="chat-abc",
        source_type=None,
        confidence=None,
        checked_at=None,
        expires_at=None,
        entities=[],
        body="This is about pytest and unit testing frameworks.",
    )
    defaults.update(overrides)
    return store.upsert_note(**defaults)


# ---------------------------------------------------------------------------
# 1. Schema creation
# ---------------------------------------------------------------------------

def test_graphstore_creates_tables(tmp_path: Path) -> None:
    """GraphStore should create tables without raising."""
    db = tmp_path / "km.db"
    store = GraphStore(db)
    conn = store._conn

    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    store.close()

    assert "entities" in tables
    assert "notes" in tables
    assert "relations" in tables


# ---------------------------------------------------------------------------
# 2. upsert_note inserts note + entities + relations
# ---------------------------------------------------------------------------

def test_upsert_note_inserts_note_and_entities(tmp_path: Path) -> None:
    db = tmp_path / "km.db"
    store = GraphStore(db)

    entity = _make_entity(slug="github-copilot", name="GitHub Copilot", kind="proper_noun")
    names = _simple_upsert(
        store,
        title="GitHub Copilot Review",
        entities=[entity],
        body="Using GitHub Copilot for pair programming.",
    )
    store.close()

    conn = sqlite3.connect(str(db))
    note_row = conn.execute("SELECT * FROM notes WHERE note_id='n1'").fetchone()
    entity_row = conn.execute("SELECT * FROM entities WHERE slug='github-copilot'").fetchone()
    rel_row = conn.execute(
        "SELECT * FROM relations WHERE note_id='n1' AND entity_id=?", (entity_row[0],)
    ).fetchone()
    conn.close()

    assert note_row is not None, "Note was not inserted"
    assert entity_row is not None, "Entity was not inserted"
    assert rel_row is not None, "Relation was not inserted"
    assert names == ["GitHub Copilot"]


# ---------------------------------------------------------------------------
# 3. search returns expected note
# ---------------------------------------------------------------------------

def test_search_returns_matching_note(tmp_path: Path) -> None:
    db = tmp_path / "km.db"
    store = GraphStore(db)

    if not store._fts_ok:
        store.close()
        pytest.skip("FTS not available in this SQLite build")

    _simple_upsert(
        store,
        note_id="n1",
        title="Pytest Fixtures Deep Dive",
        body="Learn about conftest and fixture scoping in pytest.",
    )

    results = store.search("fixtures")
    store.close()

    assert len(results) == 1
    assert results[0]["note_id"] == "n1"


def test_search_returns_empty_for_no_match(tmp_path: Path) -> None:
    db = tmp_path / "km.db"
    store = GraphStore(db)

    if not store._fts_ok:
        store.close()
        pytest.skip("FTS not available in this SQLite build")

    _simple_upsert(store, note_id="n1", title="Python Guide", body="About Python.")

    results = store.search("javascript")
    store.close()

    assert results == []


# ---------------------------------------------------------------------------
# 4. stale_claims returns past expires_at only
# ---------------------------------------------------------------------------

def test_stale_claims_filters_by_expiry(tmp_path: Path) -> None:
    db = tmp_path / "km.db"
    store = GraphStore(db)

    _simple_upsert(
        store,
        note_id="stale",
        note_type="claim",
        expires_at="2020-01-01T00:00:00Z",
    )
    _simple_upsert(
        store,
        note_id="fresh",
        note_type="claim",
        expires_at="2099-12-31T00:00:00Z",
    )
    _simple_upsert(
        store,
        note_id="no-expiry",
        note_type="claim",
        expires_at=None,
    )

    stale = store.stale_claims("2026-06-26T00:00:00Z")
    store.close()

    ids = {r["note_id"] for r in stale}
    assert "stale" in ids
    assert "fresh" not in ids
    assert "no-expiry" not in ids


def test_stale_claims_excludes_non_claims(tmp_path: Path) -> None:
    db = tmp_path / "km.db"
    store = GraphStore(db)

    # A source note with a past expires_at should NOT appear.
    _simple_upsert(
        store,
        note_id="src",
        note_type="source",
        expires_at="2020-01-01T00:00:00Z",
    )

    stale = store.stale_claims("2026-06-26T00:00:00Z")
    store.close()

    assert stale == []


# ---------------------------------------------------------------------------
# 5. notes_for_entity returns notes linked to slug
# ---------------------------------------------------------------------------

def test_notes_for_entity(tmp_path: Path) -> None:
    db = tmp_path / "km.db"
    store = GraphStore(db)

    entity = _make_entity(slug="rag", name="RAG", kind="tech_term")
    _simple_upsert(store, note_id="n1", entities=[entity])
    _simple_upsert(store, note_id="n2", entities=[])  # no relation

    notes = store.notes_for_entity("rag")
    store.close()

    ids = {r["note_id"] for r in notes}
    assert "n1" in ids
    assert "n2" not in ids


# ---------------------------------------------------------------------------
# 6. upsert_note is idempotent — no duplicate rows, mention_count stable
# ---------------------------------------------------------------------------

def test_upsert_note_idempotent(tmp_path: Path) -> None:
    db = tmp_path / "km.db"
    store = GraphStore(db)

    entity = _make_entity()
    kwargs = dict(note_id="n1", entities=[entity])

    _simple_upsert(store, **kwargs)
    _simple_upsert(store, **kwargs)  # second call — same data

    conn = store._conn
    note_count = conn.execute("SELECT COUNT(*) FROM notes WHERE note_id='n1'").fetchone()[0]
    entity_count = conn.execute("SELECT COUNT(*) FROM entities WHERE slug='pytest'").fetchone()[0]
    relation_count = conn.execute("SELECT COUNT(*) FROM relations WHERE note_id='n1'").fetchone()[0]
    mention = conn.execute("SELECT mention_count FROM entities WHERE slug='pytest'").fetchone()[0]
    store.close()

    assert note_count == 1, "Duplicate note rows"
    assert entity_count == 1, "Duplicate entity rows"
    assert relation_count == 1, "Duplicate relation rows"
    assert mention == 1, "mention_count should not increment on re-upsert of the same note"


# ---------------------------------------------------------------------------
# 7. rebuild_from_manifest populates the DB
# ---------------------------------------------------------------------------

def test_rebuild_from_manifest(tmp_path: Path) -> None:
    manifest = tmp_path / "manifest.jsonl"
    db = tmp_path / "km.db"

    event = {
        "event": "note_written",
        "path": str(tmp_path / "note.md"),
        "written_at": "2026-06-26T10:00:00+00:00",
        "candidate": {
            "note_id": "rebuild-1",
            "title": "LiteLLM Integration Notes",
            "body": "Integrating LiteLLM with the pipeline.",
            "tags": ["litellm"],
            "source_chat_id": "chat-xyz",
            "source_title": "Pipeline discussion",
            "source_created_at": None,
            "note_type": "note",
            "source_type": "official_docs",
            "checked_at": "2026-06-01T00:00:00Z",
            "ttl_days": 30,
        },
    }
    manifest.write_text(json.dumps(event) + "\n", encoding="utf-8")

    # Non-note_written events should be silently skipped.
    skip_event = {"event": "skill_suggested", "skill": "python"}
    with manifest.open("a") as fh:
        fh.write(json.dumps(skip_event) + "\n")

    rebuild_from_manifest(db, manifest)

    conn = sqlite3.connect(str(db))
    note = conn.execute("SELECT * FROM notes WHERE note_id='rebuild-1'").fetchone()
    conn.close()

    assert note is not None, "Note was not inserted by rebuild_from_manifest"


def test_rebuild_from_manifest_missing_file(tmp_path: Path) -> None:
    """rebuild_from_manifest should not raise if the manifest doesn't exist."""
    db = tmp_path / "km.db"
    rebuild_from_manifest(db, tmp_path / "nonexistent.jsonl")

    conn = sqlite3.connect(str(db))
    count = conn.execute("SELECT COUNT(*) FROM notes").fetchone()[0]
    conn.close()
    assert count == 0


def test_export_graph_returns_nodes_and_edges(tmp_path: Path) -> None:
    store = GraphStore(tmp_path / "km.db")
    _simple_upsert(store, note_id="n1", entities=[_make_entity("litellm", "LiteLLM")])
    graph = store.export_graph()
    store.close()

    notes = graph["nodes"]["notes"]
    entities = graph["nodes"]["entities"]
    edges = graph["edges"]
    assert [n["note_id"] for n in notes] == ["n1"]
    assert any(e["slug"] == "litellm" for e in entities)
    # one note->entity edge, with prefixed node ids that match the node lists
    assert len(edges) == 1
    note_ids = {n["id"] for n in notes}
    entity_ids = {e["id"] for e in entities}
    assert edges[0]["source"] in note_ids
    assert edges[0]["target"] in entity_ids


def test_write_graph_json_writes_file(tmp_path: Path) -> None:
    store = GraphStore(tmp_path / "km.db")
    _simple_upsert(store, note_id="n1", entities=[_make_entity("redis", "Redis")])
    store.close()

    out = tmp_path / "sub" / "graph.json"
    from km_exporter.graph import write_graph_json
    assert write_graph_json(tmp_path / "km.db", out) is True
    data = json.loads(out.read_text())
    assert data["nodes"]["notes"][0]["note_id"] == "n1"
    assert any(e["slug"] == "redis" for e in data["nodes"]["entities"])
