"""Remove legacy pipeline pipe functions from OpenWebUI.

These functions appeared as extra models in the picker. The supported UI path
is now native OpenWebUI skills plus the single `assistant` model.

Manual usage:
  docker compose exec openwebui python /app/cleanup_functions.py
"""

from __future__ import annotations

import os
import sqlite3
import sys
import time

DB = "/app/backend/data/webui.db"
WAIT_SECONDS = 60

PIPE_FUNCTION_IDS = [
    "architect",
    "architect-patterns",
    "product-design",
    "skeptical-research",
    "deep-research",
    "research-ops",
    "article-writing",
    "caveman",
    "content-engine",
    "general",
]


def wait_for_table() -> bool:
    deadline = time.time() + WAIT_SECONDS
    while time.time() < deadline:
        if os.path.exists(DB):
            try:
                conn = sqlite3.connect(DB)
                try:
                    conn.execute("SELECT 1 FROM function LIMIT 0")
                finally:
                    conn.close()
                return True
            except sqlite3.OperationalError:
                pass
        time.sleep(1)
    return False


def main() -> int:
    if not wait_for_table():
        print(f"function table never appeared in {DB}", file=sys.stderr)
        return 1

    conn = sqlite3.connect(DB)
    try:
        cursor = conn.cursor()
        cursor.executemany(
            "DELETE FROM function WHERE id=?",
            [(function_id,) for function_id in PIPE_FUNCTION_IDS],
        )
        conn.commit()
        print(f"removed {cursor.rowcount} legacy pipe functions")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
