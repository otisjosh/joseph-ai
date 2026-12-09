from __future__ import annotations

import os
import tempfile
from pathlib import Path


class WorkspaceError(ValueError):
    """Raised when a workspace operation is outside the allowed area."""


class Workspace:
    """A dedicated directory the agent may read and write.

    Every path is relative to the root, must stay below it, and may not pass
    through a symlink. The workspace is intentionally separate from the app
    source, database, and environment files.
    """

    def __init__(
        self,
        root: Path | str,
        max_bytes: int,
        max_read_bytes: int,
        max_write_bytes: int,
        allow_delete: bool = False,
    ) -> None:
        self.root = Path(root).expanduser().resolve()
        self.max_bytes = max_bytes
        self.max_read_bytes = max_read_bytes
        self.max_write_bytes = max_write_bytes
        self.allow_delete = allow_delete

    def ensure(self) -> None:
        try:
            self.root.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise WorkspaceError(f"Could not create the workspace: {exc}") from exc
        if not self.root.is_dir():
            raise WorkspaceError("The workspace path is not a directory.")

    def size(self) -> int:
        if not self.root.exists():
            return 0
        total = 0
        for dirpath, dirnames, filenames in os.walk(self.root, followlinks=False):
            dirnames[:] = [
                name for name in dirnames if not (Path(dirpath) / name).is_symlink()
            ]
            for name in filenames:
                path = Path(dirpath) / name
                if path.is_symlink():
                    continue
                total += path.stat().st_size
                if total > self.max_bytes:
                    return total
        return total

    def snapshot(self) -> dict[str, int]:
        """Return a map of relative file paths to sizes."""
        result: dict[str, int] = {}
        if not self.root.exists():
            return result
        for dirpath, dirnames, filenames in os.walk(self.root, followlinks=False):
            dirnames[:] = [
                name for name in dirnames if not (Path(dirpath) / name).is_symlink()
            ]
            for name in filenames:
                path = Path(dirpath) / name
                if path.is_symlink():
                    continue
                result[self._label(path)] = path.stat().st_size
        return result

    def enforce_quota(self, before: dict[str, int]) -> str | None:
        """Remove new files until the workspace is back under its limit."""
        if self.size() <= self.max_bytes:
            return None
        new_files: list[tuple[Path, int]] = []
        for dirpath, dirnames, filenames in os.walk(self.root, followlinks=False):
            dirnames[:] = [
                name for name in dirnames if not (Path(dirpath) / name).is_symlink()
            ]
            for name in filenames:
                path = Path(dirpath) / name
                if path.is_symlink():
                    continue
                if self._label(path) not in before:
                    new_files.append((path, path.stat().st_size))
        new_files.sort(key=lambda item: item[1], reverse=True)
        removed = 0
        for path, _ in new_files:
            if self.size() <= self.max_bytes:
                break
            path.unlink(missing_ok=True)
            removed += 1
        if self.size() > self.max_bytes:
            return "The workspace is over its size limit; existing files were kept."
        return f"Removed {removed} new files to keep the workspace within its limit."

    def list(self, path: str = ".") -> str:
        self.ensure()
        target = self._resolve(path)
        if not target.exists():
            return f"Path {self._label(target)!r} does not exist."
        if target.is_file():
            return (
                f"Path {self._label(target)!r} is a file "
                f"({target.stat().st_size} bytes)."
            )
        if not target.is_dir():
            raise WorkspaceError(f"{self._label(target)!r} is not a directory.")
        entries = sorted(
            target.iterdir(), key=lambda item: (not item.is_dir(), item.name.lower())
        )
        dirs: list[str] = []
        files: list[str] = []
        for entry in entries[:200]:
            label = self._label(entry)
            if entry.is_symlink():
                files.append(f"{label} [symlink, ignored]")
            elif entry.is_dir():
                dirs.append(f"{label}/")
            elif entry.is_file():
                files.append(f"{label} ({entry.stat().st_size} bytes)")
        lines = [f"Workspace: {self._label(target)}"]
        if dirs:
            lines.append("Directories:")
            lines.extend(f"  {item}" for item in dirs)
        if files:
            lines.append("Files:")
            lines.extend(f"  {item}" for item in files)
        if not dirs and not files:
            lines.append("The directory is empty.")
        if len(entries) > 200:
            lines.append("... listing truncated at 200 entries.")
        return "\n".join(lines)

    def read(self, path: str) -> str:
        self.ensure()
        target = self._resolve(path)
        if not target.exists():
            raise WorkspaceError(f"File {self._label(target)!r} does not exist.")
        if not target.is_file():
            raise WorkspaceError(f"{self._label(target)!r} is not a file.")
        size = target.stat().st_size
        if size > self.max_read_bytes:
            raise WorkspaceError(
                f"The file is {size} bytes; the read limit is"
                f" {self.max_read_bytes} bytes."
            )
        data = target.read_bytes()
        if b"\x00" in data:
            raise WorkspaceError("The file is binary, not UTF-8 text.")
        try:
            content = data.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise WorkspaceError("The file is not valid UTF-8 text.") from exc
        return (
            f"path: {self._label(target)}\n"
            f"bytes: {size}\n"
            "---\n"
            f"{content if content else '(empty file)'}"
        )

    def write(self, path: str, content: str) -> str:
        self.ensure()
        target = self._resolve(path)
        if target.exists() and target.is_dir():
            raise WorkspaceError(f"{self._label(target)!r} is a directory.")
        data = content.encode("utf-8")
        if len(data) > self.max_write_bytes:
            raise WorkspaceError(
                f"The content is {len(data)} bytes; the write limit is"
                f" {self.max_write_bytes} bytes."
            )
        if self.size() + len(data) > self.max_bytes:
            raise WorkspaceError(
                "The workspace size limit would be exceeded. Remove or shorten"
                " files first."
            )
        target.parent.mkdir(parents=True, exist_ok=True)
        temp_name = ""
        try:
            with tempfile.NamedTemporaryFile(
                "wb", dir=target.parent, prefix=".joseph-", delete=False
            ) as handle:
                temp_name = handle.name
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temp_name, 0o644)
            os.replace(temp_name, target)
        except OSError as exc:
            if temp_name:
                Path(temp_name).unlink(missing_ok=True)
            raise WorkspaceError(f"Could not write the file: {exc}") from exc
        if self.size() > self.max_bytes:
            target.unlink(missing_ok=True)
            raise WorkspaceError(
                "The workspace size limit was exceeded; the new file was removed."
            )
        return f"Wrote {len(data)} bytes to {self._label(target)}."

    def delete(self, path: str) -> str:
        if not self.allow_delete:
            raise WorkspaceError("File deletion is not enabled.")
        self.ensure()
        target = self._resolve(path)
        if not target.exists():
            raise WorkspaceError(f"File {self._label(target)!r} does not exist.")
        if not target.is_file():
            raise WorkspaceError("Only regular files can be deleted.")
        target.unlink()
        return f"Deleted {self._label(target)}."

    def _resolve(self, path: str) -> Path:
        raw = (path or ".").strip()
        if "\x00" in raw:
            raise WorkspaceError("The path contains an invalid character.")
        relative = Path(raw)
        if relative.is_absolute():
            raise WorkspaceError("Use a path relative to the workspace.")
        if ".." in relative.parts:
            raise WorkspaceError("Parent-directory paths are not allowed.")
        current = self.root
        for part in relative.parts:
            current = current / part
            if current.is_symlink():
                raise WorkspaceError("Symlinks are not allowed in the workspace.")
        resolved = current.resolve()
        if not resolved.is_relative_to(self.root):
            raise WorkspaceError("The path leaves the workspace.")
        return current

    def _label(self, target: Path) -> str:
        try:
            return target.relative_to(self.root).as_posix() or "."
        except ValueError:
            return str(target)
