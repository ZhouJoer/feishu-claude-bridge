"""Webhook server for receiving Feishu event callbacks.

This server handles:
1. Event subscription URL challenge (for Feishu app setup)
2. im.message.receive_v1 events (incoming user messages)
3. File upload events from users

When a user sends a message or file to the Feishu bot, this server
receives the event and routes it to BridgeRelay for processing.
"""

import json
import hmac
import hashlib
import base64
import logging
import threading
from typing import Optional
from urllib.parse import urlparse

from flask import Flask, request, jsonify

from .api_backend import ApiBackend
from .file_handler import FileHandler

logger = logging.getLogger(__name__)


class WebhookServer:
    """HTTP server that receives Feishu event callbacks."""

    def __init__(
        self,
        api: ApiBackend,
        relay: "BridgeRelay",
        file_handler: FileHandler,
        host: str = "0.0.0.0",
        port: int = 18080,
        path: str = "/webhook/feishu",
        verify_token: str = "",
    ):
        self.api = api
        self.relay = relay
        self.files = file_handler
        self.host = host
        self.port = port
        self.path = path
        self.verify_token = verify_token

        self._app = Flask("feishu-webhook")
        self._server: Optional[threading.Thread] = None

        # Register routes
        self._app.add_url_rule(
            path, "webhook", self._handle_webhook, methods=["POST"]
        )
        self._app.add_url_rule(
            "/health", "health", self._handle_health, methods=["GET"]
        )

    def start(self, daemon: bool = True):
        """Start the webhook server in a background thread."""
        if self._server and self._server.is_alive():
            logger.warning("Webhook server is already running")
            return

        self._server = threading.Thread(
            target=self._run,
            daemon=daemon,
            name="feishu-webhook",
        )
        self._server.start()
        logger.info(
            f"Webhook server started on http://{self.host}:{self.port}{self.path}"
        )

    def stop(self):
        """Stop the webhook server."""
        # Flask's built-in server doesn't support graceful shutdown easily
        # For production, consider gunicorn or waitress
        logger.info("Webhook server stopping (manual shutdown required)")

    def get_url(self) -> str:
        """Get the public-facing URL for this webhook.

        Returns a local URL - in production, this should be
        exposed via ngrok or a public endpoint.
        """
        return f"http://{self.host if self.host != '0.0.0.0' else '127.0.0.1'}:{self.port}{self.path}"

    # ── Internal ─────────────────────────────────────────────────

    def _run(self):
        """Run the Flask server (blocking)."""
        # Use Flask's built-in server for development
        # For production, use: waitress-serve or gunicorn
        self._app.run(
            host=self.host,
            port=self.port,
            debug=False,
            use_reloader=False,
        )

    def _handle_health(self):
        return jsonify({"status": "ok"})

    def _handle_webhook(self):
        """Handle incoming Feishu event callbacks."""
        try:
            data = request.get_json(force=True)
            logger.debug(f"Received webhook: {json.dumps(data, ensure_ascii=False)[:500]}")

            # Check if this is a URL challenge (for event subscription setup)
            if data.get("type") == "url_verification":
                return self._handle_challenge(data)

            # Verify token from header
            # Note: Feishu sends verify_token in the request body for v1 events
            # and in the header for v2 events
            token_valid = self._verify_token(data)
            if not token_valid:
                logger.warning("Invalid token in webhook request")
                return jsonify({"code": 403, "msg": "invalid verify_token"}), 403

            # Check for event type
            event_type = self._get_event_type(data)
            if event_type == "im.message.receive_v1":
                return self._handle_message_receive(data)
            else:
                logger.debug(f"Unhandled event type: {event_type}")
                return jsonify({"code": 0, "msg": "ignored"})

        except Exception as e:
            logger.error(f"Webhook handler error: {e}", exc_info=True)
            return jsonify({"code": 500, "msg": str(e)}), 500

    def _handle_challenge(self, data: dict):
        """Handle URL challenge for Feishu event subscription setup."""
        challenge = data.get("challenge", "")
        token = data.get("token", "")

        # Verify the token
        if self.verify_token and token != self.verify_token:
            logger.warning(f"Challenge token mismatch: got {token}, expected {self.verify_token}")
            return jsonify({"challenge": challenge}), 200

        logger.info("URL challenge verified successfully")
        return jsonify({"challenge": challenge})

    def _handle_message_receive(self, data: dict):
        """Handle an incoming message event.

        Parses the Feishu event and routes to BridgeRelay for processing.
        """
        try:
            event = self._get_event_body(data)
            if not event:
                return jsonify({"code": 0, "msg": "no event body"})

            sender = event.get("sender", {})
            sender_id_obj = sender.get("sender_id", {})
            sender_open_id = sender_id_obj.get("open_id", "")
            sender_name = sender_id_obj.get("name", sender_id_obj.get("union_id", "Unknown"))

            message = event.get("message", {})
            message_id = message.get("message_id", "")
            chat_id = message.get("chat_id", "")
            chat_type = message.get("chat_type", "dm")
            message_type = message.get("message_type", "")
            content_str = message.get("content", "{}")

            logger.info(
                f"Message received: type={message_type}, from={sender_name}({sender_open_id}), "
                f"chat={chat_id}, msg_id={message_id}"
            )

            # Parse message content
            text = ""
            file_info = {"message_id": message_id}

            try:
                content = json.loads(content_str) if content_str else {}
            except json.JSONDecodeError:
                content = {}

            if message_type == "text":
                text = content.get("text", "")
            elif message_type == "file":
                file_info.update({
                    "file_key": content.get("file_key", ""),
                    "file_name": content.get("file_name", "unknown"),
                    "file_size": content.get("file_size", 0),
                })
                text = f"[file: {file_info.get('file_name', 'unknown')}]"
            elif message_type == "image":
                file_info.update({
                    "file_key": content.get("image_key", ""),
                    "file_name": f"image_{content.get('image_key', 'unknown')}.png",
                    "file_type": "image",
                })
                text = f"[image: {file_info.get('file_name', 'unknown')}]"
            elif message_type == "audio":
                file_info.update({
                    "file_key": content.get("file_key", ""),
                    "file_name": f"audio_{content.get('file_key', 'unknown')}",
                    "file_type": "audio",
                })
                text = "[audio]"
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

            return jsonify({"code": 0, "msg": "ok"})

        except Exception as e:
            logger.error(f"Message receive handler error: {e}", exc_info=True)
            return jsonify({"code": 0, "msg": "error"}), 200  # Return 200 to ack

    # ── Helpers ──────────────────────────────────────────────────

    def _verify_token(self, data: dict) -> bool:
        """Verify the webhook token."""
        if not self.verify_token:
            return True  # No token configured, skip verification

        # Check body token (v1 events)
        token = data.get("token", "")
        if token and token == self.verify_token:
            return True

        # Check header token (v2 events)
        header_token = request.headers.get("X-Lark-Request-Token", "")
        if header_token and header_token == self.verify_token:
            return True

        # For challenge verification without token requirement
        if not token and not header_token:
            return True

        return False

    @staticmethod
    def _get_event_type(data: dict) -> str:
        """Extract event type from various Feishu event formats."""
        # New format with schema
        if "event" in data and "event_type" in data:
            return data["event_type"]

        # New format header
        header = data.get("header", {})
        if header.get("event_type"):
            return header["event_type"]

        # Direct event_type
        if "event_type" in data:
            return data["event_type"]

        # V1 format
        event = data.get("event", {})
        if event:
            return "im.message.receive_v1" if "message" in event else "unknown"

        return "unknown"

    @staticmethod
    def _get_event_body(data: dict) -> Optional[dict]:
        """Extract the event body from various Feishu event formats."""
        # V2 format with header
        if "event" in data:
            event = data["event"]
            return event

        return data.get("event", data)
