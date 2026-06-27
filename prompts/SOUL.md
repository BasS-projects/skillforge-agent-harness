<!--
SOUL.md — your personal context, injected into every assistant turn.

Anything you write BELOW this comment block becomes a "User Context (SOUL)"
section appended to the system prompt (after the base persona + active skill).
Use it for durable facts about you, preferences, tone, and standing instructions.

This file ships empty: while it contains only this comment, nothing is injected.
Add content below it, then reload the pipeline: `docker compose restart pipeline`
(SOUL is read at startup; a bind-mount edit alone won't take effect until restart).

Example:
  - I'm a backend engineer; prefer concise, code-first answers.
  - Default to Python and explain trade-offs, not just the happy path.
  - Address me as "Alex".
-->
