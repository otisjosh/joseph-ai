from __future__ import annotations

import logging
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import uuid
from functools import lru_cache
from pathlib import Path

from app.config import Settings
from app.workspace import Workspace, WorkspaceError

logger = logging.getLogger(__name__)


class SandboxError(RuntimeError):
    """Raised when Python cannot run in an isolated environment."""


@lru_cache(maxsize=1)
def _bwrap_available() -> bool:
    if not shutil.which("bwrap"):
        return False
    command = ["bwrap", "--unshare-all", "--ro-bind", "/usr", "/usr"]
    for path in ("/usr/local", "/bin", "/lib", "/lib64", "/sbin"):
        if Path(path).exists():
            command += ["--ro-bind-try", path, path]
    command += ["--size", str(1024 * 1024), "--tmpfs", "/tmp", "--", "/bin/true"]
    try:
        result = subprocess.run(
            command,
            capture_output=True,
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0


@lru_cache(maxsize=8)
def _docker_available(image: str) -> bool:
    if not shutil.which("docker"):
        return False
    try:
        info = subprocess.run(
            ["docker", "info", "--format", "{{.ServerVersion}}"],
            capture_output=True,
            timeout=3,
            check=False,
        )
        if info.returncode != 0:
            return False
        present = subprocess.run(
            ["docker", "image", "inspect", image],
            capture_output=True,
            timeout=3,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return present.returncode == 0


class Sandbox:
    """Run Python in a read-only host, no-network sandbox."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def backend(self) -> str | None:
        choice = self.settings.joseph_sandbox_backend
        if choice == "none":
            return None
        if choice in {"auto", "bwrap"} and _bwrap_available():
            return "bwrap"
        if choice in {"auto", "docker"} and _docker_available(
            self.settings.joseph_sandbox_image
        ):
            return "docker"
        return None

    def run(self, code: str, workspace: Workspace) -> str:
        backend = self.backend()
        if backend is None:
            raise SandboxError(
                "Python execution is unavailable. Install bubblewrap or start"
                " Docker with the configured sandbox image."
            )
        if not code.strip():
            raise SandboxError("Provide Python code to run.")
        if len(code.encode("utf-8")) > self.settings.joseph_sandbox_max_code_bytes:
            raise SandboxError("The Python code is too large.")
        try:
            workspace.ensure()
        except WorkspaceError as exc:
            raise SandboxError(str(exc)) from exc
        if workspace.size() > workspace.max_bytes:
            raise SandboxError(
                "The workspace is full; remove files before running code."
            )
        before = workspace.snapshot()

        with tempfile.TemporaryDirectory(prefix="joseph-sandbox-") as temp:
            code_dir = Path(temp)
            (code_dir / "runner.py").write_text(self._runner_script(workspace))
            (code_dir / "user.py").write_text(code)
            if backend == "bwrap":
                command = self._bwrap_command(workspace, code_dir)
                container = ""
            else:
                container = f"joseph-sandbox-{uuid.uuid4().hex[:12]}"
                command = self._docker_command(workspace, code_dir, container)

            env = {
                key: os.environ[key]
                for key in ("PATH", "HOME", "DOCKER_HOST", "DOCKER_CONFIG")
                if key in os.environ
            }
            try:
                process = subprocess.Popen(
                    command,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    env=env,
                    start_new_session=True,
                )
            except OSError as exc:
                raise SandboxError(f"The sandbox could not start: {exc}") from exc

            stop_monitor = threading.Event()
            quota_exceeded = False
            output_exceeded = threading.Event()
            max_output = self.settings.joseph_sandbox_max_output_bytes
            stdout_chunks: list[bytes] = []
            stderr_chunks: list[bytes] = []

            def read_stream(stream, chunks: list[bytes]) -> None:
                if stream is None:
                    return
                total = 0
                while True:
                    chunk = stream.read(4096)
                    if not chunk:
                        return
                    if total + len(chunk) > max_output:
                        take = max_output - total
                        if take > 0:
                            chunks.append(chunk[:take])
                        output_exceeded.set()
                        self._stop(process, backend, container)
                        return
                    chunks.append(chunk)
                    total += len(chunk)

            def monitor() -> None:
                nonlocal quota_exceeded
                while not stop_monitor.wait(0.25):
                    try:
                        over = workspace.size() > workspace.max_bytes
                    except OSError:
                        return
                    if over:
                        quota_exceeded = True
                        self._stop(process, backend, container)
                        return

            watcher = threading.Thread(target=monitor, daemon=True)
            out_reader = threading.Thread(
                target=read_stream, args=(process.stdout, stdout_chunks), daemon=True
            )
            err_reader = threading.Thread(
                target=read_stream, args=(process.stderr, stderr_chunks), daemon=True
            )
            watcher.start()
            out_reader.start()
            err_reader.start()
            timed_out = False
            try:
                process.wait(timeout=self.settings.joseph_sandbox_timeout_seconds)
            except subprocess.TimeoutExpired:
                timed_out = True
                self._stop(process, backend, container)
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            finally:
                stop_monitor.set()
                watcher.join(timeout=1)
                out_reader.join(timeout=1)
                err_reader.join(timeout=1)
            stdout = b"".join(stdout_chunks)
            stderr = b"".join(stderr_chunks)

        logger.info(
            "sandbox backend=%s exit=%s timed_out=%s quota_exceeded=%s"
            " output_exceeded=%s",
            backend,
            process.returncode,
            timed_out,
            quota_exceeded,
            output_exceeded.is_set(),
        )
        output = self._format(
            process.returncode if process.returncode is not None else 1,
            self._decode(stdout),
            self._decode(stderr),
        )
        if timed_out:
            output = (
                f"Python execution timed out after"
                f" {self.settings.joseph_sandbox_timeout_seconds} seconds.\n"
                f"{output}"
            )
        elif output_exceeded.is_set():
            output = (
                f"{output}\nquota: stopped the sandbox because output exceeded"
                " its limit."
            )
        elif quota_exceeded:
            output = (
                f"{output}\nquota: stopped the sandbox because the workspace"
                " exceeded its size limit."
            )
        quota_note = workspace.enforce_quota(before)
        if quota_note:
            output = f"{output}\nquota: {quota_note}"
        return output

    def _format(self, exit_code: int, stdout: str, stderr: str) -> str:
        limit = self.settings.joseph_sandbox_max_output_bytes
        text = (
            f"exit_code: {exit_code}\n"
            f"stdout:\n{stdout or '(empty)'}\n"
            f"stderr:\n{stderr or '(empty)'}"
        )
        if len(text) > limit:
            return text[:limit] + "\n[output truncated]"
        return text

    @staticmethod
    def _decode(value: bytes | str | None) -> str:
        if value is None:
            return ""
        if isinstance(value, str):
            return value
        return value.decode("utf-8", "replace")

    def _runner_script(self, workspace: Workspace) -> str:
        settings = self.settings
        limits = {
            "RLIMIT_AS": settings.joseph_sandbox_memory_mb * 1024 * 1024,
            "RLIMIT_CPU": settings.joseph_sandbox_timeout_seconds,
            "RLIMIT_FSIZE": workspace.max_write_bytes,
            "RLIMIT_NPROC": 64,
            "RLIMIT_NOFILE": 64,
            "RLIMIT_CORE": 0,
        }
        lines = [
            "import resource",
            "import runpy",
            f"limits = {limits!r}",
            "for name, value in limits.items():",
            "    try:",
            "        resource.setrlimit(getattr(resource, name), (value, value))",
            "    except (ValueError, OSError):",
            "        pass",
            'runpy.run_path("/run/joseph/user.py", run_name="__main__")',
        ]
        return "\n".join(lines) + "\n"

    def _bwrap_command(self, workspace: Workspace, code_dir: Path) -> list[str]:
        command = [
            "bwrap",
            "--unshare-all",
            "--die-with-parent",
            "--new-session",
            "--cap-drop",
            "ALL",
            "--ro-bind",
            "/usr",
            "/usr",
        ]
        for path in ("/usr/local", "/lib", "/lib64", "/bin", "/sbin"):
            if Path(path).exists():
                command += ["--ro-bind-try", path, path]
        for path in ("/etc/ld.so.cache", "/etc/ld.so.conf", "/etc/localtime"):
            if Path(path).exists():
                command += ["--ro-bind-try", path, path]

        prefix = Path(sys.prefix).resolve()
        if prefix not in {Path("/usr"), Path("/usr/local")} and prefix.exists():
            command += ["--ro-bind", str(prefix), str(prefix)]

        command += [
            "--ro-bind",
            str(code_dir),
            "/run/joseph",
            "--bind",
            str(workspace.root),
            "/workspace",
            "--size",
            str(64 * 1024 * 1024),
            "--tmpfs",
            "/tmp",
            "--proc",
            "/proc",
            "--dev",
            "/dev",
            "--chdir",
            "/workspace",
            "--clearenv",
            "--setenv",
            "PATH",
            "/usr/local/bin:/usr/bin:/bin",
            "--setenv",
            "HOME",
            "/tmp",
            "--setenv",
            "TMPDIR",
            "/tmp",
            "--setenv",
            "PYTHONNOUSERSITE",
            "1",
            "--setenv",
            "PYTHONDONTWRITEBYTECODE",
            "1",
            "--setenv",
            "PYTHONPATH",
            "/workspace",
            "--setenv",
            "LANG",
            "C.UTF-8",
            "--setenv",
            "LC_ALL",
            "C.UTF-8",
            "--",
            str(Path(sys.executable)),
            "/run/joseph/runner.py",
        ]
        return command

    def _docker_command(
        self, workspace: Workspace, code_dir: Path, container: str
    ) -> list[str]:
        settings = self.settings
        uid = os.getuid() if hasattr(os, "getuid") else 1000
        gid = os.getgid() if hasattr(os, "getgid") else 1000
        return [
            "docker",
            "run",
            "--rm",
            "--init",
            "--name",
            container,
            "--network",
            "none",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--pids-limit",
            "128",
            "--memory",
            f"{settings.joseph_sandbox_memory_mb}m",
            "--cpus",
            str(settings.joseph_sandbox_cpus),
            "--user",
            f"{uid}:{gid}",
            "--ulimit",
            "nofile=64:64",
            "--ulimit",
            "core=0",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=64m",
            "-v",
            f"{workspace.root}:/workspace:rw",
            "-v",
            f"{code_dir}:/run/joseph:ro",
            "-w",
            "/workspace",
            "-e",
            "HOME=/tmp",
            "-e",
            "TMPDIR=/tmp",
            "-e",
            "PYTHONNOUSERSITE=1",
            "-e",
            "PYTHONDONTWRITEBYTECODE=1",
            "-e",
            "PYTHONPATH=/workspace",
            "-e",
            "LANG=C.UTF-8",
            "-e",
            "LC_ALL=C.UTF-8",
            settings.joseph_sandbox_image,
            "python",
            "-s",
            "/run/joseph/runner.py",
        ]

    def _stop(
        self, process: subprocess.Popen[bytes], backend: str, container: str
    ) -> None:
        if backend == "docker" and container:
            self._remove_container(container)
        if hasattr(os, "killpg"):
            try:
                os.killpg(os.getpgid(process.pid), signal.SIGKILL)
                return
            except (ProcessLookupError, PermissionError, OSError):
                pass
        try:
            process.kill()
        except OSError:
            pass

    @staticmethod
    def _remove_container(container: str) -> None:
        for command in (
            ["docker", "kill", container],
            ["docker", "rm", "-f", container],
        ):
            try:
                subprocess.run(command, capture_output=True, timeout=5, check=False)
            except (OSError, subprocess.TimeoutExpired):
                pass
