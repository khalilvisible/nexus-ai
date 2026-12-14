from __future__ import annotations

from pathlib import Path

import pytest

from app.services.path_guard import PathGuard, PathGuardError, safe_relative_path


def test_resolve_rejects_path_escape(tmp_path: Path):
    root = tmp_path / "project"
    root.mkdir()
    (tmp_path / "outside.txt").write_text("secret", encoding="utf-8")

    guard = PathGuard(root)

    with pytest.raises(PathGuardError):
        guard.validate("../outside.txt")


def test_write_rejects_protected_paths(tmp_path: Path):
    guard = PathGuard(tmp_path)

    with pytest.raises(PathGuardError):
        guard.validate(".env", write=True)

    with pytest.raises(PathGuardError):
        guard.validate(".git/config", write=True)


def test_write_rejects_project_root(tmp_path: Path):
    guard = PathGuard(tmp_path)

    with pytest.raises(PathGuardError):
        guard.validate(".", write=True)


def test_symlink_escape_is_rejected(tmp_path: Path):
    root = tmp_path / "project"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "target.txt").write_text("data", encoding="utf-8")
    try:
        (root / "link").symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"symlinks are not permitted on this platform: {exc}")

    guard = PathGuard(root)

    with pytest.raises(PathGuardError):
        guard.validate("link/target.txt", write=True)


def test_backup_copies_existing_file(tmp_path: Path):
    guard = PathGuard(tmp_path)
    target = tmp_path / "notes.txt"
    target.write_text("before", encoding="utf-8")

    backup = guard.backup(target)

    assert backup is not None
    assert backup.read_text(encoding="utf-8") == "before"
    assert backup.name == "notes.txt"


def test_safe_relative_path_is_posix_on_every_platform(tmp_path: Path):
    root = tmp_path / "project"
    nested = root / "src" / "deep"
    nested.mkdir(parents=True)
    target = nested / "main.txt"
    target.write_text("x", encoding="utf-8")

    # Regression (Windows): must be "src/deep/main.txt", never backslashes.
    assert safe_relative_path(root, target) == "src/deep/main.txt"


def test_secret_files_are_protected_from_reads(tmp_path: Path):
    guard = PathGuard(tmp_path)

    assert guard.is_protected_read(tmp_path / ".env")
    assert guard.is_protected_read(tmp_path / "credentials.json")
    assert not guard.is_protected_read(tmp_path / "README.md")
