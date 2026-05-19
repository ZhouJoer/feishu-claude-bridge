"""Integration tests for feishu-bridge relay components."""

import os
import sys
import time
import tempfile
import json
from unittest.mock import MagicMock, patch, PropertyMock
from pathlib import Path

from src.config import BridgeConfig
from src.feishu_client import FeishuClient
from src.session_store import SessionStore
from src.file_handler import FileHandler
from src.claude_cli_manager import ClaudeCLIManager


def create_test_config(tmpdir: str) -> BridgeConfig:
    """Helper to create a test config with temp data dir."""
    cfg = BridgeConfig()
    cfg.feishu.app_id = "cli_test"
    cfg.feishu.app_secret = "test_secret"
    cfg.data_dir = tmpdir
    return cfg


# ── SessionStore tests ──────────────────────────────────────────

def test_session_store_crud():
    """Test basic SessionStore CRUD operations."""
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(tmpdir)
        assert store.count() == 0

        store.set("oc_test", chat_type="dm", chat_name="TestUser",
                  participants=["ou_user1"])
        assert store.count() == 1
        assert store.exists("oc_test")

        s = store.get("oc_test")
        assert s["chat_type"] == "dm"
        assert s["chat_name"] == "TestUser"

        store.set("oc_test", message_count=5, session_id="sess_abc")
        s = store.get("oc_test")
        assert s["message_count"] == 5
        assert s["session_id"] == "sess_abc"

        store.delete("oc_test")
        assert not store.exists("oc_test")
        assert store.count() == 0


def test_session_store_dedup():
    """Test message deduplication."""
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(tmpdir)
        assert not store.is_duplicate("msg_001")
        assert store.is_duplicate("msg_001")
        assert not store.is_duplicate("msg_002")


def test_session_store_persistence():
    """Test sessions survive save/load cycle."""
    with tempfile.TemporaryDirectory() as tmpdir:
        store1 = SessionStore(tmpdir)
        store1.set("oc_a", chat_name="UserA", message_count=3)
        store1.set("oc_b", chat_name="UserB", message_count=7)

        # New store from same data dir
        store2 = SessionStore(tmpdir)
        assert store2.count() == 2
        assert store2.get("oc_a")["chat_name"] == "UserA"
        assert store2.get("oc_b")["message_count"] == 7


def test_session_store_expiry():
    """Test expired session detection."""
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(tmpdir)
        store.set("oc_a", last_activity=0)  # force old timestamp

        expired = store.list_expired(60)
        assert "oc_a" in expired


# ── ClaudeCLIManager tests ──────────────────────────────────────

def test_claude_manager_session_management():
    """Test ClaudeCLIManager can manage multiple sessions."""
    cfg = create_test_config("")
    mgr = ClaudeCLIManager(cfg.claude_cli)
    # No actual Claude process — just test the pool management
    assert len(mgr._sessions) == 0
    mgr.stop_all()
    assert len(mgr._sessions) == 0


# ── Feishu client mocked tests ──────────────────────────────────


def test_feishu_client_send_text_mocked():
    """Test FeishuClient.send_text with mocked HTTP response."""
    client = FeishuClient("cli_test", "secret_test")

    mock_response = MagicMock()
    mock_response.json.return_value = {
        "code": 0,
        "data": {"message_id": "om_mocked_123"},
    }

    client._http = MagicMock()
    client._http.post.return_value = mock_response
    client._ensure_token = MagicMock(return_value="fake_token")

    result = client.send_text("ou_user", "Hello from test", "open_id")

    assert result["message_id"] == "om_mocked_123"
    client._http.post.assert_called_once()


def test_feishu_client_send_text_error():
    """Test FeishuClient error handling."""
    client = FeishuClient("cli_test", "secret_test")

    mock_response = MagicMock()
    mock_response.json.return_value = {
        "code": 99991663,
        "msg": "invalid auth",
    }

    client._http = MagicMock()
    client._http.post.return_value = mock_response
    client._ensure_token = MagicMock(return_value="fake_token")

    import pytest
    with pytest.raises(RuntimeError, match="Send message failed"):
        client.send_text("ou_user", "hello", "open_id")


def test_feishu_client_upload_file_mocked():
    """Test FeishuClient.upload_file with mocked response."""
    client = FeishuClient("cli_test", "secret_test")

    with tempfile.NamedTemporaryFile(suffix=".txt", delete=False, mode="w") as f:
        f.write("test content")
        tmp_path = f.name

    try:
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "code": 0,
            "data": {"file_key": "file_key_mocked"},
        }

        client._http = MagicMock()
        client._http.post.return_value = mock_response
        client._ensure_token = MagicMock(return_value="fake_token")

        result = client.upload_file(tmp_path, "test.txt")

        assert result["file_key"] == "file_key_mocked"
        client._http.post.assert_called_once()
    finally:
        Path(tmp_path).unlink(missing_ok=True)


def test_feishu_client_download_file_mocked():
    """Test FeishuClient.download_file with mocked response."""
    client = FeishuClient("cli_test", "secret_test")

    mock_response = MagicMock()
    mock_response.status_code = 200
    mock_response.headers = {"content-type": "application/pdf"}
    mock_response.content = b"fake pdf content"

    client._http = MagicMock()
    client._http.get.return_value = mock_response
    client._ensure_token = MagicMock(return_value="fake_token")

    result = client.download_file("om_msg_1", "file_key_1")

    assert result == b"fake pdf content"
    client._http.get.assert_called_once()


def test_feishu_client_bot_info_mocked():
    """Test FeishuClient.get_bot_info with mocked response."""
    client = FeishuClient("cli_test", "secret_test")

    mock_response = MagicMock()
    mock_response.json.return_value = {
        "code": 0,
        "data": {"bot": {"open_id": "ou_bot_123", "app_name": "测试机器人"}},
    }

    client._http = MagicMock()
    client._http.get.return_value = mock_response
    client._ensure_token = MagicMock(return_value="fake_token")

    result = client.get_bot_info()
    assert result["bot"]["open_id"] == "ou_bot_123"
    assert result["bot"]["app_name"] == "测试机器人"


def test_session_store_pending_files():
    """Test pending file queue management."""
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SessionStore(tmpdir)
        store.set("oc_test", chat_name="Test")

        store.add_pending_file("oc_test", {"path": "/tmp/a.pdf", "name": "a.pdf"})
        store.add_pending_file("oc_test", {"path": "/tmp/b.pdf", "name": "b.pdf"})

        files = store.get_pending_files("oc_test")
        assert len(files) == 2
        assert files[0]["name"] == "a.pdf"

        # Clear
        store.clear_pending_files("oc_test")
        assert len(store.get_pending_files("oc_test")) == 0


def test_bridge_helpers():
    """Test BridgeRelay static helpers."""
    from src.bridge_relay import BridgeRelay

    # File placeholder detection
    assert BridgeRelay._is_file_placeholder("[file: report.pdf]") is True
    assert BridgeRelay._is_file_placeholder("[image]") is True
    assert BridgeRelay._is_file_placeholder("分析这个文件") is False
    assert BridgeRelay._is_file_placeholder("[audio]") is True

    # Size formatting
    assert "B" in BridgeRelay._format_size(500)
    assert "KB" in BridgeRelay._format_size(1024 * 5)
    assert "MB" in BridgeRelay._format_size(1024 * 1024 * 3)

    # Bundled message
    files = [
        {"path": "/data/a.pdf", "name": "a.pdf", "just_sent": True},
        {"path": "/data/b.xlsx", "name": "b.xlsx", "just_sent": False},
    ]
    msg = BridgeRelay._build_bundled_message("分析这些文件", files)
    assert "刚刚发来" in msg
    assert "之前发来" in msg
    assert "/data/a.pdf" in msg
    assert "/data/b.xlsx" in msg
    assert "分析这些文件" in msg


def test_feishu_client_file_type_guess():
    """Test MIME type to Feishu file_type mapping."""
    assert FeishuClient._guess_file_type("image/png") == "image"
    assert FeishuClient._guess_file_type("video/mp4") == "video"
    assert FeishuClient._guess_file_type("audio/mpeg") == "opus"
    assert FeishuClient._guess_file_type("application/pdf") == "pdf"
    assert FeishuClient._guess_file_type("text/plain") == "file"
    assert FeishuClient._guess_file_type("application/zip") == "file"
