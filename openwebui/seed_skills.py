"""Seed native OpenWebUI skills cloned from the pipeline skill prompts.

These are UI-facing native skills. The pipeline remains the execution source of
truth: each native skill includes a `PIPELINE_SKILL_ID` marker that the pipeline
uses for routing, then strips before calling LiteLLM so prompts are not doubled.

Manual usage:
  docker compose exec openwebui python /app/seed_skills.py
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import time
from pathlib import Path

DB = "/app/backend/data/webui.db"
PROMPTS_DIR = Path(os.environ.get("PROMPTS_DIR", "/app/prompts"))
SKILLS_DIR = PROMPTS_DIR / "skills"
WAIT_SECONDS = 60

SKILLS = [
    ("architect", "Architect", "System/solution design, ADRs, top-level tradeoffs."),
    ("architect-patterns", "Architect Patterns", "Backend component shape, layering, contracts, API topology, data flow."),
    ("product-design", "Product Design", "PRD -> capability, non-goals, handoff."),
    ("skeptical-research", "Skeptical Research", "Citations, current facts, comparing/buying/verifying decisions."),
    ("deep-research", "Deep Research", "Broad multi-source synthesis on an open topic."),
    ("article-writing", "Article Writing", "Long-form content with real voice."),
    ("content-engine", "Content Engine", "Adapt source material into platform-native content."),
    ("general", "General", "Default behavior, no overlay."),
]

DEFAULT_ORIGIN_TAG = "imported"
SKILL_ORIGIN_TAGS = {
    "skeptical-research": "admin-written",
}


def skill_meta(skill_id: str) -> str:
    origin_tag = SKILL_ORIGIN_TAGS.get(skill_id, DEFAULT_ORIGIN_TAG)
    return json.dumps({"tags": ["pipeline-skill", origin_tag]})


def wait_for_table() -> bool:
    deadline = time.time() + WAIT_SECONDS
    while time.time() < deadline:
        if os.path.exists(DB):
            try:
                conn = sqlite3.connect(DB)
                try:
                    cursor = conn.cursor()
                    cursor.execute("SELECT 1 FROM skill LIMIT 0")
                    cursor.execute("SELECT 1 FROM user LIMIT 0")
                finally:
                    conn.close()
                return True
            except sqlite3.OperationalError:
                pass
        time.sleep(1)
    return False


def read_skill_prompt(skill_id: str) -> str:
    path = SKILLS_DIR / f"{skill_id}.md"
    if not path.exists():
        raise FileNotFoundError(f"missing skill prompt: {path}")
    return path.read_text(encoding="utf-8").strip()


def main() -> int:
    if not SKILLS_DIR.is_dir():
        print(f"skills dir not mounted: {SKILLS_DIR}", file=sys.stderr)
        return 1
    if not wait_for_table():
        print(f"skill table never appeared in {DB}", file=sys.stderr)
        return 1

    conn = sqlite3.connect(DB)
    try:
        cursor = conn.cursor()
        cursor.execute("SELECT id FROM user WHERE role='admin' ORDER BY created_at LIMIT 1")
        row = cursor.fetchone()
        if not row:
            print("No admin user found. Run seed_user.py first.", file=sys.stderr)
            return 1
        admin_id = row[0]

        now = int(time.time())
        for skill_id, title, description in SKILLS:
            prompt = read_skill_prompt(skill_id)
            content = (
                f"PIPELINE_SKILL_ID: {skill_id}\n\n"
                "This native OpenWebUI skill routes to the local pipeline skill "
                "with the same id. Do not execute this marker as user-facing text.\n\n"
                "---\n\n"
                f"{prompt}"
            )
            meta = skill_meta(skill_id)
            cursor.execute(
                "DELETE FROM skill WHERE id=?",
                (skill_id,),
            )
            cursor.execute(
                "INSERT INTO skill "
                "(id, user_id, name, description, content, meta, is_active, updated_at, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (skill_id, admin_id, title, description, content, meta, 1, now, now),
            )
            print(f"  inserted native skill: {skill_id}")

        # Prune pipeline-managed skills that no longer exist in SKILLS, so a
        # removed skill (e.g. caveman) stops cluttering the picker. Scoped to
        # rows tagged "pipeline-skill" so user-created native skills are untouched.
        managed_ids = [s[0] for s in SKILLS]
        placeholders = ",".join("?" for _ in managed_ids)
        cursor.execute(
            f"DELETE FROM skill WHERE meta LIKE '%pipeline-skill%' AND id NOT IN ({placeholders})",
            managed_ids,
        )
        if cursor.rowcount:
            print(f"  pruned {cursor.rowcount} orphaned pipeline skill(s)")

        conn.commit()
    finally:
        conn.close()

    print("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
