"""Main entry point for feishu-bridge.

Relay mode: thin bridge between Feishu and Claude CLI.
Receives Feishu messages via WebSocket or Webhook, forwards to
Claude CLI, and sends responses back.
"""

import sys
import os
import json
import logging
import threading
from typing import Optional

from .config import BridgeConfig
from .api_backend import ApiBackend, auto as auto_backend
from .session_store import SessionStore
from .file_handler import FileHandler
from .claude_cli_manager import ClaudeCLIManager
from .bridge_relay import BridgeRelay
from .webhook_server import WebhookServer

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)


def main():
    """Main entry point."""
    import argparse

    parser = argparse.ArgumentParser(
        description="feishu-bridge: Feishu <-> Claude CLI thin relay"
    )
    parser.add_argument(
        "-c", "--config",
        default=os.environ.get("FEISHU_BRIDGE_CONFIG", ""),
        help="Path to config YAML file (default: $FEISHU_BRIDGE_CONFIG)",
    )
    parser.add_argument(
        "--mode",
        choices=["relay", "webhook", "longconn"],
        default=None,
        help="Run mode. Default: 'relay' (uses longconn if lark-oapi available, else webhook)",
    )
    parser.add_argument(
        "--api-backend",
        choices=["auto", "lark-cli", "rest"],
        default=None,
        help="API backend selection (default: from config, or 'auto')",
    )

    args = parser.parse_args()

    # Load config
    config = BridgeConfig.load(args.config)
    mode = args.mode or config.mode or os.environ.get("FEISHU_BRIDGE_MODE", "relay")
    errors = config.validate()
    if errors:
        logger.error(
            "Configuration errors:\n  " + "\n  ".join(errors) +
            "\n\nSet FEISHU_APP_ID and FEISHU_APP_SECRET env vars "
            "or create a config YAML file."
        )
        print(
            json.dumps(
                {
                    "error": "Configuration incomplete",
                    "missing": errors,
                    "hint": "Set FEISHU_APP_ID and FEISHU_APP_SECRET env vars "
                            "or create a config YAML file.",
                },
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        sys.exit(1)

    logger.info(f"feishu-bridge starting (mode={mode})")
    logger.info(f"Data directory: {config.data_dir}")

    # Create API backend
    api_backend_prefer = args.api_backend or config.api_backend
    api = auto_backend(
        app_id=config.feishu.app_id,
        app_secret=config.feishu.app_secret,
        lark_cli_binary=config.lark_cli.binary,
        lark_cli_profile=config.lark_cli.profile,
        lark_cli_timeout=config.lark_cli.timeout,
        prefer=api_backend_prefer,
    )
    logger.info(f"API backend: {type(api).__name__}")

    # Startup check for lark-cli availability
    if isinstance(api, type) and api.__class__.__name__ != "LarkCliBackend":
        pass  # REST backend — no need to check
    if hasattr(api, "is_available") and not api.is_available():
        logger.warning("lark-cli binary not found; falling back to REST")

    # Verify lark-oapi SDK version for long connection mode
    if mode in ("relay", "longconn"):
        _check_sdk_version()

    # Create shared components
    session_store = SessionStore(config.data_dir)
    file_handler = FileHandler(config.data_dir)
    claude_manager = ClaudeCLIManager(config.claude_cli)
    relay = BridgeRelay(config, api, session_store, claude_manager, file_handler)

    if mode == "webhook":
        _start_webhook(api, relay, file_handler, config)
    elif mode == "longconn":
        _start_longconn(api, relay, file_handler, config)
    else:  # relay (default)
        _start_relay(api, relay, file_handler, config)


def _start_relay(api: ApiBackend, relay, file_handler, config):
    """Start relay mode: prefer WebSocket longconn, fallback to Webhook."""
    # Try longconn first (no ngrok needed)
    try:
        import lark_oapi  # noqa: F401
        _start_longconn(api, relay, file_handler, config)
        return
    except ImportError:
        logger.info("lark-oapi not installed, falling back to webhook mode")
        _start_webhook(api, relay, file_handler, config)


def _start_webhook(api: ApiBackend, relay, file_handler, config):
    """Start the webhook server (blocking)."""
    webhook = WebhookServer(
        api=api,
        relay=relay,
        file_handler=file_handler,
        host=config.webhook.host,
        port=config.webhook.port,
        path=config.webhook.path,
        verify_token=config.webhook.verify_token,
    )
    webhook.start(daemon=False)
    logger.info(f"Webhook server listening on http://{config.webhook.host}:{config.webhook.port}{config.webhook.path}")


def _start_longconn(api: ApiBackend, relay, file_handler, config):
    """Start the long-connection WebSocket client."""
    from .longconn_client import FeishuLongConnectionClient

    longconn = FeishuLongConnectionClient(
        api=api,
        relay=relay,
        file_handler=file_handler,
        app_id=config.feishu.app_id,
        app_secret=config.feishu.app_secret,
    )
    longconn.start()
    logger.info("Long connection (WebSocket) established, waiting for events...")
    logger.info("Send a message to your bot in Feishu to start.")

    # Keep main thread alive
    try:
        import time
        while True:
            time.sleep(60)
    except KeyboardInterrupt:
        logger.info("Shutting down...")
        longconn.stop()


def _check_sdk_version():
    """Warn if lark-oapi SDK is outdated (2026 WebSocket compatibility)."""
    try:
        import lark_oapi
        version = getattr(lark_oapi, "__version__", "unknown")
        logger.debug(f"lark-oapi version: {version}")
    except ImportError:
        logger.info(
            "lark-oapi not installed. WebSocket long-connection mode requires "
            "lark-oapi. Install: pip install lark-oapi"
        )


if __name__ == "__main__":
    main()
