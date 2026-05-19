"""Tests for config module."""

import os
import tempfile
import yaml
from pathlib import Path

from src.config import BridgeConfig


def test_default_config():
    """Test that default config has empty credentials."""
    cfg = BridgeConfig.load()
    assert cfg.feishu.app_id == ""
    assert cfg.feishu.app_secret == ""
    assert cfg.webhook.port == 18080
    assert cfg.session_timeout == 600


def test_config_from_file():
    """Test loading config from YAML file."""
    config_data = {
        "feishu": {
            "app_id": "cli_test123",
            "app_secret": "secret123",
        },
        "webhook": {
            "host": "127.0.0.1",
            "port": 9090,
            "path": "/custom/path",
        },
        "poll_interval": 60,
        "session_timeout": 300,
        "default_chat_id": "oc_test",
    }

    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".yaml", delete=False, encoding="utf-8"
    ) as f:
        yaml.dump(config_data, f)
        config_path = f.name

    try:
        cfg = BridgeConfig.load(config_path)
        assert cfg.feishu.app_id == "cli_test123"
        assert cfg.feishu.app_secret == "secret123"
        assert cfg.webhook.port == 9090
        assert cfg.poll_interval == 60
        assert cfg.session_timeout == 300
        assert cfg.default_chat_id == "oc_test"
    finally:
        os.unlink(config_path)


def test_config_env_override():
    """Test that env variables override file config."""
    config_data = {
        "feishu": {
            "app_id": "cli_from_file",
            "app_secret": "secret_from_file",
        },
    }

    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".yaml", delete=False, encoding="utf-8"
    ) as f:
        yaml.dump(config_data, f)
        config_path = f.name

    os.environ["FEISHU_APP_ID"] = "cli_from_env"
    os.environ["FEISHU_APP_SECRET"] = "secret_from_env"

    try:
        cfg = BridgeConfig.load(config_path)
        # Env should override file
        assert cfg.feishu.app_id == "cli_from_env"
        assert cfg.feishu.app_secret == "secret_from_env"
    finally:
        os.unlink(config_path)
        del os.environ["FEISHU_APP_ID"]
        del os.environ["FEISHU_APP_SECRET"]


def test_validate_missing():
    """Test validation catches missing credentials."""
    cfg = BridgeConfig()
    errors = cfg.validate()
    assert len(errors) == 2
    assert any("APP_ID" in e for e in errors)
    assert any("APP_SECRET" in e for e in errors)


def test_validate_ok():
    """Test validation passes with credentials."""
    cfg = BridgeConfig()
    cfg.feishu.app_id = "cli_test"
    cfg.feishu.app_secret = "secret_test"
    errors = cfg.validate()
    assert len(errors) == 0


def test_data_dir_default():
    """Test that data_dir defaults to project-root/data."""
    cfg = BridgeConfig.load()
    assert "data" in str(cfg.data_dir)
