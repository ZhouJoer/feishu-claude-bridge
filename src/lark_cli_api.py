"""Lark CLI backend — calls lark-cli as a subprocess for all Feishu API operations.

Token management, auth refresh, and security-policy handling are all
delegated to lark-cli. This backend only constructs commands and parses
JSON output.
"""

import json
import logging
import os
import shutil
import shlex
import subprocess
import time
from pathlib import Path
from typing import Optional

from .api_backend import ApiBackend

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _j(data) -> str:
    """Serialize to compact JSON (no extra spaces)."""
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"))


# ---------------------------------------------------------------------------
# LarkCliBackend
# ---------------------------------------------------------------------------

class LarkCliBackend(ApiBackend):
    """Calls the ``lark-cli`` binary for Feishu API operations."""

    def __init__(
        self,
        app_id: str = "",
        app_secret: str = "",
        binary: str = "lark-cli",
        profile: str = "",
        timeout: int = 60,
    ):
        self._app_id = app_id
        self._app_secret = app_secret
        self._binary = binary
        self._profile = profile
        self._timeout = timeout
        # Resolve full path so subprocess works even in shells without npm in PATH
        resolved = shutil.which(binary)
        if resolved:
            self._binary = resolved

    # ── availability ──────────────────────────────────────────────

    def is_available(self) -> bool:
        """Check whether the lark-cli binary is callable."""
        return shutil.which(self._binary) is not None

    # ── subprocess runner ─────────────────────────────────────────

    def _run(self, args: list[str], raw_output: bool = False) -> dict | bytes:
        """Execute lark-cli with the given arguments and return parsed output.

        Returns a dict for JSON output, bytes for raw output.
        Raises RuntimeError on failure.
        """
        env = os.environ.copy()
        if self._app_id:
            env["LARKSUITE_CLI_APP_ID"] = self._app_id
        if self._app_secret:
            env["LARKSUITE_CLI_APP_SECRET"] = self._app_secret

        cmd = [self._binary]
        if self._profile:
            cmd += ["--profile", self._profile]
        cmd += args

        logger.debug("lark-cli: %s", " ".join(shlex.quote(a) for a in cmd))

        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                timeout=self._timeout,
                env=env,
                text=not raw_output,
            )
        except FileNotFoundError:
            raise RuntimeError(
                f"lark-cli binary not found: {self._binary}. "
                "Install it with: npm install -g @larksuite/cli"
            )
        except subprocess.TimeoutExpired:
            raise RuntimeError(
                f"lark-cli timed out after {self._timeout}s: {' '.join(cmd)}"
            )

        if raw_output:
            if proc.returncode != 0:
                raise RuntimeError(
                    f"lark-cli exited {proc.returncode}: {_safe_stderr(proc)}"
                )
            return proc.stdout.encode("utf-8") if isinstance(proc.stdout, str) else proc.stdout

        # JSON output (lark-cli may write to stdout or stderr)
        raw_output = proc.stdout or ""
        if not raw_output.strip():
            raw_output = _safe_stderr(proc)
        try:
            result = json.loads(raw_output)
        except json.JSONDecodeError:
            raise RuntimeError(
                f"lark-cli returned non-JSON output (exit {proc.returncode}): "
                f"stdout: {proc.stdout[:300]}\nstderr: {_safe_stderr(proc)}"
            )

        if proc.returncode != 0 or (isinstance(result, dict) and result.get("ok") is False):
            err = result.get("error", {})
            if isinstance(err, dict):
                msg = err.get("message", str(err))
            else:
                msg = str(err) if err else (result.get("msg", "unknown error"))
            raise RuntimeError(f"lark-cli error: {msg}")

        # Unwrap success envelope: {"ok": true, "data": {...}}
        if isinstance(result, dict) and result.get("ok") and "data" in result:
            return result["data"]

        # Some lark-cli commands return the data directly
        return result

    # ── ApiBackend implementation ──────────────────────────────────

    def send_text(
        self, receive_id: str, text: str, receive_id_type: str = "open_id",
    ) -> dict:
        content = _j({"text": text})
        return self._run([
            "api", "POST",
            f"/open-apis/im/v1/messages?receive_id_type={receive_id_type}",
            "--data", _j({"receive_id": receive_id, "msg_type": "text", "content": content}),
        ])

    def send_markdown(
        self, receive_id: str, markdown_text: str, receive_id_type: str = "open_id",
    ) -> dict:
        paragraphs = []
        for line in markdown_text.strip().split("\n"):
            if line.strip():
                paragraphs.append([{"tag": "text", "text": line}])
            else:
                paragraphs.append([{"tag": "text", "text": ""}])
        content = _j({"zh_cn": {"title": "Claude Code", "content": paragraphs}})
        return self._run([
            "api", "POST",
            f"/open-apis/im/v1/messages?receive_id_type={receive_id_type}",
            "--data", _j({"receive_id": receive_id, "msg_type": "post", "content": content}),
        ])

    def send_interactive_card(
        self, receive_id: str, title: str, body: str, receive_id_type: str = "open_id",
    ) -> dict:
        card = {
            "config": {"wide_screen_mode": True},
            "header": {
                "title": {"tag": "plain_text", "content": title},
                "template": "blue",
            },
            "elements": [{"tag": "markdown", "content": body}],
        }
        content = _j(card)
        return self._run([
            "api", "POST",
            f"/open-apis/im/v1/messages?receive_id_type={receive_id_type}",
            "--data", _j({"receive_id": receive_id, "msg_type": "interactive", "content": content}),
        ])

    def upload_file(self, file_path: str, file_name: str = "") -> dict:
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"File not found: {file_path}")
        name = file_name or path.name
        return self._run([
            "api", "POST", "/open-apis/im/v1/files",
            "--file", f"file={path}",
            "--data", _j({"file_type": _guess_file_type(path), "file_name": name}),
        ])

    def send_file_message(
        self, receive_id: str, file_key: str, file_name: str = "",
        receive_id_type: str = "open_id",
    ) -> dict:
        content = _j({"file_key": file_key})
        return self._run([
            "api", "POST",
            f"/open-apis/im/v1/messages?receive_id_type={receive_id_type}",
            "--data", _j({"receive_id": receive_id, "msg_type": "file", "content": content}),
        ])

    def send_file(
        self, receive_id: str, file_path: str, file_name: str = "",
        receive_id_type: str = "open_id",
    ) -> dict:
        upload_result = self.upload_file(file_path, file_name)
        file_key = upload_result.get("file_key", "")
        if not file_key:
            raise RuntimeError(f"Upload succeeded but no file_key returned: {upload_result}")
        return self.send_file_message(receive_id, file_key, file_name or Path(file_path).name, receive_id_type)

    def download_file(
        self, message_id: str, file_key: str, file_type: str = "file",
    ) -> bytes:
        raw = self._run([
            "api", "GET",
            f"/open-apis/im/v1/messages/{message_id}/resources/{file_key}?type={file_type}",
        ], raw_output=True)
        return raw if isinstance(raw, bytes) else raw.encode("utf-8")

    def list_messages(
        self, container_id: str, container_id_type: str = "chat",
        page_size: int = 20, sort_type: str = "ByCreateTimeDesc",
        page_token: str = "",
    ) -> dict:
        url = (f"/open-apis/im/v1/messages"
               f"?container_id_type={container_id_type}"
               f"&container_id={container_id}"
               f"&page_size={page_size}"
               f"&sort_type={sort_type}")
        if page_token:
            url += f"&page_token={page_token}"
        return self._run(["api", "GET", url])

    def get_user_id(self, mobile: str = "", email: str = "") -> Optional[dict]:
        if not mobile and not email:
            return None
        body = {}
        if mobile:
            body["mobiles"] = [mobile]
        if email:
            body["emails"] = [email]
        result = self._run([
            "api", "POST", "/open-apis/search/v1/users",
            "--data", _j(body),
        ])
        user_list = result.get("user_list") if isinstance(result, dict) else None
        if user_list and len(user_list) > 0:
            return user_list[0]
        return None

    def get_bot_info(self) -> dict:
        return self._run(["api", "GET", "/open-apis/im/v1/bot_info"])

    def close(self):
        """No persistent resources to release for subprocess backend."""
        pass


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _guess_file_type(path: Path) -> str:
    import mimetypes
    mime, _ = mimetypes.guess_type(str(path))
    mime = mime or "application/octet-stream"
    if mime.startswith("image/"):
        return "image"
    if mime.startswith("video/"):
        return "video"
    if mime.startswith("audio/"):
        return "opus"
    if "pdf" in mime:
        return "pdf"
    return "file"


def _safe_stderr(proc) -> str:
    stderr = getattr(proc, "stderr", None)
    if stderr is None:
        return ""
    if isinstance(stderr, bytes):
        return stderr.decode("utf-8", errors="replace")[:500]
    return str(stderr)[:500]
