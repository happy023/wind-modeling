"""站点联系信息：公开读、管理员写、与个人邮箱分离。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from wind_modeling.api_app.app import create_app
from wind_modeling.api_app.context import build_context
from wind_modeling.db import create_database
from wind_modeling.settings import Settings


@pytest.fixture()
def client(tmp_path: Path):
    settings = Settings(
        data_dir=tmp_path,
        database_url=f"sqlite+pysqlite:///{(tmp_path / 'wm.db').as_posix()}",
        servers_file=str(tmp_path / "missing.yaml"),
        scheduler_tick_seconds=3600,
        bootstrap_admin="admin:secret",
    )
    db = create_database(settings.resolved_database_url)
    ctx = build_context(settings, db=db)
    ctx.auth.bootstrap_admins()
    app = create_app(settings=settings, ctx=ctx)
    with TestClient(app) as c:
        yield c


def _login(client: TestClient, username: str, password: str) -> None:
    assert client.post("/api/v1/auth/login", json={"username": username, "password": password}).status_code == 200


def test_contact_public_defaults(client: TestClient) -> None:
    r = client.get("/api/v1/system/contact")
    assert r.status_code == 200
    body = r.json()
    assert body["contact_email"] == "pyk130380@126.com"
    assert "gitee.com" in body["gitee_url"]


def test_contact_put_admin_only(client: TestClient) -> None:
    assert client.put(
        "/api/v1/system/contact",
        json={"contact_email": "a@b.com", "gitee_url": "https://gitee.com/x/y"},
    ).status_code == 403

    _login(client, "admin", "secret")
    r = client.put(
        "/api/v1/system/contact",
        json={"contact_email": "ops@example.com", "gitee_url": "https://gitee.com/x/y"},
    )
    assert r.status_code == 200
    assert r.json()["contact_email"] == "ops@example.com"
    client.post("/api/v1/auth/logout")

    body = client.get("/api/v1/system/contact").json()
    assert body["contact_email"] == "ops@example.com"
    assert body["gitee_url"] == "https://gitee.com/x/y"


def test_contact_clear_hides_value(client: TestClient) -> None:
    _login(client, "admin", "secret")
    client.put(
        "/api/v1/system/contact",
        json={"contact_email": "", "gitee_url": "https://gitee.com/x/y"},
    )
    client.post("/api/v1/auth/logout")
    body = client.get("/api/v1/system/contact").json()
    assert body["contact_email"] == ""
    assert body["gitee_url"] == "https://gitee.com/x/y"
