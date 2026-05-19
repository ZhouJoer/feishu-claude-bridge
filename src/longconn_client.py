"""Feishu long-connection (WebSocket) client for receiving events.

Replaces the webhook server approach for personal Feishu users.
Receives im.message.receive_v1 events and routes them to BridgeRelay.
"""

import json
import logging
import threading
import time
from typing import Any, Optional

from .api_backend import ApiBackend
from .file_handler import FileHandler

logger = logging.getLogger(__name__)


class FeishuLongConnectionClient:
    """WebSocket long-connection client for receiving Feishu events.

    Starts in a background thread and processes incoming messages.
    """

    def __init__(
        self,
        api: ApiBackend,
        relay: "BridgeRelay",
        file_handler: FileHandler,
        app_id: str,
        app_secret: str,
    ):
        self.api = api
        self.relay = relay
        self.files = file_handler
        self.app_id = app_id
        self.app_secret = app_secret
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._ws_client: Any = None

    def start(self):
        """Start the long-connection in a background thread."""
        if self._thread and self._thread.is_alive():
            logger.warning("Long connection already running")
            return

        self._thread = threading.Thread(
            target=self._run,
            daemon=True,
            name="feishu-longconn",
        )
        self._thread.start()
        logger.info("Feishu long-connection client started (background thread)")

    def stop(self):
        """Signal the long-connection to stop."""
        self._stop_event.set()
        if self._ws_client:
            try:
                self._ws_client.stop()
            except Exception:
                pass
        logger.info("Stopped Feishu long-connection client")

    def _run(self):
        """Run the WebSocket long-connection (blocking)."""
        try:
            import lark_oapi as lark
        except ImportError:
            logger.error(
                "lark_oapi is required for long-connection mode. "
                "Install: pip install lark-oapi"
            )
            return

        # Build event handler
        handler = (
            lark.EventDispatcherHandler.builder("", "")
            .register_p2_im_message_receive_v1(self._on_message)
            .build()
        )

        # Create and start WS client
        self._ws_client = lark.ws.Client(
            self.app_id,
            self.app_secret,
            event_handler=handler,
            log_level=lark.LogLevel.WARNING,
        )

        logger.info("Long connection established, listening for events...")
        try:
            self._ws_client.start()
        except Exception as e:
            if not self._stop_event.is_set():
                logger.error(f"Long connection error: {e}")
            else:
                logger.info("Long connection stopped")

    def _on_message(self, data: Any) -> None:
        """Handle an incoming message event. Routes to BridgeRelay."""
        try:
            import lark_oapi as lark
            raw = json.loads(lark.JSON.marshal(data))
        except Exception:
            logger.warning("Failed to parse incoming event")
            return None

        try:
            event = raw.get("event", raw)
            sender = event.get("sender", {})
            sender_id = sender.get("sender_id", {})
            sender_open_id = sender_id.get("open_id", "")
            sender_name = sender_id.get("name", sender_id.get("union_id", "Unknown"))

            message = event.get("message", {})
            message_id = message.get("message_id", "")
            chat_id = message.get("chat_id", "")
            chat_type = message.get("chat_type", "dm")
            message_type = message.get("message_type", "")
            content_str = message.get("content", "{}")

            logger.info(
                f"Event received: from={sender_name}({sender_open_id}), "
                f"type={message_type}, chat={chat_id}"
            )

            # Parse content
            text = ""
            file_info = {"message_id": message_id}
            try:
                content = json.loads(content_str) if isinstance(content_str, str) else content_str
            except (json.JSONDecodeError, TypeError):
                content = {}

            if message_type == "text":
                text = content.get("text", "")
            elif message_type == "file":
                file_info["file_key"] = content.get("file_key", "")
                file_info["file_name"] = content.get("file_name", "unknown")
                file_info["file_size"] = content.get("file_size", 0)
                file_info["file_type"] = "file"
                text = f"[file: {file_info.get('file_name', 'unknown')}]"
            elif message_type == "image":
                file_info["file_key"] = content.get("image_key", "")
                file_info["file_name"] = "image.png"
                text = "[image]"
            else:
                text = f"[{message_type} message]"

            # Route to relay
            self.relay.handle_message(
                chat_id=chat_id,
                sender_id=sender_open_id,
                sender_name=sender_name,
                message_id=message_id,
                text=text,
                file_info=file_info,
                chat_type=chat_type,
            )

        except Exception as e:
            logger.error(f"Event handler error: {e}", exc_info=True)

        return None
