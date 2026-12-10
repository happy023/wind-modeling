"""管理员包前缀清理配置 API。"""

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
    ctx.startup()
    app = create_app(settings=settings, ctx=ctx)
    with TestClient(app) as c:
        yield c


def _login(client: TestClient) -> None:
    assert client.post(
        "/api/v1/auth/login", json={"username": "admin", "password": "secret"}
    ).status_code == 200


def test_default_prefixes_and_update(client: TestClient) -> None:
    assert client.get("/api/v1/system/cleanup-prefixes").status_code == 403
    _login(client)
    got = client.get("/api/v1/system/cleanup-prefixes")
    assert got.status_code == 200
    assert got.json()["prefixes"] == ["ext", "com/example"]

    put = client.put(
        "/api/v1/system/cleanup-prefixes",
        json={"prefixes": ["ext", "com.example.workflow"]},
    )
    assert put.status_code == 200
    assert put.json()["prefixes"] == ["ext", "com/example/workflow"]

    bad = client.put(
        "/api/v1/system/cleanup-prefixes",
        json={"prefixes": ["../evil"]},
    )
    assert bad.status_code == 400


def test_cleanup_packages_endpoint_runs(client: TestClient) -> None:
    _login(client)
    resp = client.post("/api/v1/workers/cleanup-packages")
    assert resp.status_code == 200
    body = resp.json()
    assert "results" in body
    assert body["prefixes"] == ["ext", "com/example"]
