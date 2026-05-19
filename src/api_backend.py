"""API backend abstraction layer.

Defines the protocol for Feishu API operations and provides an
auto() factory that selects the best available backend.
"""

import logging
from abc import ABC, abstractmethod
from typing import Optional

logger = logging.getLogger(__name__)


class ApiBackend(ABC):
    """Abstract interface for Feishu API operations.

    Implementations: LarkCliBackend (via lark-cli subprocess),
    RestBackend (via httpx REST, the legacy FeishuClient).
    """

    @abstractmethod
    def send_text(
        self,
        receive_id: str,
        text: str,
        receive_id_type: str = "open_id",
    ) -> dict:
        """Send a text message."""

    @abstractmethod
    def send_markdown(
        self,
        receive_id: str,
        markdown_text: str,
        receive_id_type: str = "open_id",
    ) -> dict:
        """Send a markdown message (post format)."""

    @abstractmethod
    def send_interactive_card(
        self,
        receive_id: str,
        title: str,
        body: str,
        receive_id_type: str = "open_id",
    ) -> dict:
        """Send an interactive card message."""

    @abstractmethod
    def upload_file(self, file_path: str, file_name: str = "") -> dict:
        """Upload a file to Feishu. Returns dict with file_key."""

    @abstractmethod
    def send_file_message(
        self,
        receive_id: str,
        file_key: str,
        file_name: str = "",
        receive_id_type: str = "open_id",
    ) -> dict:
        """Send a file by file_key in a message."""

    @abstractmethod
    def send_file(
        self,
        receive_id: str,
        file_path: str,
        file_name: str = "",
        receive_id_type: str = "open_id",
    ) -> dict:
        """Upload a file and send it as a message. Convenience method."""

    @abstractmethod
    def download_file(
        self, message_id: str, file_key: str, file_type: str = "file"
    ) -> bytes:
        """Download a file from a Feishu message."""

    @abstractmethod
    def list_messages(
        self,
        container_id: str,
        container_id_type: str = "chat",
        page_size: int = 20,
        sort_type: str = "ByCreateTimeDesc",
        page_token: str = "",
    ) -> dict:
        """List messages in a chat or topic."""

    @abstractmethod
    def get_user_id(self, mobile: str = "", email: str = "") -> Optional[dict]:
        """Get user info by mobile or email."""

    @abstractmethod
    def get_bot_info(self) -> dict:
        """Get information about the bot itself."""

    @abstractmethod
    def close(self):
        """Release resources held by the backend."""


def auto(
    app_id: str = "",
    app_secret: str = "",
    lark_cli_binary: str = "lark-cli",
    lark_cli_profile: str = "",
    lark_cli_timeout: int = 60,
    prefer: str = "lark-cli",
) -> ApiBackend:
    """Factory: select the best available API backend.

    Tries ``prefer`` first, falls back to the other if unavailable.
    Default: try lark-cli, fall back to REST.
    """
    if prefer == "lark-cli":
        # Try lark-cli first
        backend = _try_lark_cli(app_id, app_secret, lark_cli_binary, lark_cli_profile, lark_cli_timeout)
        if backend is not None:
            logger.info("ApiBackend: using lark-cli")
            return backend
        logger.info("lark-cli not available, falling back to REST backend")
        return _create_rest(app_id, app_secret)

    if prefer == "rest":
        logger.info("ApiBackend: using REST (explicit)")
        return _create_rest(app_id, app_secret)

    # "auto": try lark-cli, then REST
    backend = _try_lark_cli(app_id, app_secret, lark_cli_binary, lark_cli_profile, lark_cli_timeout)
    if backend is not None:
        return backend
    return _create_rest(app_id, app_secret)


def _try_lark_cli(app_id, app_secret, binary, profile, timeout):
    """Try to create a LarkCliBackend; return None if unavailable."""
    try:
        from .lark_cli_api import LarkCliBackend
        backend = LarkCliBackend(
            app_id=app_id,
            app_secret=app_secret,
            binary=binary,
            profile=profile,
            timeout=timeout,
        )
        if backend.is_available():
            return backend
    except Exception:
        pass
    return None


def _create_rest(app_id, app_secret):
    """Create the legacy REST backend."""
    from .feishu_client import FeishuClient
    return FeishuClient(app_id=app_id, app_secret=app_secret)
