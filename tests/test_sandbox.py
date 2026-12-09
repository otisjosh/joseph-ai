from __future__ import annotations

from pathlib import Path

import pytest

from app.config import Settings
from app.sandbox import Sandbox, SandboxError
from app.workspace import Workspace


@pytest.fixture
def sandbox_settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        joseph_database_path=tmp_path / "sandbox-test.db",
        joseph_workspace_dir=tmp_path / "workspace",
        joseph_integrations_file="",
        joseph_sandbox_backend="auto",
        joseph_sandbox_timeout_seconds=10,
        joseph_sandbox_max_output_bytes=20_000,
    )


@pytest.fixture
def sandbox(sandbox_settings: Settings) -> Sandbox:
    instance = Sandbox(sandbox_settings)
    if instance.backend() is None:
        pytest.skip("No Python sandbox backend is available.")
    return instance


@pytest.fixture
def workspace(sandbox_settings: Settings) -> Workspace:
    return Workspace(
        sandbox_settings.joseph_workspace_dir,
        sandbox_settings.joseph_workspace_max_bytes,
        sandbox_settings.joseph_workspace_max_read_bytes,
        sandbox_settings.joseph_workspace_max_write_bytes,
    )


def test_runs_python_and_returns_output(sandbox: Sandbox, workspace: Workspace) -> None:
    output = sandbox.run("print('hello from the sandbox')\nprint(6 * 7)", workspace)
    assert "exit_code: 0" in output
    assert "hello from the sandbox" in output
    assert "42" in output


def test_network_is_blocked(sandbox: Sandbox, workspace: Workspace) -> None:
    code = """
import socket
try:
    socket.create_connection(("1.1.1.1", 80), timeout=2)
    print("network-open")
except OSError:
    print("network-blocked")
"""
    output = sandbox.run(code, workspace)
    assert "network-blocked" in output
    assert "network-open" not in output


def test_host_files_are_not_visible(
    sandbox: Sandbox, workspace: Workspace, tmp_path: Path
) -> None:
    secret = tmp_path / "outside-secret.txt"
    secret.write_text("host secret")
    code = f"""
try:
    print(open({str(secret)!r}).read())
except OSError:
    print("host-file-blocked")
"""
    output = sandbox.run(code, workspace)
    assert "host-file-blocked" in output
    assert "host secret" not in output


def test_workspace_is_writable(sandbox: Sandbox, workspace: Workspace) -> None:
    output = sandbox.run(
        "open('/workspace/out.txt', 'w').write('written in the sandbox')", workspace
    )
    assert "exit_code: 0" in output
    assert workspace.read("out.txt").endswith("written in the sandbox")


def test_timeout_is_enforced(
    sandbox: Sandbox, workspace: Workspace, sandbox_settings: Settings
) -> None:
    sandbox_settings.joseph_sandbox_timeout_seconds = 1
    output = sandbox.run("import time\ntime.sleep(10)", workspace)
    assert "timed out after 1 seconds" in output
    assert any(
        code in output for code in ("exit_code: 124", "exit_code: 137", "exit_code: -9")
    )


def test_output_is_truncated(
    sandbox: Sandbox, workspace: Workspace, sandbox_settings: Settings
) -> None:
    sandbox_settings.joseph_sandbox_max_output_bytes = 1_000
    output = sandbox.run("print('x' * 5000)", workspace)
    assert "[output truncated]" in output
    assert len(output) < 2_000


def test_new_files_are_removed_when_quota_is_exceeded(
    sandbox: Sandbox, workspace: Workspace
) -> None:
    small = Workspace(
        workspace.root,
        max_bytes=200,
        max_read_bytes=100_000,
        max_write_bytes=200_000,
    )
    output = sandbox.run("open('/workspace/large.txt', 'w').write('x' * 300)", small)
    assert "quota:" in output
    assert not (small.root / "large.txt").exists()


def test_code_size_limit(sandbox: Sandbox, workspace: Workspace) -> None:
    with pytest.raises(SandboxError):
        sandbox.run("print(1)" * 10_000, workspace)


def test_empty_code_is_rejected(sandbox: Sandbox, workspace: Workspace) -> None:
    with pytest.raises(SandboxError):
        sandbox.run("   ", workspace)


def test_disabled_backend(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        joseph_database_path=tmp_path / "disabled.db",
        joseph_workspace_dir=tmp_path / "workspace",
        joseph_integrations_file="",
        joseph_sandbox_backend="none",
    )
    workspace = Workspace(
        settings.joseph_workspace_dir,
        settings.joseph_workspace_max_bytes,
        settings.joseph_workspace_max_read_bytes,
        settings.joseph_workspace_max_write_bytes,
    )
    with pytest.raises(SandboxError):
        Sandbox(settings).run("print(1)", workspace)
