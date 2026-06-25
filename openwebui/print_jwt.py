"""Print a paste-ready OpenWebUI JWT for clients that require Token login.

OpenWebUI API keys (`sk-...`) are accepted by many API routes, but some
clients require the session JWT returned by `/api/v1/auths/signin`.

Manual usage:
  docker compose exec openwebui python /app/print_jwt.py
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from urllib.parse import urlparse

OPENWEBUI_BASE_URL = os.environ.get("OPENWEBUI_INTERNAL_BASE_URL", "http://127.0.0.1:8080")
ADMIN_EMAIL = os.environ.get("OPENWEBUI_ADMIN_EMAIL", "admin@local")
ADMIN_PASSWORD = os.environ.get("OPENWEBUI_ADMIN_PASSWORD", "")


def main() -> int:
    if not ADMIN_PASSWORD:
        print("OPENWEBUI_ADMIN_PASSWORD is unset.", file=sys.stderr)
        return 1

    parsed_base = urlparse(OPENWEBUI_BASE_URL)
    if parsed_base.scheme not in {"http", "https"} or parsed_base.hostname not in {
        "127.0.0.1",
        "localhost",
        "openwebui",
    }:
        print("OPENWEBUI_INTERNAL_BASE_URL must target the local OpenWebUI service.", file=sys.stderr)
        return 1

    payload = json.dumps(
        {
            "email": ADMIN_EMAIL,
            "password": ADMIN_PASSWORD,
        }
    ).encode("utf-8")
    request = urllib.request.Request(
        f"{OPENWEBUI_BASE_URL.rstrip('/')}/api/v1/auths/signin",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        # URL is restricted above to the local OpenWebUI service.
        with urllib.request.urlopen(request, timeout=10) as response:  # nosec B310
            data = json.loads(response.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        print(f"OpenWebUI signin failed ({exc.code}): {detail}", file=sys.stderr)
        return 1
    except Exception as exc:
        print(f"OpenWebUI signin failed: {exc}", file=sys.stderr)
        return 1

    token = data.get("token")
    token_type = data.get("token_type") or "Bearer"
    if not token:
        print("OpenWebUI signin response did not include a token.", file=sys.stderr)
        return 1

    print(token)
    return 0


if __name__ == "__main__":
    sys.exit(main())
