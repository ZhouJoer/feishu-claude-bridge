"""File handling for Feishu upload/download operations."""

import os
import time
import logging
import mimetypes
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)


class FileHandler:
    """Handles file storage, downloads from Feishu, and prep for upload.

    Files from Feishu users are stored in <data_dir>/downloads/.
    Files to send to Feishu users are read from <data_dir>/uploads/.
    """

    def __init__(self, data_dir: str):
        self.download_dir = Path(data_dir) / "downloads"
        self.upload_dir = Path(data_dir) / "uploads"
        self.download_dir.mkdir(parents=True, exist_ok=True)
        self.upload_dir.mkdir(parents=True, exist_ok=True)

    def save_downloaded_file(
        self, file_name: str, content: bytes
    ) -> str:
        """Save downloaded file content to disk.

        Returns absolute path to saved file.
        """
        # Avoid path traversal
        safe_name = Path(file_name).name
        timestamp = int(time.time())
        local_path = self.download_dir / f"{timestamp}_{safe_name}"
        with open(local_path, "wb") as f:
            f.write(content)
        logger.info(f"Saved downloaded file: {local_path}")
        return str(local_path.resolve())

    def list_downloaded_files(self) -> list[dict]:
        """List files that have been downloaded from Feishu."""
        files = []
        for f in sorted(self.download_dir.iterdir(), key=os.path.getmtime, reverse=True):
            if f.is_file():
                stat = f.stat()
                ext = f.suffix.lower()
                files.append({
                    "path": str(f.resolve()),
                    "name": f.name,
                    "size": stat.st_size,
                    "modified": stat.st_mtime,
                    "type": ext,
                })
        return files

    def list_uploadable_files(self) -> list[dict]:
        """List files available in the uploads directory."""
        files = []
        for f in sorted(self.upload_dir.iterdir(), key=os.path.getmtime, reverse=True):
            if f.is_file():
                stat = f.stat()
                ext = f.suffix.lower()
                files.append({
                    "path": str(f.resolve()),
                    "name": f.name,
                    "size": stat.st_size,
                    "modified": stat.st_mtime,
                    "type": ext,
                })
        return files

    def resolve_path(self, path_or_name: str) -> Optional[str]:
        """Resolve a file path or name in uploads or downloads directory.

        Tries:
        1. Direct path
        2. Path relative to uploads/ (exact match)
        3. Path relative to downloads/ (exact match)
        4. Filename suffix match in downloads/ (handles timestamp-prefixed files)
        5. Filename suffix match in uploads/
        Returns resolved absolute path, or None if not found.
        """
        p = Path(path_or_name)
        if p.exists() and p.is_file():
            return str(p.resolve())

        # 2-3: Exact match in managed directories
        candidates = [
            self.upload_dir / p.name,
            self.download_dir / p.name,
        ]
        for c in candidates:
            if c.exists() and c.is_file():
                return str(c.resolve())

        # 4-5: Suffix match — files may have prefixes like "timestamp_filename.ext"
        # Search for files ending with the given name
        name = p.name
        if name:
            for directory in (self.download_dir, self.upload_dir):
                if not directory.exists():
                    continue
                for f in directory.iterdir():
                    if f.is_file() and f.name.endswith(name):
                        return str(f.resolve())

        return None

    def get_file_info(self, path: str) -> Optional[dict]:
        """Get file metadata for a local file."""
        p = Path(path)
        if not p.exists() or not p.is_file():
            return None
        stat = p.stat()
        mime_type, _ = mimetypes.guess_type(str(p))
        return {
            "path": str(p.resolve()),
            "name": p.name,
            "size": stat.st_size,
            "mime_type": mime_type or "application/octet-stream",
            "modified": stat.st_mtime,
        }

    def cleanup_old_files(self, max_age_hours: int = 24):
        """Remove downloaded files older than max_age_hours."""
        now = time.time()
        cutoff = now - (max_age_hours * 3600)
        for d in [self.download_dir, self.upload_dir]:
            for f in d.iterdir():
                if f.is_file() and f.stat().st_mtime < cutoff:
                    f.unlink()
                    logger.debug(f"Cleaned up old file: {f}")
