"""Configuration management for feishu-bridge."""

import os
import yaml
from pathlib import Path
from typing import Optional
from dataclasses import dataclass, field


@dataclass
class FeishuAppConfig:
    """Feishu application credentials."""
    app_id: str = ""
    app_secret: str = ""


@dataclass
class LarkCliConfig:
    """lark-cli integration configuration."""
    binary: str = "lark-cli"
    profile: str = ""
    timeout: int = 60
    strict_mode: str = ""   # "bot" | "user" | ""


@dataclass
class WebhookConfig:
    """Webhook server configuration."""
    host: str = "0.0.0.0"
    port: int = 18080
    path: str = "/webhook/feishu"
    verify_token: str = ""


@dataclass
class ClaudeCLIConfig:
    """Claude CLI subprocess configuration."""
    binary: str = "claude"
    model: str = ""
    timeout: int = 300
    max_turns: int = 50
    max_concurrent: int = 5
    workdir_base: str = "data/workdirs"
    shared_workdir: bool = False
    no_thinking: bool = True
    extra_args: list[str] = field(default_factory=list)


@dataclass
class SessionConfig:
    """Session lifecycle configuration."""
    timeout: int = 1800
    cleanup_on_clear: bool = True
    cleanup_on_shutdown: bool = False
    file_max_age_hours: int = 24


@dataclass
class PermissionsConfig:
    """Multi-user permission configuration."""
    allowed_users: list[str] = field(default_factory=list)
    admin_users: list[str] = field(default_factory=list)
    blocked_users: list[str] = field(default_factory=list)
    group_chat_require_mention: bool = True
    welcome_new_user: bool = True


@dataclass
class BridgeConfig:
    """Bridge configuration."""
    feishu: FeishuAppConfig = field(default_factory=FeishuAppConfig)
    lark_cli: LarkCliConfig = field(default_factory=LarkCliConfig)
    webhook: WebhookConfig = field(default_factory=WebhookConfig)
    claude_cli: ClaudeCLIConfig = field(default_factory=ClaudeCLIConfig)
    session: SessionConfig = field(default_factory=SessionConfig)
    permissions: PermissionsConfig = field(default_factory=PermissionsConfig)
    data_dir: str = ""
    allowed_users: list[str] = field(default_factory=list)
    poll_interval: int = 30
    session_timeout: int = 600
    default_chat_id: str = ""
    mode: str = "relay"
    api_backend: str = "auto"  # "auto" | "lark-cli" | "rest"

    @classmethod
    def load(cls, config_path: Optional[str] = None) -> "BridgeConfig":
        """Load configuration from file and environment variables.

        Priority: ENV var > config file > defaults.
        """
        cfg = cls()

        # 1. Load from config file
        if config_path is None:
            config_path = os.environ.get("FEISHU_BRIDGE_CONFIG", "")

        if config_path and os.path.exists(config_path):
            with open(config_path, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f) or {}

            feishu_data = data.get("feishu", {})
            cfg.feishu.app_id = feishu_data.get("app_id", "")
            cfg.feishu.app_secret = feishu_data.get("app_secret", "")

            webhook_data = data.get("webhook", {})
            cfg.webhook.host = webhook_data.get("host", cfg.webhook.host)
            cfg.webhook.port = webhook_data.get("port", cfg.webhook.port)
            cfg.webhook.path = webhook_data.get("path", cfg.webhook.path)
            cfg.webhook.verify_token = webhook_data.get("verify_token", "")

            # Claude CLI config
            claude_data = data.get("claude_cli", {})
            cfg.claude_cli.binary = claude_data.get("binary", cfg.claude_cli.binary)
            cfg.claude_cli.model = claude_data.get("model", cfg.claude_cli.model)
            cfg.claude_cli.timeout = claude_data.get("timeout", cfg.claude_cli.timeout)
            cfg.claude_cli.max_turns = claude_data.get("max_turns", cfg.claude_cli.max_turns)
            cfg.claude_cli.max_concurrent = claude_data.get("max_concurrent", cfg.claude_cli.max_concurrent)
            cfg.claude_cli.workdir_base = claude_data.get("workdir_base", cfg.claude_cli.workdir_base)
            cfg.claude_cli.shared_workdir = claude_data.get("shared_workdir", cfg.claude_cli.shared_workdir)
            cfg.claude_cli.no_thinking = claude_data.get("no_thinking", cfg.claude_cli.no_thinking)
            cfg.claude_cli.extra_args = claude_data.get("extra_args", cfg.claude_cli.extra_args)

            # Session config
            session_data = data.get("session", {})
            cfg.session.timeout = session_data.get("timeout", cfg.session.timeout)
            cfg.session.cleanup_on_clear = session_data.get("cleanup_on_clear", cfg.session.cleanup_on_clear)
            cfg.session.cleanup_on_shutdown = session_data.get("cleanup_on_shutdown", cfg.session.cleanup_on_shutdown)
            cfg.session.file_max_age_hours = session_data.get("file_max_age_hours", cfg.session.file_max_age_hours)

            # Permissions config
            perm_data = data.get("permissions", {})
            cfg.permissions.allowed_users = perm_data.get("allowed_users", cfg.permissions.allowed_users)
            cfg.permissions.admin_users = perm_data.get("admin_users", cfg.permissions.admin_users)
            cfg.permissions.blocked_users = perm_data.get("blocked_users", cfg.permissions.blocked_users)
            cfg.permissions.group_chat_require_mention = perm_data.get(
                "group_chat_require_mention", cfg.permissions.group_chat_require_mention
            )
            cfg.permissions.welcome_new_user = perm_data.get(
                "welcome_new_user", cfg.permissions.welcome_new_user
            )

            cfg.data_dir = data.get("data_dir", "")
            cfg.allowed_users = data.get("allowed_users", [])
            cfg.poll_interval = data.get("poll_interval", cfg.poll_interval)
            cfg.session_timeout = data.get("session_timeout", cfg.session_timeout)
            cfg.default_chat_id = data.get("default_chat_id", "")
            cfg.mode = data.get("mode", cfg.mode)
            cfg.api_backend = data.get("api_backend", cfg.api_backend)

            # Lark CLI config
            lark_data = data.get("lark_cli", {})
            cfg.lark_cli.binary = lark_data.get("binary", cfg.lark_cli.binary)
            cfg.lark_cli.profile = lark_data.get("profile", cfg.lark_cli.profile)
            cfg.lark_cli.timeout = lark_data.get("timeout", cfg.lark_cli.timeout)
            cfg.lark_cli.strict_mode = lark_data.get("strict_mode", cfg.lark_cli.strict_mode)

        # 2. Override with environment variables
        if os.environ.get("FEISHU_APP_ID"):
            cfg.feishu.app_id = os.environ["FEISHU_APP_ID"]
        if os.environ.get("FEISHU_APP_SECRET"):
            cfg.feishu.app_secret = os.environ["FEISHU_APP_SECRET"]
        if os.environ.get("FEISHU_WEBHOOK_PORT"):
            cfg.webhook.port = int(os.environ["FEISHU_WEBHOOK_PORT"])
        if os.environ.get("FEISHU_DEFAULT_CHAT_ID"):
            cfg.default_chat_id = os.environ["FEISHU_DEFAULT_CHAT_ID"]
        if os.environ.get("FEISHU_BRIDGE_API_BACKEND"):
            cfg.api_backend = os.environ["FEISHU_BRIDGE_API_BACKEND"]
        if os.environ.get("LARK_CLI_BINARY"):
            cfg.lark_cli.binary = os.environ["LARK_CLI_BINARY"]

        # 3. Resolve data directory
        if not cfg.data_dir:
            cfg.data_dir = os.path.join(
                os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                "data"
            )

        return cfg

    def validate(self) -> list[str]:
        """Validate configuration, return list of missing fields."""
        errors = []
        if not self.feishu.app_id:
            errors.append("FEISHU_APP_ID / feishu.app_id is required")
        if not self.feishu.app_secret:
            errors.append("FEISHU_APP_SECRET / feishu.app_secret is required")
        return errors
