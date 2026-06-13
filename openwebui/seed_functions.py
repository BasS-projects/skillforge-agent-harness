"""One-shot: seed the 10 skill-pipe functions into OpenWebUI's webui.db.

OpenWebUI does not auto-discover functions from a directory; they must exist
in the `function` table. This script reads each `openwebui/functions/<skill>.py`,
inserts a row with the right id/type/meta, and is_global=1 so it appears as
a model in every user's picker.

Designed to be called by `openwebui/seed.sh` on every container start. The
script waits up to 60s for the function table to exist (OpenWebUI's lifespan
creates it on first boot, so the first run after a `docker volume rm` will
race with that). Idempotent: re-running deletes prior rows and re-inserts.

Manual usage (if the auto-seed didn't fire):
  docker compose exec openwebui python /app/seed_functions.py
"""

import json
import os
import sqlite3
import sys
import time

DB = "/app/backend/data/webui.db"
FUNCS_DIR = "/app/backend/data/functions"
WAIT_SECONDS = 60

SKILLS = [
    ("architect.py",          "architect",          "Architect",          "System/solution design, ADRs, top-level tradeoffs."),
    ("architect_patterns.py", "architect-patterns", "Architect Patterns", "Backend component shape, layering, contracts, API topology, data flow."),
    ("product_design.py",     "product-design",     "Product Design",     "PRD -> capability, non-goals, handoff."),
    ("skeptical_research.py", "skeptical-research", "Skeptical Research", "Citations, current facts, comparing/buying/verifying decisions."),
    ("deep_research.py",      "deep-research",      "Deep Research",      "Broad multi-source synthesis on an open topic."),
    ("research_ops.py",       "research-ops",       "Research Ops",       "Operator that classifies the research ask and picks the right lane."),
    ("article_writing.py",    "article-writing",    "Article Writing",    "Long-form content with real voice."),
    ("caveman.py",            "caveman",            "Caveman",            "Ultra-compressed replies."),
    ("content_engine.py",     "content-engine",     "Content Engine",     "Adapt source material into platform-native content (X, LinkedIn, newsletter, video)."),
    ("general.py",            "general",            "General",            "Default behavior, no overlay."),
]


def wait_for_table() -> bool:
    """OpenWebUI's lifespan creates the function table on first boot. Wait for it."""
    deadline = time.time() + WAIT_SECONDS
    while time.time() < deadline:
        if os.path.exists(DB):
            try:
                conn = sqlite3.connect(DB)
                c = conn.cursor()
                c.execute("SELECT 1 FROM function LIMIT 0")
                conn.close()
                return True
            except sqlite3.OperationalError:
                pass
        time.sleep(1)
    return False


def main() -> int:
    if not os.path.isdir(FUNCS_DIR):
        print(f"functions dir not mounted: {FUNCS_DIR}", file=sys.stderr)
        return 1
    if not wait_for_table():
        print(f"function table never appeared in {DB}", file=sys.stderr)
        return 1

    conn = sqlite3.connect(DB)
    c = conn.cursor()
    now = int(time.time() * 1000)

    # Look up an admin user. WEBUI_AUTH=False means the first auto-created user
    # is the owner with role=admin.
    c.execute("SELECT id FROM user WHERE role='admin' ORDER BY created_at LIMIT 1")
    row = c.fetchone()
    if not row:
        print("No admin user found. OpenWebUI may not have bootstrapped yet.", file=sys.stderr)
        return 1
    admin_id = row[0]

    c.execute("DELETE FROM function")

    for filename, fid, title, desc in SKILLS:
        path = os.path.join(FUNCS_DIR, filename)
        if not os.path.exists(path):
            print(f"  skip {fid}: missing {path}", file=sys.stderr)
            continue
        with open(path) as f:
            content = f.read()
        meta = json.dumps({"description": desc})
        c.execute(
            "INSERT INTO function (id, user_id, name, type, content, meta, valves, is_active, is_global, updated_at, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (fid, admin_id, title, "pipe", content, meta, None, 1, 1, now, now),
        )
        print(f"  inserted: {fid}")

    conn.commit()
    conn.close()
    print("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
