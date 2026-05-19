"""Minimal session store for feishu-bridge relay mode.

Maps chat_id to session metadata. Claude CLI manages its own
session files in ~/.claude/projects/ — the bridge only stores
enough to route messages and manage temp directories.
"""

import json
import logging
import os
import threading
import time
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class SessionStore:
    """Thread-safe key-value store mapping chat_id to session state.

    Persisted to a JSON file on every mutation for crash recovery.
    """

    def __init__(self, data_dir: str):
        self._lock = threading.Lock()
        self._sessions: dict[str, dict] = {}
        self._processed_messages: set[str] = set()
        self._max_processed = 1000

        self._store_path = Path(data_dir) / "sessions.json"
        self._store_path.parent.mkdir(parents=True, exist_ok=True)
        self._load()

    # ── public API ──────────────────────────────────────────────

    def get(self, chat_id: str) -> Optional[dict]:
        """Return session data for chat_id, or None."""
        with self._lock:
            return self._sessions.get(chat_id, {}).copy() if chat_id in self._sessions else None

    def set(self, chat_id: str, **kwargs):
        """Create or update session data for chat_id.

        last_activity is auto-set to current time unless explicitly
        provided in kwargs (useful for testing expiry).
        """
        with self._lock:
            if chat_id not in self._sessions:
                self._sessions[chat_id] = self._default(chat_id)
            self._sessions[chat_id].update(kwargs)
            if "last_activity" not in kwargs:
                self._sessions[chat_id]["last_activity"] = time.time()
            self._save()

    def delete(self, chat_id: str):
        """Remove session data for chat_id."""
        with self._lock:
            self._sessions.pop(chat_id, None)
            self._save()

    def exists(self, chat_id: str) -> bool:
        with self._lock:
            return chat_id in self._sessions

    def list_all(self) -> list[dict]:
        """Return all active sessions."""
        with self._lock:
            return list(self._sessions.values())

    def list_expired(self, timeout_seconds: int) -> list[str]:
        """Return chat_ids that have been inactive past the timeout."""
        now = time.time()
        expired = []
        with self._lock:
            for chat_id, s in list(self._sessions.items()):
                if now - s.get("last_activity", 0) > timeout_seconds:
                    expired.append(chat_id)
        return expired

    def count(self) -> int:
        with self._lock:
            return len(self._sessions)

    # ── pending files ───────────────────────────────────────────

    def add_pending_file(self, chat_id: str, file_info: dict):
        """Queue a file for the next user message (user uploaded but hasn't
        given instructions yet)."""
        with self._lock:
            if chat_id not in self._sessions:
                self._sessions[chat_id] = self._default(chat_id)
            files = self._sessions[chat_id].setdefault("pending_files", [])
            files.append(file_info)
            self._save()

    def get_pending_files(self, chat_id: str) -> list[dict]:
        """Get and clear pending files for chat_id."""
        with self._lock:
            s = self._sessions.get(chat_id, {})
            return s.get("pending_files", [])

    def clear_pending_files(self, chat_id: str):
        """Clear pending files after they've been sent to Claude."""
        with self._lock:
            if chat_id in self._sessions:
                self._sessions[chat_id]["pending_files"] = []
                self._save()

    # ── message dedup ───────────────────────────────────────────

    def is_duplicate(self, message_id: str) -> bool:
        with self._lock:
            if message_id in self._processed_messages:
                return True
            self._processed_messages.add(message_id)
            if len(self._processed_messages) > self._max_processed:
                # trim oldest half
                to_remove = list(self._processed_messages)[: self._max_processed // 2]
                self._processed_messages.difference_update(to_remove)
            return False

    # ── internal ────────────────────────────────────────────────

    @staticmethod
    def _default(chat_id: str) -> dict:
        return {
            "chat_id": chat_id,
            "chat_type": "dm",
            "chat_name": "",
            "participants": [],
            "session_id": "",
            "model": "",
            "message_count": 0,
            "last_activity": time.time(),
            "created_at": time.time(),
            "workdir": "",
            "downloads_dir": "",
            "uploads_dir": "",
        }

    def _load(self):
        if not self._store_path.exists():
            return
        try:
            with open(self._store_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            self._sessions = data.get("sessions", {})
            self._processed_messages = set(data.get("processed", []))
            logger.info(f"Loaded {len(self._sessions)} sessions from {self._store_path}")
        except Exception as e:
            logger.warning(f"Failed to load sessions: {e}, starting fresh")

    def _save(self):
        try:
            data = {
                "sessions": self._sessions,
                "processed": list(self._processed_messages),
            }
            with open(self._store_path, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"Failed to save sessions: {e}")
