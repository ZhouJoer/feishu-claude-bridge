"""Bridge relay — thin orchestrator between Feishu messages and Claude CLI.

Receives parsed Feishu events, handles permission checks, command
routing, and dispatches to Claude CLI via ClaudeCLIManager.
"""

import logging
import os
import re
import shutil
import threading
import time
from pathlib import Path
from typing import Optional

from .config import BridgeConfig
from .api_backend import ApiBackend
from .file_handler import FileHandler
from .session_store import SessionStore
from .claude_cli_manager import ClaudeCLIManager

logger = logging.getLogger(__name__)

WELCOME_MESSAGE = (
    "Hi，我是 Claude AI 助手。你可以直接发消息与我对话。\n\n"
    "常用命令:\n"
    "/help  - 查看帮助\n"
    "/clear - 清除上下文，开始新会话\n"
    "/model - 切换模型（如 /model opus）\n"
    "/file  - 索要生成的文件（如 /file report.pdf）\n"
    "/workdir - 管理 Claude 的工作目录\n"
    "/status - 查看当前会话状态\n"
    "/resume - 切换历史会话"
)

HELP_MESSAGE = (
    "**Claude AI 助手 — 可用命令**\n\n"
    "**对话**: 直接发送消息即可与 Claude 对话。上下文自动保持，30 分钟无消息自动重置。\n\n"
    "**基础命令**:\n"
    "• /help — 显示此帮助\n"
    "• /clear — 清除上下文，开始全新会话\n"
    "• /status — 查看当前会话信息\n"
    "• /model <名称> — 切换模型（sonnet / opus / haiku）\n"
    "• /resume [id] — 查看或切换到历史会话\n\n"
    "**文件操作**:\n"
    "• 发送文件 → 助手会提示\"已收到\"，你再发消息说明需求\n"
    "  例如: 先发 report.pdf → 再发\"分析里面的销售趋势\"\n"
    "• 也可以在发文字的同时附带文件\n"
    "• /file <文件名> — 索要 Claude 生成的文件\n\n"
    "**工作目录**:\n"
    "• /workdir — 查看当前工作目录\n"
    "• /workdir <路径> — 切换工作目录，开始新会话\n"
    "• /workdir reset — 恢复默认工作目录\n\n"
    "**管理员命令** (仅管理员可用):\n"
    "• /users — 查看活跃会话列表\n"
    "• /stats — 查看使用统计"
)

# Regex to find file paths in Claude's response
PATH_PATTERN = re.compile(
    r'(?:文件|路径|saved|written|created|output|生成|保存)[^\n]{0,30}?'
    r'([\w/\\.-]+?[/\\][\w/\\.-]+\.\w{2,6})',
    re.IGNORECASE,
)
ABS_PATH_PATTERN = re.compile(r'([A-Za-z]:[/\\][\w/\\.-]+\.\w{2,6})')


class BridgeRelay:
    """Thin relay between Feishu and Claude CLI."""

    def __init__(
        self,
        config: BridgeConfig,
        api: ApiBackend,
        session_store: SessionStore,
        claude_manager: ClaudeCLIManager,
        file_handler: FileHandler,
    ):
        self.config = config
        self.api = api
        self.sessions = session_store
        self.claude = claude_manager
        self.files = file_handler

        self._per_chat_locks: dict[str, threading.Lock] = {}
        self._locks_lock = threading.Lock()
        self._started_at = time.time()
        self._bot_open_id: Optional[str] = None

    # ── main entry point ────────────────────────────────────────

    def handle_message(
        self,
        chat_id: str,
        sender_id: str,
        sender_name: str,
        message_id: str,
        text: str,
        file_info: Optional[dict] = None,
        chat_type: str = "dm",
        raw_event: Optional[dict] = None,
    ):
        """Handle an incoming Feishu message. Called from webhook or longconn."""
        file_info = file_info or {}

        # 1. Permission check
        if not self._check_permission(sender_id):
            self.api.send_text(
                chat_id, "抱歉，您没有使用权限。请联系管理员。", "chat_id"
            )
            return

        # 2. Group chat @ check
        if not self._check_mention(chat_type, text):
            return  # silently ignore non-@ messages in group

        # 3. Dedup
        if self.sessions.is_duplicate(message_id):
            logger.debug(f"Dedup: skipping message {message_id}")
            return

        # 4. New user welcome
        self._maybe_welcome(chat_id, chat_type, sender_name)

        # 5. Get or create session
        session = self.sessions.get(chat_id)
        is_new = session is None
        if is_new:
            self._init_session(chat_id, chat_type, sender_name, sender_id)

        # 6. Per-chat concurrency lock
        lock = self._get_chat_lock(chat_id)
        if not lock.acquire(blocking=False):
            self.api.send_text(
                chat_id, "上一条消息正在处理中，请稍候...", "chat_id"
            )
            return
        try:
            self._process(chat_id, sender_id, sender_name, text, file_info, chat_type)
        finally:
            lock.release()

    # ── message processing ──────────────────────────────────────

    def _process(
        self,
        chat_id: str,
        sender_id: str,
        sender_name: str,
        text: str,
        file_info: dict,
        chat_type: str,
    ):
        # Strip @mention from text
        clean_text = self._strip_mention(text)

        # Check for bridge commands
        if clean_text.startswith("/"):
            self._handle_command(chat_id, clean_text, sender_id)
            return

        has_file = bool(file_info.get("file_key"))
        has_text = bool(clean_text) and not self._is_file_placeholder(clean_text)

        # ── Branch A: File only, no real text ──────────────────
        if has_file and not has_text:
            self._handle_file_only(chat_id, file_info)
            return

        # ── Branch B/C: Text (with or without file) ────────────
        self._handle_text_message(chat_id, clean_text, file_info, sender_name)

    def _handle_file_only(self, chat_id: str, file_info: dict):
        """User sent a file without instructions. Download and wait for text."""
        local_path = self._download_attachment(chat_id, file_info, "")

        if not local_path:
            self.api.send_text(chat_id, "文件下载失败，请重试。", "chat_id")
            return

        file_name = file_info.get("file_name", "unknown")
        # Get actual file size from downloaded file
        file_size = file_info.get("file_size", 0)
        if file_size == 0 and local_path and os.path.exists(local_path):
            file_size = os.path.getsize(local_path)
        size_str = self._format_size(file_size)

        # Store as pending file
        self.sessions.add_pending_file(chat_id, {
            "path": local_path,
            "name": file_name,
            "size": file_size,
        })

        # Send receipt card
        pending_count = len(self.sessions.get_pending_files(chat_id))
        card_body = (
            f"**文件名**: {file_name}\n"
            f"**大小**: {size_str}\n\n"
            f"{'已排队等待处理' if pending_count > 1 else '请发送消息说明需要做什么'}\n"
            f"例如: \"分析这个文件\"、\"把里面的数据提取出来\""
        )
        self.api.send_interactive_card(
            chat_id, f"📎 已收到 {file_name}", card_body, "chat_id"
        )
        logger.info(f"Pending file: {file_name} for {chat_id}")

    def _handle_text_message(
        self, chat_id: str, text: str, file_info: dict, sender_name: str
    ):
        """User sent text (possibly with an attached file). Bundle and send to Claude."""
        # Collect files: pending ones + file in this message
        all_files: list[dict] = []
        pending = self.sessions.get_pending_files(chat_id)

        # Download current file if present
        if file_info.get("file_key"):
            local_path = self._download_attachment(chat_id, file_info, sender_name)
            if local_path:
                all_files.append({
                    "path": local_path,
                    "name": file_info.get("file_name", "unknown"),
                    "just_sent": True,
                })

        # Add previously pending files
        for pf in pending:
            pf_copy = dict(pf)
            pf_copy["just_sent"] = False
            all_files.append(pf_copy)

        # Build message for Claude
        claude_message = self._build_bundled_message(text, all_files)

        # Get session params
        session = self.sessions.get(chat_id) or {}
        stored_session_id = session.get("session_id", "")
        model = session.get("model", "") or None
        workdir = session.get("workdir", "") or self._default_workdir(chat_id)

        # Send processing card (faster feedback than plain text)
        file_hint = f" + {len(all_files)} 个文件" if all_files else ""
        self.api.send_interactive_card(
            chat_id, "🤔 Claude 思考中...",
            f"正在处理: {text[:80]}{'...' if len(text) > 80 else ''}{file_hint}",
            "chat_id",
        )

        # Get or create persistent Claude session
        try:
            claude_session = self.claude.get_session(
                chat_id=chat_id,
                workdir=workdir,
                session_id=stored_session_id,
                model=model or "",
            )
        except Exception as e:
            logger.error(f"Failed to get Claude session: {e}")
            self.api.send_text(chat_id, f"Claude 启动失败: {e}", "chat_id")
            return

        # Send message to persistent session
        result = claude_session.send(claude_message)

        # Track session_id if newly created
        new_session_id = result.get("session_id", "")
        if new_session_id and new_session_id != stored_session_id:
            self.sessions.set(chat_id, session_id=new_session_id)

        # Clear pending files after successful send
        self.sessions.clear_pending_files(chat_id)

        # Update session store
        self.sessions.set(
            chat_id,
            message_count=session.get("message_count", 0) + 1,
        )

        # Send response
        elapsed = result.get("elapsed", 0)
        response_text = result["response"]
        if not response_text:
            response_text = "Claude 未返回响应，请重试。"

        # Send completion card (bare — response text comes separately)
        self.api.send_interactive_card(
            chat_id, f"✅ 完成 ({elapsed:.0f}s)",
            response_text[:500] + ("..." if len(response_text) > 500 else ""),
            "chat_id",
        )

        # Send full response as text for readability
        self._send_long_text(chat_id, response_text)

        # Auto-detect and send output files
        self._auto_send_files(chat_id, response_text, workdir)

    # ── command handling ────────────────────────────────────────

    def _handle_command(self, chat_id: str, text: str, sender_id: str):
        """Route bridge commands."""
        parts = text.strip().split(maxsplit=1)
        cmd = parts[0].lower()
        arg = parts[1] if len(parts) > 1 else ""

        if cmd == "/clear":
            self._cmd_clear(chat_id)
        elif cmd == "/help":
            self.api.send_text(chat_id, HELP_MESSAGE, "chat_id")
        elif cmd == "/status":
            self._cmd_status(chat_id)
        elif cmd == "/resume":
            self._cmd_resume(chat_id, arg)
        elif cmd == "/model":
            self._cmd_model(chat_id, arg)
        elif cmd == "/file":
            self._cmd_file(chat_id, arg)
        elif cmd == "/workdir":
            self._cmd_workdir(chat_id, arg)
        elif cmd == "/users":
            self._cmd_users(chat_id, sender_id)
        elif cmd == "/stats":
            self._cmd_stats(chat_id, sender_id)
        else:
            # Unknown slash command → pass through to Claude
            session = self.sessions.get(chat_id) or {}
            workdir = session.get("workdir", "") or self._default_workdir(chat_id)
            self.api.send_text(chat_id, "正在处理...", "chat_id")
            try:
                claude_session = self.claude.get_session(
                    chat_id=chat_id,
                    workdir=workdir,
                    session_id=session.get("session_id", ""),
                    model=session.get("model", "") or "",
                )
                result = claude_session.send(text)
                self.api.send_text(chat_id, result["response"], "chat_id")
            except Exception as e:
                self.api.send_text(chat_id, f"Claude 调用失败: {e}", "chat_id")

    def _cmd_clear(self, chat_id: str):
        session = self.sessions.get(chat_id)
        dirs_to_clean = []
        if session:
            dirs_to_clean = [
                session.get("workdir", ""),
                session.get("downloads_dir", ""),
                session.get("uploads_dir", ""),
            ]

        # Stop persistent Claude session and clear pending files
        self.claude.stop_session(chat_id)
        self.sessions.clear_pending_files(chat_id)
        self.sessions.delete(chat_id)

        if self.config.session.cleanup_on_clear:
            for d in dirs_to_clean:
                if d and d.startswith(self.config.data_dir) and os.path.isdir(d):
                    try:
                        shutil.rmtree(d)
                        logger.info(f"Cleaned up: {d}")
                    except Exception as e:
                        logger.warning(f"Cleanup failed for {d}: {e}")

        self.api.send_text(
            chat_id,
            "上下文已清除。下次消息将开始新会话。",
            "chat_id",
        )

    def _cmd_status(self, chat_id: str):
        session = self.sessions.get(chat_id)
        if not session:
            self.api.send_text(chat_id, "暂无活跃会话。发送消息即可开始。", "chat_id")
            return
        ttl = self.config.session.timeout - (time.time() - session.get("last_activity", 0))
        ttl_str = f"{int(ttl / 60)} 分钟" if ttl > 0 else "已过期"
        msg = (
            f"**会话状态**\n"
            f"• Session ID: {session.get('session_id', '新会话')[:20]}...\n"
            f"• 模型: {session.get('model') or self.config.claude_cli.model or '默认'}\n"
            f"• 消息数: {session.get('message_count', 0)}\n"
            f"• 工作目录: {session.get('workdir', '无')}\n"
            f"• 剩余超时: {ttl_str}\n"
            f"• 类型: {'群聊' if session.get('chat_type') == 'group' else '私聊'}"
        )
        self.api.send_text(chat_id, msg, "chat_id")

    def _cmd_resume(self, chat_id: str, arg: str):
        if arg:
            self.sessions.set(chat_id, session_id=arg)
            self.api.send_text(chat_id, f"已切换到会话 {arg}", "chat_id")
            return

        # List recent sessions for this workdir
        session = self.sessions.get(chat_id) or {}
        workdir = session.get("workdir", "") or self._default_workdir(chat_id)
        recent_id = ClaudeCLIManager.find_recent_session(workdir)
        current = session.get("session_id", "")

        lines = ["**可用会话**:", ""]
        if current:
            lines.append(f"• 当前: {current[:30]}...")
        if recent_id and recent_id != current:
            lines.append(f"• 最近: {recent_id[:30]}...")
        if not current and not recent_id:
            lines.append("• 暂无历史会话")
        lines.append("")
        lines.append("使用 /resume <id> 切换到指定会话")

        self.api.send_text(chat_id, "\n".join(lines), "chat_id")

    def _cmd_model(self, chat_id: str, arg: str):
        valid_models = {"sonnet", "opus", "haiku"}
        if not arg:
            current = (self.sessions.get(chat_id) or {}).get("model") or self.config.claude_cli.model or "默认"
            self.api.send_text(
                chat_id,
                f"当前模型: {current}\n使用 /model sonnet / opus / haiku 切换",
                "chat_id",
            )
            return
        model = arg.lower()
        if model not in valid_models:
            self.api.send_text(chat_id, f"无效模型。可选: {', '.join(valid_models)}", "chat_id")
            return
        self.sessions.set(chat_id, model=model)
        self.api.send_text(chat_id, f"已切换模型为 {model}，下次对话生效。", "chat_id")

    def _cmd_file(self, chat_id: str, arg: str):
        session = self.sessions.get(chat_id) or {}
        workdir = session.get("workdir", "") or self._default_workdir(chat_id)
        uploads_dir = session.get("uploads_dir", "")

        if not arg:
            self.api.send_text(chat_id, "用法: /file <文件名>\n如 /file report.pdf", "chat_id")
            return

        # Search for file
        found = FileHandler(None).resolve_path(arg)  # dummy init
        if not found:
            # Search in uploads and workdir manually
            for search_dir in (uploads_dir, workdir):
                if not search_dir or not os.path.isdir(search_dir):
                    continue
                p = Path(search_dir) / arg
                if p.exists() and p.is_file():
                    found = str(p.resolve())
                    break
                # Try suffix match
                for f in Path(search_dir).iterdir():
                    if f.is_file() and f.name.endswith(arg):
                        found = str(f.resolve())
                        break
                if found:
                    break

        if not found:
            self.api.send_text(chat_id, f"未找到文件: {arg}", "chat_id")
            return

        try:
            self.api.send_file(chat_id, found, "chat_id")
            self.api.send_text(chat_id, f"已发送: {Path(found).name}", "chat_id")
        except Exception as e:
            logger.error(f"Failed to send file {found}: {e}")
            self.api.send_text(chat_id, f"发送文件失败: {e}", "chat_id")

    def _cmd_workdir(self, chat_id: str, arg: str):
        session = self.sessions.get(chat_id) or {}
        current = session.get("workdir", "") or self._default_workdir(chat_id)

        if not arg:
            self.api.send_text(chat_id, f"当前工作目录: {current}", "chat_id")
            return

        if arg == "reset":
            new_workdir = self._default_workdir(chat_id)
            os.makedirs(new_workdir, exist_ok=True)
            old_session = session.get("session_id", "")
            # Stop old persistent session
            self.claude.stop_session(chat_id)
            self.sessions.set(chat_id, workdir=new_workdir, session_id="")
            self.api.send_text(
                chat_id,
                f"已恢复默认工作目录: {new_workdir}\n将开始新会话（原会话 {old_session[:16]}... 保留）。",
                "chat_id",
            )
            return

        # User specified a path
        target = Path(arg).resolve()
        if not target.exists():
            self.api.send_text(chat_id, f"目录不存在: {arg}", "chat_id")
            return
        if not target.is_dir():
            self.api.send_text(chat_id, f"路径不是目录: {arg}", "chat_id")
            return

        old_session = session.get("session_id", "")
        # Stop old persistent session
        self.claude.stop_session(chat_id)
        self.sessions.set(chat_id, workdir=str(target), session_id="")
        self.api.send_text(
            chat_id,
            f"已切换工作目录到: {target}\n将开始新会话。",
            "chat_id",
        )

    def _cmd_users(self, chat_id: str, sender_id: str):
        if not self._is_admin(sender_id):
            self.api.send_text(chat_id, "此命令仅管理员可用。", "chat_id")
            return

        sessions = self.sessions.list_all()
        if not sessions:
            self.api.send_text(chat_id, "当前无活跃会话。", "chat_id")
            return

        lines = [f"**活跃会话 ({len(sessions)} 个)**:", ""]
        for s in sessions:
            name = s.get("chat_name") or s["chat_id"]
            msg_count = s.get("message_count", 0)
            ago = int((time.time() - s.get("last_activity", 0)) / 60)
            lines.append(
                f"• {name[:20]} | {s.get('chat_type', 'dm')} | "
                f"{msg_count} 条消息 | {ago} 分钟前"
            )
        self.api.send_text(chat_id, "\n".join(lines), "chat_id")

    def _cmd_stats(self, chat_id: str, sender_id: str):
        if not self._is_admin(sender_id):
            self.api.send_text(chat_id, "此命令仅管理员可用。", "chat_id")
            return

        sessions = self.sessions.list_all()
        total_msgs = sum(s.get("message_count", 0) for s in sessions)
        uptime = int((time.time() - self._started_at) / 60)

        msg = (
            f"**使用统计**\n"
            f"• 活跃会话: {len(sessions)}\n"
            f"• 总消息数: {total_msgs}\n"
            f"• 运行时间: {uptime} 分钟"
        )
        self.api.send_text(chat_id, msg, "chat_id")

    # ── helpers ─────────────────────────────────────────────────

    def _check_permission(self, sender_id: str) -> bool:
        perm = self.config.permissions
        if perm.blocked_users and sender_id in perm.blocked_users:
            logger.info(f"Blocked user {sender_id}")
            return False
        if perm.allowed_users and sender_id not in perm.allowed_users:
            logger.info(f"User {sender_id} not in allowed list")
            return False
        return True

    def _is_admin(self, sender_id: str) -> bool:
        return sender_id in self.config.permissions.admin_users

    def _check_mention(self, chat_type: str, text: str) -> bool:
        if chat_type != "group":
            return True
        if not self.config.permissions.group_chat_require_mention:
            return True
        # Check if message contains @mention of the bot
        if not self._bot_open_id:
            try:
                info = self.api.get_bot_info()
                self._bot_open_id = info.get("open_id", "")
            except Exception:
                pass
        bot_id = self._bot_open_id
        if bot_id and f'<at user_id="{bot_id}">' in text:
            return True
        if bot_id and f"{bot_id}" in text:
            return True
        # Also check for @ in plain text (some Feishu versions strip at tag)
        if text.startswith("@") or "在群聊中@机器人" in text:
            return True

        logger.debug(f"Ignoring non-@ message in group chat")
        return False

    @staticmethod
    def _strip_mention(text: str) -> str:
        """Remove @mention tags from message text before passing to Claude."""
        text = re.sub(r'<at[^>]*>.*?</at>', '', text).strip()
        text = re.sub(r'@\S+\s*', '', text, count=3).strip()
        return text

    def _maybe_welcome(self, chat_id: str, chat_type: str, sender_name: str):
        if not self.config.permissions.welcome_new_user:
            return
        if self.sessions.exists(chat_id):
            return
        self.api.send_text(chat_id, WELCOME_MESSAGE, "chat_id")
        logger.info(f"New user: {sender_name} ({chat_id}) type={chat_type}")

    def _init_session(self, chat_id: str, chat_type: str, sender_name: str, sender_id: str):
        workdir = self._default_workdir(chat_id)
        downloads_dir = os.path.join(self.config.data_dir, "downloads", chat_id)
        uploads_dir = os.path.join(self.config.data_dir, "uploads", chat_id)

        for d in (workdir, downloads_dir, uploads_dir):
            os.makedirs(d, exist_ok=True)

        self.sessions.set(
            chat_id,
            chat_type=chat_type,
            chat_name=sender_name,
            participants=[sender_id],
            workdir=workdir,
            downloads_dir=downloads_dir,
            uploads_dir=uploads_dir,
        )
        logger.info(f"Initialized session for {chat_id} at {workdir}")

    def _default_workdir(self, chat_id: str) -> str:
        if self.config.claude_cli.shared_workdir and self.config.claude_cli.workdir_base:
            return self.config.claude_cli.workdir_base
        base = self.config.claude_cli.workdir_base or os.path.join(self.config.data_dir, "workdirs")
        if not os.path.isabs(base):
            base = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), base)
        return os.path.join(base, chat_id)

    def _get_chat_lock(self, chat_id: str) -> threading.Lock:
        with self._locks_lock:
            if chat_id not in self._per_chat_locks:
                self._per_chat_locks[chat_id] = threading.Lock()
            return self._per_chat_locks[chat_id]

    def _download_attachment(self, chat_id: str, file_info: dict, sender_name: str) -> str:
        try:
            message_id = file_info.get("message_id", "")
            file_key = file_info.get("file_key", "")
            file_name = file_info.get("file_name", "download")

            file_type = file_info.get("file_type", "file")
            file_bytes = self.api.download_file(message_id, file_key, file_type)
            # Use per-chat subdirectory
            save_dir = Path(self.config.data_dir) / "downloads" / chat_id
            save_dir.mkdir(parents=True, exist_ok=True)
            timestamp = int(time.time())
            safe_name = Path(file_name).name
            local_path = save_dir / f"{timestamp}_{safe_name}"
            with open(local_path, "wb") as f:
                f.write(file_bytes)
            logger.info(f"Downloaded file to {local_path}")
            return str(local_path.resolve())
        except Exception as e:
            logger.error(f"Failed to download attachment: {e}")
            return ""

    def _send_long_text(self, chat_id: str, text: str):
        """Send text to Feishu, splitting if exceeds message length limit."""
        max_len = 25000
        if len(text) <= max_len:
            self.api.send_text(chat_id, text, "chat_id")
            return
        chunks = [text[i:i+max_len] for i in range(0, len(text), max_len)]
        for i, chunk in enumerate(chunks):
            prefix = f"[{i+1}/{len(chunks)}]\n" if len(chunks) > 1 else ""
            self.api.send_text(chat_id, prefix + chunk, "chat_id")

    @staticmethod
    def _is_file_placeholder(text: str) -> bool:
        """Check if text is just a file placeholder (not real user text)."""
        return text.startswith("[file:") or text.startswith("[image") or text.startswith("[audio")

    @staticmethod
    def _format_size(size: int) -> str:
        if size < 1024:
            return f"{size} B"
        elif size < 1024 * 1024:
            return f"{size / 1024:.1f} KB"
        else:
            return f"{size / (1024 * 1024):.1f} MB"

    @staticmethod
    def _build_bundled_message(text: str, files: list[dict]) -> str:
        """Build a Claude message bundling text and file references.

        Distinguishes between files just sent and previously pending files.
        """
        if not files:
            return text

        parts = []
        just_sent = [f for f in files if f.get("just_sent")]
        earlier = [f for f in files if not f.get("just_sent")]

        if just_sent:
            parts.append("用户刚刚发来了文件:")
            for f in just_sent:
                parts.append(f"  - {f['path']} ({f['name']})")
        if earlier:
            parts.append("用户之前发来了文件(未处理):")
            for f in earlier:
                parts.append(f"  - {f['path']} ({f['name']})")

        parts.append(f"\n用户需求: {text}")
        parts.append("\n请读取并分析这些文件。")
        return "\n".join(parts)

    @staticmethod
    def _build_claude_message(text: str, file_path: str) -> str:
        """Simple single-file message (kept for backward compatibility)."""
        if file_path:
            return (
                f"用户通过飞书发来一个文件，已保存到本地:\n{file_path}\n\n"
                f"用户消息: {text}\n\n请读取并分析这个文件。"
            )
        return text

    def _auto_send_files(self, chat_id: str, response_text: str, workdir: str):
        """Detect file paths in Claude's response and auto-send them."""
        found_paths: set[str] = set()

        # Absolute paths
        for match in ABS_PATH_PATTERN.finditer(response_text):
            p = match.group(1)
            if os.path.exists(p) and os.path.isfile(p):
                found_paths.add(p)

        # Paths relative to workdir
        for match in PATH_PATTERN.finditer(response_text):
            rel_path = match.group(1) if match.lastindex and match.group(1) else ""
            if rel_path and not os.path.isabs(rel_path):
                abs_path = os.path.join(workdir, rel_path)
                if os.path.exists(abs_path) and os.path.isfile(abs_path):
                    found_paths.add(abs_path)

        if not found_paths:
            return

        sent = 0
        max_send = 5
        for fp in list(found_paths)[:max_send]:
            try:
                self.api.send_file(chat_id, fp, "chat_id")
                sent += 1
            except Exception as e:
                logger.warning(f"Auto-send failed for {fp}: {e}")

        if len(found_paths) > max_send:
            remaining = list(found_paths)[max_send:]
            names = ", ".join(Path(p).name for p in remaining)
            self.api.send_text(
                chat_id,
                f"还有 {len(remaining)} 个文件未发送: {names}\n使用 /file <文件名> 索取。",
                "chat_id",
            )
