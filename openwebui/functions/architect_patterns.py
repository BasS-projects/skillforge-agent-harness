"""
title: Architect Patterns
author: pipeline
id: architect-patterns
description: Backend component shape, layering, contracts, API topology, data flow. Same as typing `@architect-patterns` in the chat input.
version: 1.0.0
"""

import json
import os
import urllib.request
from typing import Iterator, Optional

PIPELINE_URL = os.environ.get("PIPELINE_URL", "http://pipeline:8000/v1")
PIPELINE_KEY = os.environ.get(
    "PIPELINE_KEY", os.environ.get("OPENAI_API_KEY", "")
)


class Pipe:
    def __init__(self):
        self.skill = "architect-patterns"

    async def pipe(
        self,
        body: dict,
        __user__: Optional[dict] = None,
    ) -> str | Iterator:
        messages = body.get("messages", [])
        for m in reversed(messages):
            if m.get("role") == "user":
                content = m.get("content", "")
                if isinstance(content, list):
                    content = " ".join(
                        p.get("text", "")
                        for p in content
                        if isinstance(p, dict) and p.get("type") == "text"
                    )
                if not content.startswith(f"@{self.skill} "):
                    m["content"] = f"@{self.skill} {content}"
                break

        req = urllib.request.Request(
            f"{PIPELINE_URL}/chat/completions",
            data=json.dumps(body).encode(),
            headers={
                "Authorization": f"Bearer {PIPELINE_KEY}",
                "Content-Type": "application/json",
            },
        )
        with urllib.request.urlopen(req, timeout=120) as r:
            data = json.loads(r.read())
        return data["choices"][0]["message"]["content"]
