from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import requests


class OpenWebUIClient:
    def __init__(self, base_url: str, api_key: str, timeout: int = 30) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout

    @property
    def headers(self) -> dict[str, str]:
        if not self.api_key:
            return {}
        return {"Authorization": f"Bearer {self.api_key}"}

    def export_chats(self) -> Any:
        response = requests.get(
            f"{self.base_url}/api/v1/chats/export",
            headers=self.headers,
            timeout=self.timeout,
        )
        response.raise_for_status()
        return response.json()

    def upload_file_to_knowledge(self, path: Path, knowledge_id: str, wait_seconds: int = 60) -> str:
        if not knowledge_id:
            raise ValueError("knowledge_id is required")

        with path.open("rb") as handle:
            response = requests.post(
                f"{self.base_url}/api/v1/files/",
                headers={**self.headers, "Accept": "application/json"},
                files={"file": (path.name, handle, "text/markdown")},
                timeout=self.timeout,
            )
        response.raise_for_status()
        file_id = str(response.json()["id"])

        deadline = time.time() + wait_seconds
        while time.time() < deadline:
            status_response = requests.get(
                f"{self.base_url}/api/v1/files/{file_id}/process/status",
                headers=self.headers,
                timeout=self.timeout,
            )
            if status_response.status_code == 404:
                break
            status_response.raise_for_status()
            status = status_response.json().get("status")
            if status in {"completed", "success"}:
                break
            if status == "failed":
                raise RuntimeError(f"OpenWebUI file processing failed for {file_id}")
            time.sleep(2)

        add_response = requests.post(
            f"{self.base_url}/api/v1/knowledge/{knowledge_id}/file/add",
            headers={**self.headers, "Content-Type": "application/json"},
            json={"file_id": file_id},
            timeout=self.timeout,
        )
        add_response.raise_for_status()
        return file_id
