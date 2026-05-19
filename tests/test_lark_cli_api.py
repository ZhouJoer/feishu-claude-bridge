"""Tests for lark_cli_api module."""

import json
import subprocess
from unittest import mock
import pytest
from src.lark_cli_api import LarkCliBackend, _j, _guess_file_type
from pathlib import Path


def test_j_serializes_compact():
    assert _j({"a": 1, "b": "你好"}) == '{"a":1,"b":"你好"}'


def test_guess_file_type_image():
    assert _guess_file_type(Path("photo.png")) == "image"


def test_guess_file_type_pdf():
    assert _guess_file_type(Path("doc.pdf")) == "pdf"


def test_guess_file_type_default():
    assert _guess_file_type(Path("data.bin")) == "file"


def test_is_available():
    backend = LarkCliBackend(binary="lark-cli")
    with mock.patch("shutil.which", return_value="/usr/bin/lark-cli"):
        assert backend.is_available() is True
    with mock.patch("shutil.which", return_value=None):
        assert backend.is_available() is False


def make_proc(stdout, returncode=0, stderr=""):
    """Create a mock CompletedProcess."""
    return subprocess.CompletedProcess(
        args=["lark-cli"], returncode=returncode,
        stdout=stdout, stderr=stderr,
    )


def test_run_ok():
    backend = LarkCliBackend(app_id="cli_test", app_secret="s", binary="lark-cli")
    with mock.patch("subprocess.run") as m:
        m.return_value = make_proc(json.dumps({"ok": True, "data": {"message_id": "123"}}))
        result = backend.send_text("ou_xxx", "hello")
    assert result == {"message_id": "123"}


def test_run_error_exit_code():
    backend = LarkCliBackend(app_id="cli_test", app_secret="s", binary="lark-cli")
    with mock.patch("subprocess.run") as m:
        m.return_value = make_proc(json.dumps({"error": "auth failed"}), returncode=1)
        with pytest.raises(RuntimeError, match="auth failed"):
            backend.send_text("ou_xxx", "hello")


def test_run_json_parsed_directly():
    """When result has no ok/data envelope, the dict is returned directly."""
    backend = LarkCliBackend(app_id="cli_test", app_secret="s", binary="lark-cli")
    with mock.patch("subprocess.run") as m:
        m.return_value = make_proc(json.dumps({"open_id": "ou_123"}))
        result = backend.get_bot_info()
    assert result == {"open_id": "ou_123"}


def test_run_timeout():
    backend = LarkCliBackend(app_id="cli_test", app_secret="s", timeout=2)
    with mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired([], 2)):
        with pytest.raises(RuntimeError, match="timed out"):
            backend.send_text("ou_xxx", "hello")


def test_run_binary_not_found():
    backend = LarkCliBackend(app_id="cli_test", app_secret="s", binary="no-such-bin")
    with mock.patch("subprocess.run", side_effect=FileNotFoundError):
        with pytest.raises(RuntimeError, match="binary not found"):
            backend.send_text("ou_xxx", "hello")


def test_run_non_json_output():
    backend = LarkCliBackend(app_id="cli_test", app_secret="s")
    with mock.patch("subprocess.run") as m:
        m.return_value = make_proc("not json at all")
        with pytest.raises(RuntimeError, match="non-JSON"):
            backend.send_text("ou_xxx", "hello")


def test_send_interactive_card():
    backend = LarkCliBackend(app_id="cli_test", app_secret="s")
    with mock.patch("subprocess.run") as m:
        m.return_value = make_proc(json.dumps({"ok": True, "data": {"message_id": "x"}}))
        result = backend.send_interactive_card("chat", "Title", "Body text")
    assert result == {"message_id": "x"}
    # Verify command structure
    call_args = m.call_args[0][0]
    assert "POST" in call_args
    assert any("open-apis/im/v1/messages" in a for a in call_args)


def test_get_user_id_mobile():
    backend = LarkCliBackend(app_id="cli_test", app_secret="s")
    with mock.patch("subprocess.run") as m:
        m.return_value = make_proc(json.dumps({"user_list": [{"open_id": "ou_1", "name": "Alice"}]}))
        result = backend.get_user_id(mobile="13800138000")
    assert result == {"open_id": "ou_1", "name": "Alice"}


def test_get_user_id_no_args():
    backend = LarkCliBackend(app_id="cli_test", app_secret="s")
    assert backend.get_user_id() is None


def test_close_noop():
    backend = LarkCliBackend()
    backend.close()  # should not raise
