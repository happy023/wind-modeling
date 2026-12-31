"""用户中心与管理员用户管理。"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from wind_modeling.api_app.app import create_app
from wind_modeling.api_app.context import build_context
from wind_modeling.db import create_database
from wind_modeling.services.auth_service import SESSION_COOKIE
from wind_modeling.settings import Settings


@pytest.fixture()
def env(tmp_path: Path):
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
    return ctx


@pytest.fixture()
def client(env) -> TestClient:
    with TestClient(create_app(env.settings, ctx=env)) as c:
        yield c


def _login(client: TestClient, username: str, password: str):
    return client.post(
        "/api/v1/auth/login",
        json={"username": username, "password": password},
    )


def _register_user(client: TestClient, username: str, password: str = "password123") -> None:
    _login(client, "admin", "secret")
    invite = client.post("/api/v1/auth/invite-codes", json={"max_uses": 1}).json()
    client.post("/api/v1/auth/logout")
    assert (
        client.post(
            "/api/v1/auth/register",
            json={"code": invite["code"], "username": username, "password": password},
        ).status_code
        == 200
    )


def _extra_session(env, username: str, password: str) -> str:
    actor, sid = env.auth.login(username, password)
    assert actor.is_authenticated
    return sid


def test_console_policy(client, env):
    url = "/api/v1/admin/security"
    assert client.get(url).status_code in (401, 403)
    _login(client, "admin", "secret")
    state = client.get(url).json()

    def change(**changes):
        return client.patch(url, json={"revision": state["revision"], "changes": changes})

    assert change(systemd_scope=0).status_code == 409
    assert change(disk_stop=5).status_code == 409
    assert change(**{"guest.running": 3, "running_total": 4}).status_code == 200
    assert change(running_total=5).status_code == 409
    assert env.settings.security.guest.running == 3
    restarted = build_context(env.settings.model_copy(update={"security": env.security_base}), db=env.db)
    assert restarted.settings.security.running_total == 4
    assert restarted.backends["local"]._policy.guest.running == 3
    state = client.get(url).json()
    assert change(**{"guest.running": state["base"]["guest.running"]}).status_code == 200


def test_visitor_list(client, env):
    import sqlite3
    from wind_modeling.services.visits import record
    url = "/api/v1/admin/visitors"
    assert client.get(url).status_code in (401, 403)
    with sqlite3.connect(env.settings.data_dir / "visits.sqlite3") as db:
        db.execute("CREATE TABLE visits(day TEXT,visitor BLOB,region TEXT,pv INTEGER,PRIMARY KEY(day,visitor))")
        db.execute("INSERT INTO visits VALUES('2020-01-01',X'01','CN',4)")
    for _ in range(2):
        record(env.settings.data_dir, "192.168.1.2")
    _login(client, "admin", "secret")
    response = client.get(url + "?days=0")
    assert response.headers["cache-control"] == "private, no-store"
    assert response.json()["rows"][0][:4] == ["192.168.1.2", "unknown", 2, 1]
    assert client.get("/api/v1/admin/stats?days=0").json()["pv"] == 6
    for i in range(20):
        record(env.settings.data_dir, f"fd00::{i}")
    assert client.get(url).json()["more"]
    assert len(client.get(url + "?page=2").json()["rows"]) == 1


def test_console_stats(client):
    url = "/api/v1/admin/stats"
    assert client.get(url).status_code in (401, 403)
    client.get("/")
    client.get("/app")
    _login(client, "admin", "secret")
    data = client.get(url).json()
    assert (data["pv"], data["uv"], data["users"]) == (2, 1, 1)
    assert data["regions"] == [["unknown", 2, 1]]
    assert len(data["trend"]) == 7
    assert client.get(url + "?days=31").status_code == 422


def test_patch_me_profile_and_email_unique(client: TestClient) -> None:
    _register_user(client, "alice")
    r = client.patch(
        "/api/v1/auth/me",
        json={"display_name": "Alice", "email": "alice@example.com"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["display_name"] == "Alice"
    assert body["email"] == "alice@example.com"
    assert body["created_at"]

    me = client.get("/api/v1/auth/me").json()
    assert me["email"] == "alice@example.com"

    client.post("/api/v1/auth/logout")
    _register_user(client, "bob")
    conflict = client.patch("/api/v1/auth/me", json={"email": "alice@example.com"})
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "email_taken"

    cleared = client.patch("/api/v1/auth/me", json={"email": ""})
    assert cleared.status_code == 200
    assert cleared.json()["email"] is None


def test_change_password_kicks_other_sessions(client: TestClient, env) -> None:
    _register_user(client, "carol", "oldpass123")
    other_sid = _extra_session(env, "carol", "oldpass123")
    assert (
        client.get("/api/v1/auth/me", cookies={SESSION_COOKIE: other_sid}).json()[
            "authenticated"
        ]
        is True
    )

    r = client.post(
        "/api/v1/auth/change-password",
        json={"old_password": "oldpass123", "new_password": "newpass"},
    )
    assert r.status_code == 200
    assert client.get("/api/v1/auth/me").json()["authenticated"] is True
    assert (
        client.get("/api/v1/auth/me", cookies={SESSION_COOKIE: other_sid}).json()[
            "authenticated"
        ]
        is False
    )

    bad = client.post(
        "/api/v1/auth/change-password",
        json={"old_password": "wrong", "new_password": "x"},
    )
    assert bad.status_code == 400
    assert bad.json()["code"] == "invalid_credentials"


def test_admin_list_and_disable_kicks_session(client: TestClient, env) -> None:
    _register_user(client, "dave")
    dave_id = client.get("/api/v1/auth/me").json()["user_id"]
    client.post("/api/v1/auth/logout")

    dave_sid = _extra_session(env, "dave", "password123")
    _login(client, "admin", "secret")
    users = client.get("/api/v1/users").json()
    assert any(u["username"] == "dave" for u in users)

    patched = client.patch(f"/api/v1/users/{dave_id}", json={"disabled": True})
    assert patched.status_code == 200
    assert patched.json()["disabled"] is True

    assert (
        client.get("/api/v1/auth/me", cookies={SESSION_COOKIE: dave_sid}).json()[
            "authenticated"
        ]
        is False
    )
    assert _login(client, "dave", "password123").status_code == 401

    _login(client, "admin", "secret")
    client.patch(f"/api/v1/users/{dave_id}", json={"disabled": False})
    assert _login(client, "dave", "password123").status_code == 200


def test_cannot_disable_self_and_last_admin(client: TestClient) -> None:
    _login(client, "admin", "secret")
    admin_id = client.get("/api/v1/auth/me").json()["user_id"]

    self_disable = client.patch(f"/api/v1/users/{admin_id}", json={"disabled": True})
    assert self_disable.status_code == 400
    assert self_disable.json()["code"] == "cannot_modify_self"

    # 唯一 admin 自降级 → last_admin
    demote = client.patch(f"/api/v1/users/{admin_id}", json={"role": "user"})
    assert demote.status_code == 400
    assert demote.json()["code"] == "last_admin"

    # 第二个 admin 后可互禁；被禁后唯一 admin 不能自降级
    _register_user(client, "erin")
    client.post("/api/v1/auth/logout")
    _login(client, "admin", "secret")
    erin = next(u for u in client.get("/api/v1/users").json() if u["username"] == "erin")
    client.patch(f"/api/v1/users/{erin['id']}", json={"role": "admin"})
    client.post("/api/v1/auth/logout")
    _login(client, "erin", "password123")
    assert client.patch(f"/api/v1/users/{admin_id}", json={"disabled": True}).status_code == 200
    erin_id = client.get("/api/v1/auth/me").json()["user_id"]
    assert (
        client.patch(f"/api/v1/users/{erin_id}", json={"role": "user"}).json()["code"]
        == "last_admin"
    )


def test_non_admin_users_api_forbidden(client: TestClient) -> None:
    _register_user(client, "frank")
    assert client.get("/api/v1/users").status_code == 403
    assert client.patch("/api/v1/users/x", json={"disabled": True}).status_code == 403


def test_reset_password_kicks_session(client: TestClient, env) -> None:
    _register_user(client, "gina")
    gina_id = client.get("/api/v1/auth/me").json()["user_id"]
    client.post("/api/v1/auth/logout")

    gina_sid = _extra_session(env, "gina", "password123")
    _login(client, "admin", "secret")
    assert (
        client.post(
            f"/api/v1/users/{gina_id}/reset-password",
            json={"new_password": "reset123"},
        ).status_code
        == 200
    )
    assert (
        client.get("/api/v1/auth/me", cookies={SESSION_COOKIE: gina_sid}).json()[
            "authenticated"
        ]
        is False
    )
    assert _login(client, "gina", "pass").status_code == 401
    assert _login(client, "gina", "reset123").status_code == 200


def test_admin_edit_others_profile(client: TestClient) -> None:
    _register_user(client, "helen")
    helen_id = client.get("/api/v1/auth/me").json()["user_id"]
    client.post("/api/v1/auth/logout")
    _login(client, "admin", "secret")
    r = client.patch(
        f"/api/v1/users/{helen_id}",
        json={"display_name": "Helen", "email": "helen@ex.com"},
    )
    assert r.status_code == 200
    assert r.json()["display_name"] == "Helen"
    assert r.json()["email"] == "helen@ex.com"


def test_admin_list_shows_invite_lineage(client: TestClient) -> None:
    _login(client, "admin", "secret")
    invite = client.post("/api/v1/auth/invite-codes", json={"max_uses": 1}).json()
    client.post("/api/v1/auth/logout")
    assert (
        client.post(
            "/api/v1/auth/register",
            json={"code": invite["code"], "username": "invited_zoe", "password": "password123"},
        ).status_code
        == 200
    )
    client.post("/api/v1/auth/logout")
    _login(client, "admin", "secret")
    users = {u["username"]: u for u in client.get("/api/v1/users").json()}
    zoe = users["invited_zoe"]
    assert zoe["invited_by"] == "admin"
    assert zoe["invite_code"] == invite["code"]
    admin = users["admin"]
    assert admin["invites_issued"] >= 1
    assert "invited_zoe" in admin["invited_users"]
