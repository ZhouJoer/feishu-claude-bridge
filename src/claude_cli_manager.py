"""Claude CLI process manager — persistent stream-json mode.

Each chat gets a long-lived Claude subprocess. Messages are sent via
stdin in stream-json format; responses are read from stdout as JSON lines.
Processes are auto-restarted on crash, preserving context via --session-id.
"""

import json
import logging
import os
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Optional

from .config import ClaudeCLIConfig

logger = logging.getLogger(__name__)


class PersistentClaudeSession:
    """A long-running Claude CLI subprocess using stream-json protocol.

    Input format (one JSON line per message):
      {"type":"user","message":{"role":"user","content":[{"type":"text","text":"..."}]}}

    Output format (JSON lines stream):
      {"type":"system","subtype":"init","session_id":"...",...}
      {"type":"assistant","message":{"content":[...]},...}
      {"type":"result","subtype":"success","result":"...","session_id":"...",...}
    """

    def __init__(
        self,
        workdir: str,
        session_id: Optional[str] = None,
        model: Optional[str] = None,
        binary: str = "claude",
        timeout: int = 300,
        extra_args: Optional[list[str]] = None,
        no_thinking: bool = True,
    ):
        self.workdir = workdir
        self.session_id = session_id or str(uuid.uuid4())
        self.model = model
        self.binary = binary
        self.timeout = timeout
        self.extra_args = extra_args or []
        self.no_thinking = no_thinking

        self._proc: Optional[subprocess.Popen] = None
        self._lock = threading.Lock()
        self._started = False
        self._init_read = False  # init message consumed yet?

        self._start()

    # ── public API ──────────────────────────────────────────────

    def send(self, text: str) -> dict:
        """Send a user message and wait for the response."""
        with self._lock:
            return self._send_locked(text)

    def stop(self):
        """Terminate the Claude process."""
        with self._lock:
            self._kill()

    def is_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def restart(self):
        """Force-restart the process, preserving session_id."""
        with self._lock:
            self._kill()
            self._start()

    # ── internal ────────────────────────────────────────────────

    def _start(self):
        """Launch the Claude CLI subprocess. Does NOT read init — that
        happens lazily on the first send(), because Claude only outputs
        after receiving input."""
        args = [
            self.binary,
            "-p",
            "--input-format", "stream-json",
            "--output-format", "stream-json",
            "--verbose",
            "--session-id", self.session_id,
        ]
        if self.model:
            args.extend(["--model", self.model])
        if self.extra_args:
            args.extend(self.extra_args)

        env = os.environ.copy()
        env["NO_COLOR"] = "1"

        logger.info(f"Starting Claude session {self.session_id[:16]}... "
                     f"cwd={self.workdir}")

        try:
            self._proc = subprocess.Popen(
                args,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                encoding="utf-8",
                errors="replace",
                cwd=self.workdir,
                env=env,
            )
            self._started = time.time()
            self._init_read = False
            logger.info(f"Claude process started: {self.session_id[:16]}")
        except FileNotFoundError:
            logger.error(f"Claude binary not found: {self.binary}")
            self._proc = None
            raise
        except Exception as e:
            logger.error(f"Failed to start Claude: {e}")
            self._proc = None
            raise

    def _send_locked(self, text: str) -> dict:
        """Send message and read response. Caller must hold self._lock."""
        started = time.time()

        # Ensure process is alive, restart if needed
        if not self.is_alive():
            logger.warning(f"Claude process dead, restarting {self.session_id[:16]}")
            self._restart_with_conflict_handling()

        # Build and send message (must send BEFORE reading — Claude
        # only outputs after receiving input)
        msg = json.dumps({
            "type": "user",
            "message": {
                "role": "user",
                "content": [{"type": "text", "text": text}],
            },
        }, ensure_ascii=False)

        try:
            self._proc.stdin.write(msg + "\n")
            self._proc.stdin.flush()
        except (BrokenPipeError, OSError) as e:
            logger.warning(f"Write to Claude failed: {e}")
            self._restart_with_conflict_handling()
            try:
                self._proc.stdin.write(msg + "\n")
                self._proc.stdin.flush()
            except Exception as e2:
                return {
                    "response": f"Claude 通信失败: {e2}",
                    "session_id": self.session_id,
                    "success": False,
                    "returncode": -1,
                    "elapsed": time.time() - started,
                }

        # Read response stream. First line is the init message
        # (if first call), followed by assistant/text and finally result.
        response_parts = []
        result_data = {"is_error": False, "result": ""}

        try:
            for line in self._proc.stdout:
                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    continue

                msg_type = data.get("type")

                # Consume init message on first call
                if msg_type == "system":
                    if data.get("subtype") == "init":
                        sid = data.get("session_id", "")
                        if sid:
                            self.session_id = sid
                        self._init_read = True
                    continue

                if msg_type == "assistant":
                    for item in data.get("message", {}).get("content", []):
                        if item.get("type") == "text":
                            response_parts.append(item["text"])

                elif msg_type == "result":
                    result_data = data
                    break
        except Exception as e:
            logger.error(f"Error reading Claude response: {e}")
            elapsed = time.time() - started
            if response_parts:
                return {
                    "response": "".join(response_parts),
                    "session_id": self.session_id,
                    "success": True,
                    "returncode": 0,
                    "elapsed": elapsed,
                }
            return {
                "response": f"读取 Claude 响应时出错: {e}",
                "session_id": self.session_id,
                "success": False,
                "returncode": -1,
                "elapsed": elapsed,
            }

        elapsed = time.time() - started
        response_text = "".join(response_parts)

        is_error = result_data.get("is_error", False)
        if is_error:
            error_msg = result_data.get("result", "") or result_data.get("error", "") or ""
            logger.warning(f"Claude error: {error_msg[:300]}")

            # Session conflict: generate new ID and retry once
            if "already in use" in error_msg.lower():
                logger.info("Session conflict in response, rotating session_id and retrying")
                old_sid = self.session_id
                self.session_id = str(uuid.uuid4())
                self._kill()
                self._start()
                if self.is_alive():
                    logger.info(f"Retrying with new session_id {self.session_id[:16]} "
                                f"(was {old_sid[:16]})")
                    return self._send_locked(text)

            # If we got no text, use the error as response
            if not response_text and error_msg:
                response_text = error_msg

        # If still empty, check stderr for clues
        if not response_text:
            try:
                stderr_out = self._proc.stderr.read(4096) if self._proc and self._proc.stderr else ""
                if stderr_out:
                    stderr_str = stderr_out if isinstance(stderr_out, str) else stderr_out.decode("utf-8", errors="replace")
                    logger.error(f"Claude stderr: {stderr_str[:500]}")

                    # Check for session conflict
                    if "already in use" in stderr_str.lower():
                        logger.info("Session conflict detected via stderr, rotating session_id and retrying")
                        self.session_id = str(uuid.uuid4())
                        self._kill()
                        self._start()
                        if self.is_alive():
                            return self._send_locked(text)

                    response_text = f"Claude 错误: {stderr_str[:200]}"
            except Exception:
                pass

        logger.debug(f"Claude: {len(response_text)} chars in {elapsed:.1f}s")

        return {
            "response": response_text,
            "session_id": self.session_id,
            "success": not is_error,
            "returncode": 0 if not is_error else 1,
            "elapsed": elapsed,
        }

    def _restart_with_conflict_handling(self):
        """Restart the process, handling session-id conflicts by generating
        a fresh UUID when the old session is still locked."""
        self._kill()
        try:
            self._start()
        except Exception:
            pass

        # If process died immediately, check stderr for session conflict
        if not self.is_alive():
            stderr = self._read_stderr()
            if stderr and "already in use" in stderr.lower():
                logger.info("Session conflict detected, generating new session_id")
                self.session_id = str(uuid.uuid4())
                self._start()
                return
            self._start()

    def _read_stderr(self) -> str:
        """Read any available stderr output from the process (non-blocking)."""
        if not self._proc or not self._proc.stderr:
            return ""
        try:
            import select
            ready, _, _ = select.select([self._proc.stderr], [], [], 0.1)
            if ready:
                return self._proc.stderr.read(8192) or ""
        except Exception:
            try:
                return self._proc.stderr.read(8192) or ""
            except Exception:
                pass
        return ""

    def _kill(self):
        """Kill the Claude subprocess."""
        if self._proc:
            try:
                self._proc.stdin.close()
            except Exception:
                pass
            try:
                self._proc.terminate()
                self._proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self._proc.kill()
            except Exception:
                pass
            self._proc = None
            logger.info(f"Stopped Claude session {self.session_id[:16]}")


class ClaudeCLIManager:
    """Manages a pool of persistent Claude CLI sessions, keyed by chat_id."""

    def __init__(self, config: ClaudeCLIConfig):
        self.config = config
        self._sessions: dict[str, PersistentClaudeSession] = {}
        self._lock = threading.Lock()

    def get_session(
        self,
        chat_id: str,
        workdir: str,
        session_id: str = "",
        model: str = "",
    ) -> PersistentClaudeSession:
        """Get or create a persistent Claude session for chat_id."""
        with self._lock:
            if chat_id in self._sessions:
                sess = self._sessions[chat_id]
                # Check if still alive
                if sess.is_alive():
                    return sess
                # Dead — remove and recreate
                logger.warning(f"Dead session for {chat_id}, recreating")
                del self._sessions[chat_id]

            effective_model = model or self.config.model
            effective_session_id = session_id or ""  # empty = new UUID

            sess = PersistentClaudeSession(
                workdir=workdir,
                session_id=effective_session_id if effective_session_id else None,
                model=effective_model if effective_model else None,
                binary=self.config.binary,
                timeout=self.config.timeout,
                extra_args=self.config.extra_args,
                no_thinking=self.config.no_thinking,
            )
            self._sessions[chat_id] = sess
            return sess

    def stop_session(self, chat_id: str):
        """Stop and remove the persistent session for chat_id."""
        with self._lock:
            sess = self._sessions.pop(chat_id, None)
            if sess:
                sess.stop()

    def restart_session(self, chat_id: str):
        """Restart the session for chat_id with a new session_id."""
        with self._lock:
            sess = self._sessions.pop(chat_id, None)
            if sess:
                sess.stop()

    def call(
        self,
        message: str,
        session_id: Optional[str] = None,
        model: Optional[str] = None,
        workdir: Optional[str] = None,
        chat_id: str = "",
    ) -> dict:
        """Convenience method: get session and send message.

        This is the bridge between the old one-shot API and the new
        persistent API. It's kept for backward compatibility in tests.
        """
        effective_workdir = workdir or os.getcwd()
        if not chat_id:
            chat_id = session_id or "default"

        sess = self.get_session(
            chat_id=chat_id,
            workdir=effective_workdir,
            session_id=session_id or "",
            model=model or "",
        )
        return sess.send(message)

    @staticmethod
    def find_recent_session(workdir: str) -> Optional[str]:
        """Find most recent session file in ~/.claude/projects/."""
        projects_dir = Path.home() / ".claude" / "projects"
        if not projects_dir.exists():
            return None
        newest_time = 0
        newest_id = None
        for project_dir in projects_dir.iterdir():
            if not project_dir.is_dir():
                continue
            for session_file in project_dir.glob("*.json"):
                try:
                    mtime = session_file.stat().st_mtime
                    if mtime > newest_time:
                        newest_time = mtime
                        newest_id = session_file.stem
                except OSError:
                    continue
        return newest_id

    def stop_all(self):
        """Stop all persistent sessions."""
        with self._lock:
            for sess in self._sessions.values():
                sess.stop()
            self._sessions.clear()
