"""鉴权：bootstrap、邀请注册、任务隔离、priority、admin 删任务。"""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from wind_modeling.api_app.app import create_app
from wind_modeling.api_app.context import build_context
from wind_modeling.db import create_database
from wind_modeling.db.repositories import WorkerRepository
from wind_modeling.settings import Settings

JAVA = """package ext.app.model;

public class Foo {
}
"""


@pytest.fixture()
def env(tmp_path: Path):
    settings = Settings(
        security={"remote_access": "public", "guest": {"queued": 2}},  # 模拟公开 SSH 测试节点
        data_dir=tmp_path,
        database_url=f"sqlite+pysqlite:///{(tmp_path / 'wm.db').as_posix()}",
        servers_file=str(tmp_path / "missing.yaml"),
        scheduler_tick_seconds=3600,
        bootstrap_admin="admin:secret",
    )
    db = create_database(settings.resolved_database_url)
    ctx = build_context(settings, db=db)
    ctx.auth.bootstrap_admins()
    with db.write_session() as session:
        WorkerRepository().sync_managed(
            session,
            servers=[_Srv("wc11")],
        )
    return ctx


class _Srv:
    def __init__(self, sid: str) -> None:
        self.id = sid
        self.label = "WC11"
        self.wt_home = "/ptc/Windchill_11.0/Windchill"
        self.wc_versions = ("11.0",)
        self.os = "linux"
        self.concurrency = 1
        self.enabled = True

    def display_label(self) -> str:
        return self.label


@pytest.fixture()
def client(env) -> TestClient:
    with TestClient(create_app(env.settings, ctx=env)) as c:
        yield c


def _worker_id(client: TestClient) -> str:
    return client.get("/api/v1/workers").json()[0]["id"]


def _upload(client: TestClient, **extra):
    data = {"requested_version": "11.0", "preferred_worker_id": _worker_id(client), **extra}
    return client.post(
        "/api/v1/jobs",
        data=data,
        files=[("files", ("Foo.java", io.BytesIO(JAVA.encode()), "text/plain"))],
    )


def _login(client: TestClient, username: str, password: str):
    return client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
    )


def test_me_is_guest_by_default(client: TestClient) -> None:
    body = client.get("/api/v1/auth/me").json()
    assert body["role"] == "guest"
    assert body["authenticated"] is False


def test_bootstrap_admin_login(client: TestClient) -> None:
    assert _login(client, "admin", "secret").status_code == 200
    me = client.get("/api/v1/auth/me").json()
    assert me["role"] == "admin"
    assert me["username"] == "admin"


def test_invite_register_and_isolation(client: TestClient) -> None:
    _login(client, "admin", "secret")
    invite = client.post("/api/v1/auth/invite-codes", json={"max_uses": 1}).json()
    code = invite["code"]
    client.post("/api/v1/auth/logout")

    # 无码注册失败
    assert (
        client.post(
            "/api/v1/auth/register",
            json={"code": "NOPE", "username": "u1", "password": "password123"},
        ).status_code
        == 400
    )

    # 注册用户 A
    assert (
        client.post(
            "/api/v1/auth/register",
            json={"code": code, "username": "alice", "password": "password123"},
        ).status_code
        == 200
    )
    job_a = _upload(client).json()
    assert job_a["priority"] == 10
    assert job_a["owner_user_id"]
    client.post("/api/v1/auth/logout")

    # 游客提交
    job_g = _upload(client).json()
    assert job_g["priority"] == 0
    assert job_g["owner_user_id"] is None

    # 游客看不到 alice 的任务
    listed = client.get("/api/v1/jobs").json()["items"]
    ids = {item["id"] for item in listed}
    assert job_g["id"] in ids
    assert job_a["id"] not in ids
    assert client.get(f"/api/v1/jobs/{job_a['id']}").status_code == 403

    # alice 看不到游客任务
    _login(client, "alice", "password123")
    listed = client.get("/api/v1/jobs").json()["items"]
    ids = {item["id"] for item in listed}
    assert job_a["id"] in ids
    assert job_g["id"] not in ids
    assert client.get(f"/api/v1/jobs/{job_g['id']}").status_code == 403

    # admin 全看
    client.post("/api/v1/auth/logout")
    _login(client, "admin", "secret")
    listed = client.get("/api/v1/jobs").json()["items"]
    ids = {item["id"] for item in listed}
    assert job_a["id"] in ids and job_g["id"] in ids


def test_user_can_invite_pairing_admin_only(client: TestClient) -> None:
    _login(client, "admin", "secret")
    code = client.post("/api/v1/auth/invite-codes", json={}).json()["code"]
    client.post("/api/v1/auth/logout")
    client.post(
        "/api/v1/auth/register",
        json={"code": code, "username": "bob", "password": "password123"},
    )
    # bob 可发邀请
    assert client.post("/api/v1/auth/invite-codes", json={}).status_code == 201
    # bob 不可建 Agent 配对码
    assert client.post("/api/v1/workers/pairing-codes", json={}).status_code == 403
    # bob 不可删建模机
    workers = client.get("/api/v1/workers").json()
    assert client.delete(f"/api/v1/workers/{workers[0]['id']}").status_code == 403


def test_admin_delete_terminal_job(client: TestClient) -> None:
    job = _upload(client).json()
    _login(client, "admin", "secret")
    assert client.delete(f"/api/v1/jobs/{job['id']}").status_code == 409
    assert client.post(f"/api/v1/jobs/{job['id']}/cancel").status_code == 200
    assert client.delete(f"/api/v1/jobs/{job['id']}").status_code == 200
    assert client.get(f"/api/v1/jobs/{job['id']}").status_code == 404


def test_client_priority_ignored(client: TestClient) -> None:
    _login(client, "admin", "secret")
    job = _upload(client, priority="99").json()
    assert job["priority"] == 10


def test_openapi_docs_admin_only(client: TestClient) -> None:
    """Swagger 在 /api/docs，仅管理员；已移除公开文档和静态资源。"""
    for path in ("/docs", "/docs/", "/static/guide.html", "/static/css/guide.css"):
        assert client.get(path).status_code == 404
    for path in ("/", "/app/"):
        assert 'href="/docs"' not in client.get(path).text
    assert client.get("/api/docs").status_code == 403
    assert client.get("/api/openapi.json").status_code == 403
    assert client.get("/api/redoc").status_code == 403

    _login(client, "admin", "secret")
    code = client.post("/api/v1/auth/invite-codes", json={"max_uses": 1}).json()["code"]
    client.post("/api/v1/auth/logout")
    client.post(
        "/api/v1/auth/register",
        json={"code": code, "username": "docs_user", "password": "password123"},
    )
    assert client.get("/api/docs").status_code == 403
    client.post("/api/v1/auth/logout")

    _login(client, "admin", "secret")
    assert client.get("/api/docs").status_code == 200
    body = client.get("/api/openapi.json").json()
    assert client.get("/api/openapi.json").status_code == 200
    assert "paths" in body


def test_guest_cookie_isolation(client):
    own = _upload(client).json()["id"]
    url = f"/api/v1/jobs/{own}"
    assert client.get(url).status_code == 200
    assert client.get("/api/v1/jobs?q=nonexistent-keyword").json()["total"] == 0
    client.cookies.clear()
    assert client.get(url).status_code == 403
    assert client.get(url + "/download").status_code == 403
    assert client.get(url + "/logs").status_code == 403
    assert client.post(url + "/cancel").status_code == 403
    assert not any(item["id"] == own for item in client.get("/api/v1/jobs").json()["items"])
