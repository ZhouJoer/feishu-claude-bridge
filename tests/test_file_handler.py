"""Tests for file_handler module."""

import os
import tempfile
from pathlib import Path

from src.file_handler import FileHandler


def test_save_downloaded_file():
    """Test saving a downloaded file."""
    with tempfile.TemporaryDirectory() as tmpdir:
        fh = FileHandler(tmpdir)

        path = fh.save_downloaded_file("test.pdf", b"pdf content here")
        assert Path(path).exists()

        saved = fh.list_downloaded_files()
        assert len(saved) == 1
        assert "test.pdf" in saved[0]["name"]
        assert saved[0]["size"] == 16  # "pdf content here"


def test_list_uploadable_files():
    """Test listing files in uploads directory."""
    with tempfile.TemporaryDirectory() as tmpdir:
        fh = FileHandler(tmpdir)

        # Create a file in uploads
        upload_file = fh.upload_dir / "report.txt"
        upload_file.write_text("report content", encoding="utf-8")

        files = fh.list_uploadable_files()
        assert len(files) == 1
        assert "report.txt" in files[0]["name"]


def test_resolve_path_direct():
    """Test resolving file by direct path."""
    with tempfile.TemporaryDirectory() as tmpdir:
        fh = FileHandler(tmpdir)

        test_file = Path(tmpdir) / "direct.txt"
        test_file.write_text("hello", encoding="utf-8")

        resolved = fh.resolve_path(str(test_file))
        assert resolved == str(test_file.resolve())


def test_resolve_path_by_name():
    """Test resolving file by name only (search downloads)."""
    with tempfile.TemporaryDirectory() as tmpdir:
        fh = FileHandler(tmpdir)

        saved = fh.save_downloaded_file("data.csv", b"a,b,c\n1,2,3")

        resolved = fh.resolve_path("data.csv")
        assert resolved == saved


def test_resolve_path_not_found():
    """Test resolving for non-existent file returns None."""
    with tempfile.TemporaryDirectory() as tmpdir:
        fh = FileHandler(tmpdir)
        resolved = fh.resolve_path("nonexistent.txt")
        assert resolved is None


def test_get_file_info():
    """Test getting file metadata."""
    with tempfile.TemporaryDirectory() as tmpdir:
        fh = FileHandler(tmpdir)

        saved_path = fh.save_downloaded_file("photo.png", b"fake png data")

        info = fh.get_file_info(saved_path)
        assert info is not None
        assert info["name"] == Path(saved_path).name
        assert info["size"] == 13

        # None for non-existent file
        assert fh.get_file_info("/nonexistent") is None


def test_cleanup_old_files():
    """Test cleanup of old files."""
    import time
    with tempfile.TemporaryDirectory() as tmpdir:
        fh = FileHandler(tmpdir)

        # Create an "old" file with a past modification time
        old_path = Path(fh.save_downloaded_file("old.txt", b"old"))
        old_mtime = time.time() - 7200  # 2 hours ago
        os.utime(str(old_path), (old_mtime, old_mtime))

        fh.save_downloaded_file("new.txt", b"new")

        # Cleanup files older than 1 hour — should only remove old.txt
        fh.cleanup_old_files(max_age_hours=1)
        remaining = fh.list_downloaded_files()
        assert len(remaining) == 1
        assert "new.txt" in remaining[0]["name"] or "new" in remaining[0]["name"]
