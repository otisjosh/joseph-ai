from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    values = {
        "_env_file": None,
        "joseph_database_path": tmp_path / "phase5.db",
        "joseph_workspace_dir": tmp_path / "workspace",
        "joseph_integrations_file": "",
        "joseph_sandbox_backend": "none",
        "joseph_rate_limit_per_minute": 0,
    }
    values.update(overrides)
    return Settings(**values)


def test_memory_settings_round_trip(tmp_path: Path) -> None:
    with TestClient(create_app(make_settings(tmp_path))) as client:
        initial = client.get("/api/memory")
        assert initial.status_code == 200
        assert initial.json()["settings"] == {
            "history_limit": 20,
            "retention_days": 30,
        }

        updated = client.patch(
            "/api/memory",
            json={"history_limit": 12, "retention_days": 7},
        )
        assert updated.status_code == 200
        assert updated.json()["settings"] == {
            "history_limit": 12,
            "retention_days": 7,
        }
        assert updated.json()["limits"]["history_limit"] == {"min": 1, "max": 100}

        meta = client.get("/api/meta").json()
        assert meta["history_limit"] == 12
        assert meta["retention_days"] == 7
        assert client.get("/api/conversations").json()["retention_days"] == 7


def test_memory_clear_only_clears_current_session(tmp_path: Path) -> None:
    with TestClient(create_app(make_settings(tmp_path))) as client:
        created = client.post("/api/conversations", json={})
        assert created.status_code == 201
        assert client.get("/api/conversations").json()["conversations"]

        cleared = client.delete("/api/memory")
        assert cleared.status_code == 200
        assert cleared.json()["deleted"] == 1
        assert client.get("/api/conversations").json()["conversations"] == []


def test_conversations_are_scoped_to_browser_session(tmp_path: Path) -> None:
    with TestClient(create_app(make_settings(tmp_path))) as client:
        created = client.post("/api/conversations", json={})
        assert created.status_code == 201
        conversation_id = created.json()["id"]
        assert client.get("/api/conversations").json()["conversations"]

        client.cookies.clear()
        assert client.get("/api/conversations").json()["conversations"] == []
        assert client.get(f"/api/conversations/{conversation_id}").status_code == 404


def test_admin_overview_local_and_token_auth(tmp_path: Path) -> None:
    with TestClient(create_app(make_settings(tmp_path))) as local:
        overview = local.get("/api/admin/overview")
        assert overview.status_code == 200
        body = overview.json()
        assert body["storage"]["backend"] == "sqlite"
        assert "capabilities" in body
        assert "memory" in body

    with TestClient(
        create_app(make_settings(tmp_path / "token", joseph_admin_token="admin-secret"))
    ) as guarded:
        assert guarded.get("/api/admin/overview").status_code == 401
        allowed = guarded.get(
            "/api/admin/overview",
            headers={"X-Admin-Token": "admin-secret"},
        )
        assert allowed.status_code == 200
        assert allowed.json()["admin"]["configured"] is True


def test_access_gate_login_flow(tmp_path: Path) -> None:
    settings = make_settings(
        tmp_path,
        joseph_access_password="invite-code",
        joseph_admin_token="admin-secret",
    )
    with TestClient(create_app(settings)) as client:
        root = client.get("/", follow_redirects=False)
        assert root.status_code == 303
        assert root.headers["location"].startswith("/login")

        assert client.get("/login").status_code == 200
        assert client.get("/download").status_code == 200
        assert client.get("/api/meta").status_code == 401
        assert client.post("/api/login", json={"password": "wrong"}).status_code == 401

        login = client.post("/api/login", json={"password": "invite-code"})
        assert login.status_code == 200
        assert client.get("/api/meta").status_code == 200
        assert client.post("/api/logout").status_code == 200
        assert client.get("/api/meta").status_code == 401


def test_pwa_and_login_assets(tmp_path: Path) -> None:
    with TestClient(create_app(make_settings(tmp_path))) as client:
        manifest = client.get("/manifest.webmanifest")
        assert manifest.status_code == 200
        assert manifest.headers["content-type"].startswith("application/manifest+json")
        assert client.get("/sw.js").status_code == 200
        assert client.get("/login").status_code == 200
        assert client.get("/download").status_code == 200
        assert client.get("/static/download.js").status_code == 200
        assert client.get("/static/icons/icon-192.png").status_code == 200
        assert client.get("/static/icons/icon-512.png").status_code == 200
