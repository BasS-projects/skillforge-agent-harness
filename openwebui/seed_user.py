"""One-shot: seed the admin user + API key into OpenWebUI's webui.db.

Creates a single `admin@local` user (role=admin) with a bcrypt-hashed password,
then inserts an API key into the `api_key` table for OpenWebUI API-compatible
clients. Idempotent: re-running on an already-seeded DB is a
no-op for the password and a force-refresh for the API key.

Login paths after this runs:
  - Email + password: standard OpenWebUI form, password from $OPENWEBUI_ADMIN_PASSWORD.
  - JWT token clients: run /app/print_jwt.py and paste its raw token.
  - API clients: use $OPENWEBUI_AUTH_KEY as a Bearer token where API keys are supported.

Sessions survive `docker compose build` because:
  - The `openwebui-data` volume persists `webui.db`.
  - This script does NOT mutate the password on re-seed, so any in-flight
    session cookie (signed JWT) stays valid.
  - The API key is upserted by `key` so a fresh key value can be rotated
    by changing the env var and re-running this script.

Manual usage:
  docker compose exec openwebui python /app/seed_user.py
"""

import json
import os
import sqlite3
import sys
import time
import uuid

import bcrypt

DB = "/app/backend/data/webui.db"
WAIT_SECONDS = 60

ADMIN_EMAIL = os.environ.get("OPENWEBUI_ADMIN_EMAIL", "admin@local")
ADMIN_NAME = os.environ.get("OPENWEBUI_ADMIN_NAME", "Admin")
ADMIN_PASSWORD = os.environ.get("OPENWEBUI_ADMIN_PASSWORD", "")
# Default the API key to the LiteLLM master key; override OPENWEBUI_AUTH_KEY
# in .env to use a different API key. Strict Token-login clients need a JWT
# from print_jwt.py, not this API key.
API_KEY = os.environ.get(
    "OPENWEBUI_AUTH_KEY",
    os.environ.get("LITELLM_MASTER_KEY", ""),
)
DEFAULT_WEB_SEARCH = os.environ.get("OPENWEBUI_DEFAULT_WEB_SEARCH", "always")


def _wait_for_user_table() -> bool:
    """OpenWebUI's lifespan creates the user/auth tables on first boot."""
    deadline = time.time() + WAIT_SECONDS
    while time.time() < deadline:
        if not os.path.exists(DB):
            time.sleep(1)
            continue
        try:
            conn = sqlite3.connect(DB)
            c = conn.cursor()
            c.execute("SELECT 1 FROM `user` LIMIT 0")
            c.execute("SELECT 1 FROM auth LIMIT 0")
            c.execute("SELECT 1 FROM api_key LIMIT 0")
            conn.close()
            return True
        except sqlite3.OperationalError:
            pass
        time.sleep(1)
    return False


def _existing_admin(conn: sqlite3.Connection) -> tuple[str, str] | None:
    """Return (user_id, email) of the first admin, or None."""
    c = conn.cursor()
    c.execute(
        "SELECT id, email FROM `user` WHERE role='admin' "
        "ORDER BY created_at LIMIT 1"
    )
    row = c.fetchone()
    if not row:
        return None
    return row[0], row[1]


def _ensure_admin(conn: sqlite3.Connection) -> str:
    """Return user_id of the admin, creating the row + auth row if missing.

    Never overwrites an existing password — that would invalidate live JWTs.
    """
    c = conn.cursor()
    found = _existing_admin(conn)
    if found:
        user_id, email = found
        # If the admin email changed in env, sync it (rare; harmless).
        if email != ADMIN_EMAIL:
            c.execute(
                "UPDATE `user` SET email=?, updated_at=? WHERE id=?",
                (ADMIN_EMAIL, int(time.time()), user_id),
            )
            c.execute(
                "UPDATE auth SET email=? WHERE id=?",
                (ADMIN_EMAIL, user_id),
            )
            conn.commit()
            print(f"  synced admin email -> {ADMIN_EMAIL}")
        else:
            print(f"  admin user exists (id={user_id}) — leaving password untouched")
        return user_id

    if not ADMIN_PASSWORD:
        print("OPENWEBUI_ADMIN_PASSWORD unset; cannot create admin user.",
              file=sys.stderr)
        sys.exit(1)

    user_id = str(uuid.uuid4())
    now = int(time.time())
    hashed = bcrypt.hashpw(ADMIN_PASSWORD.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")

    c.execute(
        "INSERT INTO `user` "
        "(id, name, email, role, profile_image_url, "
        " last_active_at, updated_at, created_at) "
        "VALUES (?, ?, ?, 'admin', '/user.png', ?, ?, ?)",
        (user_id, ADMIN_NAME, ADMIN_EMAIL, now, now, now),
    )
    c.execute(
        "INSERT INTO auth (id, email, password, active) VALUES (?, ?, ?, 1)",
        (user_id, ADMIN_EMAIL, hashed),
    )
    conn.commit()
    print(f"  created admin user: {ADMIN_EMAIL} (id={user_id})")
    return user_id


def _ensure_api_key(conn: sqlite3.Connection, user_id: str) -> None:
    """Upsert an api_key row keyed by the current API_KEY value.

    Strategy: delete any prior key for this user, then insert a fresh one.
    This makes rotation trivial — change OPENWEBUI_AUTH_KEY in .env and
    re-run the seed.
    """
    if not API_KEY:
        print("OPENWEBUI_AUTH_KEY (and LITELLM_MASTER_KEY) unset; skipping API key.",
              file=sys.stderr)
        return

    c = conn.cursor()
    # Wipe any prior keys for this user so the env value is the single source
    # of truth. Cheap — one user, one key.
    c.execute("DELETE FROM api_key WHERE user_id=?", (user_id,))

    now = int(time.time() * 1000)  # api_key timestamps are epoch milliseconds
    key_id = str(uuid.uuid4())
    c.execute(
        "INSERT INTO api_key "
        "(id, user_id, key, data, expires_at, last_used_at, created_at, updated_at) "
        "VALUES (?, ?, ?, NULL, NULL, NULL, ?, ?)",
        (key_id, user_id, API_KEY, now, now),
    )
    conn.commit()
    print(f"  inserted API key for user {user_id}")


def _ensure_user_settings(conn: sqlite3.Connection, user_id: str) -> None:
    """Seed local UI defaults without overwriting unrelated user settings."""
    if DEFAULT_WEB_SEARCH not in {"always", "never", ""}:
        print(
            "OPENWEBUI_DEFAULT_WEB_SEARCH must be 'always', 'never', or empty; "
            "skipping web search default.",
            file=sys.stderr,
        )
        return
    if not DEFAULT_WEB_SEARCH:
        return

    c = conn.cursor()
    c.execute("SELECT settings FROM `user` WHERE id=?", (user_id,))
    row = c.fetchone()
    settings = json.loads(row[0] or "{}") if row else {}
    if settings.get("webSearch") == DEFAULT_WEB_SEARCH:
        print(f"  web search default already {DEFAULT_WEB_SEARCH}")
        return

    settings["webSearch"] = DEFAULT_WEB_SEARCH
    now = int(time.time())
    c.execute(
        "UPDATE `user` SET settings=?, updated_at=? WHERE id=?",
        (json.dumps(settings, separators=(",", ":")), now, user_id),
    )
    conn.commit()
    print(f"  set web search default -> {DEFAULT_WEB_SEARCH}")


def main() -> int:
    if not _wait_for_user_table():
        print("user/auth/api_key tables never appeared.", file=sys.stderr)
        return 1

    conn = sqlite3.connect(DB)
    try:
        user_id = _ensure_admin(conn)
        _ensure_api_key(conn, user_id)
        _ensure_user_settings(conn, user_id)
    finally:
        conn.close()
    print("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
