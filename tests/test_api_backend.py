"""Tests for api_backend module."""

import pytest
from unittest import mock
from src.api_backend import ApiBackend, auto


class FakeBackend(ApiBackend):
    """Minimal backend for testing the protocol."""
    def send_text(self, *a, **kw): return {}
    def send_markdown(self, *a, **kw): return {}
    def send_interactive_card(self, *a, **kw): return {}
    def upload_file(self, *a, **kw): return {}
    def send_file_message(self, *a, **kw): return {}
    def send_file(self, *a, **kw): return {}
    def download_file(self, *a, **kw): return b""
    def list_messages(self, *a, **kw): return {}
    def get_user_id(self, *a, **kw): return None
    def get_bot_info(self): return {}
    def close(self): pass


def test_abstract_methods():
    """ApiBackend can't be instantiated directly."""
    with pytest.raises(TypeError):
        ApiBackend()  # type: ignore[abstract]


def test_concrete_backend():
    """A concrete subclass works."""
    fb = FakeBackend()
    assert fb.send_text("chat", "hi") == {}
    assert fb.download_file("msg", "key") == b""


def test_auto_prefer_rest():
    """With prefer='rest', REST backend is always returned."""
    result = auto(
        app_id="cli_test", app_secret="secret",
        prefer="rest",
    )
    from src.feishu_client import FeishuClient
    assert isinstance(result, FeishuClient)


def test_auto_falls_back_when_lark_cli_missing():
    """When lark-cli is not available, auto mode falls back to REST."""
    with mock.patch("shutil.which", return_value=None):
        result = auto(
            app_id="cli_test", app_secret="secret",
            prefer="auto",
        )
    from src.feishu_client import FeishuClient
    assert isinstance(result, FeishuClient)


def test_auto_lark_cli_prefer_with_binary_missing():
    """When lark-cli is preferred but binary missing, falls back to REST."""
    with mock.patch("shutil.which", return_value=None):
        result = auto(
            app_id="cli_test", app_secret="secret",
            prefer="lark-cli",
        )
    from src.feishu_client import FeishuClient
    assert isinstance(result, FeishuClient)


def test_auto_lark_cli_when_binary_present():
    """When lark-cli binary exists, LarkCliBackend is returned."""
    with mock.patch("shutil.which", return_value="/usr/bin/lark-cli"):
        result = auto(
            app_id="cli_test", app_secret="secret",
            prefer="lark-cli",
        )
    from src.lark_cli_api import LarkCliBackend
    assert isinstance(result, LarkCliBackend)
