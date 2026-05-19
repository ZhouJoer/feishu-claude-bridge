"""Feishu Open API client for message and file operations.

.. deprecated::
    This module is deprecated in favor of ``lark_cli_api.LarkCliBackend``.
    It will be removed in v0.4.0. Set ``api_backend: "lark-cli"`` in your
    config to migrate.
"""

import time
import json
import logging
import mimetypes
import warnings
from pathlib import Path
from typing import Optional

import httpx

from .api_backend import ApiBackend

logger = logging.getLogger(__name__)


class FeishuClient(ApiBackend):
    """Client for Feishu Open API (REST backend, deprecated).

    Handles authentication (tenant_access_token), message sending,
    file upload/download, and message polling.
    """

    def __init__(self, app_id: str, app_secret: str):
        warnings.warn(
            "FeishuClient (REST backend) is deprecated. "
            "Set api_backend: 'lark-cli' in config to migrate. "
            "Will be removed in v0.4.0.",
            DeprecationWarning,
            stacklevel=2,
        )
        self.app_id = app_id
        self.app_secret = app_secret
        self._token: str = ""
        self._token_expires_at: float = 0
        self._http = httpx.Client(timeout=30.0)

    BASE_URL = "https://open.feishu.cn/open-apis"

    # ── Authentication ───────────────────────────────────────────

    def _ensure_token(self) -> str:
        """Get a valid tenant_access_token, refreshing if expired."""
        if self._token and time.time() < self._token_expires_at - 60:
            return self._token

        resp = self._http.post(
            f"{self.BASE_URL}/auth/v3/tenant_access_token/internal",
            json={"app_id": self.app_id, "app_secret": self.app_secret},
        )
        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(
                f"Failed to get tenant_access_token: {data.get('msg', 'unknown error')}"
            )
        self._token = data["tenant_access_token"]
        self._token_expires_at = time.time() + data.get("expire", 7200)
        logger.debug("Refreshed tenant_access_token")
        return self._token

    def _headers(self) -> dict:
        return {
            "Authorization": f"Bearer {self._ensure_token()}",
            "Content-Type": "application/json; charset=utf-8",
        }

    # ── Send Messages ────────────────────────────────────────────

    def send_text(
        self,
        receive_id: str,
        text: str,
        receive_id_type: str = "open_id",
    ) -> dict:
        """Send a text message to a user or chat."""
        content = json.dumps({"text": text}, ensure_ascii=False)
        resp = self._http.post(
            f"{self.BASE_URL}/im/v1/messages",
            params={"receive_id_type": receive_id_type},
            headers=self._headers(),
            json={
                "receive_id": receive_id,
                "msg_type": "text",
                "content": content,
            },
        )
        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(f"Send message failed: {data.get('msg', '')}")
        return data["data"]

    def send_markdown(
        self,
        receive_id: str,
        markdown_text: str,
        receive_id_type: str = "open_id",
    ) -> dict:
        """Send a markdown (interactive) message using post (rich text) format."""
        # Feishu post content supports a subset of markdown-like formatting
        paragraphs = []
        for line in markdown_text.strip().split("\n"):
            if line.strip():
                paragraphs.append(
                    [
                        {
                            "tag": "text",
                            "text": line,
                        }
                    ]
                )
            else:
                paragraphs.append([{"tag": "text", "text": ""}])

        content = json.dumps(
            {
                "zh_cn": {
                    "title": "Claude Code 回复",
                    "content": paragraphs,
                }
            },
            ensure_ascii=False,
        )
        resp = self._http.post(
            f"{self.BASE_URL}/im/v1/messages",
            params={"receive_id_type": receive_id_type},
            headers=self._headers(),
            json={
                "receive_id": receive_id,
                "msg_type": "post",
                "content": content,
            },
        )
        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(f"Send markdown message failed: {data.get('msg', '')}")
        return data["data"]

    def send_interactive_card(
        self,
        receive_id: str,
        title: str,
        body: str,
        receive_id_type: str = "open_id",
    ) -> dict:
        """Send an interactive card message (richer formatting)."""
        card = {
            "config": {"wide_screen_mode": True},
            "header": {
                "title": {"tag": "plain_text", "content": title},
                "template": "blue",
            },
            "elements": [
                {
                    "tag": "markdown",
                    "content": body,
                }
            ],
        }
        content = json.dumps(card, ensure_ascii=False)
        resp = self._http.post(
            f"{self.BASE_URL}/im/v1/messages",
            params={"receive_id_type": receive_id_type},
            headers=self._headers(),
            json={
                "receive_id": receive_id,
                "msg_type": "interactive",
                "content": content,
            },
        )
        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(
                f"Send interactive card failed: {data.get('msg', '')}"
            )
        return data["data"]

    # ── Send Files ───────────────────────────────────────────────

    def upload_file(self, file_path: str, file_name: str = "") -> dict:
        """Upload a local file to Feishu and return the file info.

        Returns dict with file_key, etc.
        """
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {file_path}")

        if not file_name:
            file_name = path.name

        mime_type, _ = mimetypes.guess_type(str(path))
        mime_type = mime_type or "application/octet-stream"

        token = self._ensure_token()
        with open(path, "rb") as f:
            resp = self._http.post(
                f"{self.BASE_URL}/im/v1/files",
                headers={"Authorization": f"Bearer {token}"},
                data={
                    "file_type": self._guess_file_type(mime_type),
                    "file_name": file_name,
                },
                files={"file": (file_name, f, mime_type)},
            )
        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(f"Upload file failed: {data.get('msg', '')}")
        return data["data"]

    def send_file_message(
        self,
        receive_id: str,
        file_key: str,
        file_name: str = "",
        receive_id_type: str = "open_id",
    ) -> dict:
        """Send a file (by file_key) in a message to a user or chat."""
        content = json.dumps({"file_key": file_key}, ensure_ascii=False)
        resp = self._http.post(
            f"{self.BASE_URL}/im/v1/messages",
            params={"receive_id_type": receive_id_type},
            headers=self._headers(),
            json={
                "receive_id": receive_id,
                "msg_type": "file",
                "content": content,
            },
        )
        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(
                f"Send file message failed: {data.get('msg', '')}"
            )
        return data["data"]

    def send_file(
        self,
        receive_id: str,
        file_path: str,
        file_name: str = "",
        receive_id_type: str = "open_id",
    ) -> dict:
        """Convenience: upload a local file, then send it as a message."""
        upload_result = self.upload_file(file_path, file_name)
        file_key = upload_result["file_key"]
        actual_name = file_name or Path(file_path).name
        return self.send_file_message(
            receive_id, file_key, actual_name, receive_id_type
        )

    # ── Download / Read Files from Feishu ────────────────────────

    def download_file(self, message_id: str, file_key: str, file_type: str = "file") -> bytes:
        """Download a file from a Feishu message by message_id and file_key."""
        token = self._ensure_token()
        resp = self._http.get(
            f"{self.BASE_URL}/im/v1/messages/{message_id}/resources/{file_key}",
            headers={"Authorization": f"Bearer {token}"},
            params={"type": file_type},
        )
        # Feishu file download returns raw bytes (not JSON) on success
        if resp.status_code == 200:
            content_type = resp.headers.get("content-type", "")
            if "json" in content_type:
                data = resp.json()
                if data.get("code") != 0:
                    raise RuntimeError(
                        f"Download file failed: {data.get('msg', '')}"
                    )
            return resp.content
        raise RuntimeError(
            f"Download file failed with status {resp.status_code}"
        )

    # ── Query Messages ───────────────────────────────────────────

    def list_messages(
        self,
        container_id: str,
        container_id_type: str = "chat",
        page_size: int = 20,
        sort_type: str = "ByCreateTimeDesc",
        page_token: str = "",
    ) -> dict:
        """List messages in a chat or topic."""
        params = {
            "container_id_type": container_id_type,
            "container_id": container_id,
            "page_size": page_size,
            "sort_type": sort_type,
        }
        if page_token:
            params["page_token"] = page_token

        resp = self._http.get(
            f"{self.BASE_URL}/im/v1/messages",
            headers=self._headers(),
            params=params,
        )
        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(f"List messages failed: {data.get('msg', '')}")
        return data["data"]

    # ── User Info ────────────────────────────────────────────────

    def get_user_id(self, mobile: str = "", email: str = "") -> dict | None:
        """Get Feishu user info (open_id, user_id, name) by mobile or email."""
        if mobile:
            resp = self._http.post(
                f"{self.BASE_URL}/search/v1/users",
                headers=self._headers(),
                json={"mobiles": [mobile]},
            )
        elif email:
            resp = self._http.post(
                f"{self.BASE_URL}/search/v1/users",
                headers=self._headers(),
                json={"emails": [email]},
            )
        else:
            return None

        data = resp.json()
        if data.get("code") == 0 and data.get("data", {}).get("user_list"):
            return data["data"]["user_list"][0]
        return None

    def get_bot_info(self) -> dict:
        """Get information about the bot itself (including bot's open_id)."""
        resp = self._http.get(
            f"{self.BASE_URL}/im/v1/bot_info",
            headers=self._headers(),
        )
        data = resp.json()
        if data.get("code") != 0:
            raise RuntimeError(f"Get bot info failed: {data.get('msg', '')}")
        return data["data"]

    # ── Helpers ──────────────────────────────────────────────────

    @staticmethod
    def _guess_file_type(mime_type: str) -> str:
        """Map MIME type to Feishu file_type."""
        if mime_type.startswith("image/"):
            return "image"
        if mime_type.startswith("video/"):
            return "video"
        if mime_type.startswith("audio/"):
            return "opus"
        if "pdf" in mime_type:
            return "pdf"
        return "file"

    def close(self):
        """Close the underlying HTTP client."""
        self._http.close()
