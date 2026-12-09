from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from tests.stub_provider import StubProvider


@pytest.fixture
def stub() -> Iterator[StubProvider]:
    provider = StubProvider()
    try:
        yield provider
    finally:
        provider.stop()


@pytest.fixture
def settings(tmp_path: Path, stub: StubProvider) -> Settings:
    return Settings(
        _env_file=None,
        joseph_database_path=tmp_path / "joseph-test.db",
        joseph_workspace_dir=tmp_path / "workspace",
        joseph_integrations_file="",
        joseph_sandbox_backend="none",
        ollama_base_url=stub.base_url,
        joseph_rate_limit_per_minute=0,
        joseph_retention_days=30,
    )


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    with TestClient(create_app(settings)) as test_client:
        yield test_client
