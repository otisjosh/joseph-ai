from __future__ import annotations

from pathlib import Path

import pytest

from app.workspace import Workspace, WorkspaceError


def _workspace(root: Path, **overrides: object) -> Workspace:
    values = {
        "max_bytes": 1_000_000,
        "max_read_bytes": 100_000,
        "max_write_bytes": 200_000,
        "allow_delete": False,
    }
    values.update(overrides)
    return Workspace(root, **values)


def test_write_read_list_and_delete(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path / "workspace", allow_delete=True)
    assert "Wrote 5 bytes" in workspace.write("notes/hello.txt", "hello")

    assert workspace.read("notes/hello.txt").endswith("hello")
    listing = workspace.list("notes")
    assert "hello.txt (5 bytes)" in listing

    assert "Deleted" in workspace.delete("notes/hello.txt")
    assert not (tmp_path / "workspace/notes/hello.txt").exists()


@pytest.mark.parametrize("path", ["../secret.txt", "/etc/passwd", "a/../../secret.txt"])
def test_parent_and_absolute_paths_are_rejected(tmp_path: Path, path: str) -> None:
    workspace = _workspace(tmp_path / "workspace")
    with pytest.raises(WorkspaceError):
        workspace.read(path)


def test_symlinks_are_rejected(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    root.mkdir()
    outside = tmp_path / "secret.txt"
    outside.write_text("do not read")
    (root / "link.txt").symlink_to(outside)

    workspace = _workspace(root)
    with pytest.raises(WorkspaceError):
        workspace.read("link.txt")


def test_write_and_read_limits(tmp_path: Path) -> None:
    workspace = _workspace(
        tmp_path / "workspace", max_write_bytes=10, max_bytes=15, max_read_bytes=9
    )
    with pytest.raises(WorkspaceError):
        workspace.write("large.txt", "x" * 11)
    workspace.write("a.txt", "1234567890")
    with pytest.raises(WorkspaceError):
        workspace.write("b.txt", "1234567890")
    with pytest.raises(WorkspaceError):
        workspace.read("a.txt")


def test_binary_files_are_rejected(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "binary.bin").write_bytes(b"hello\x00world")
    workspace = _workspace(root)
    with pytest.raises(WorkspaceError):
        workspace.read("binary.bin")


def test_delete_is_disabled_by_default(tmp_path: Path) -> None:
    workspace = _workspace(tmp_path / "workspace")
    workspace.write("notes.txt", "hello")
    with pytest.raises(WorkspaceError):
        workspace.delete("notes.txt")


def test_quota_cleanup_removes_only_new_files(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    workspace = _workspace(root, max_bytes=50)
    workspace.write("existing.txt", "x" * 40)
    before = workspace.snapshot()

    (root / "new.txt").write_text("y" * 40)
    assert workspace.size() > 50

    note = workspace.enforce_quota(before)
    assert note is not None
    assert (root / "existing.txt").exists()
    assert not (root / "new.txt").exists()
    assert workspace.size() <= 50


def test_listing_does_not_follow_symlinked_directories(tmp_path: Path) -> None:
    root = tmp_path / "workspace"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("secret")
    (root / "link").symlink_to(outside, target_is_directory=True)

    workspace = _workspace(root)
    listing = workspace.list(".")
    assert "secret.txt" not in listing
    assert "link [symlink, ignored]" in listing
