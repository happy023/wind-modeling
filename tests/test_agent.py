"""Agent 接入集成测试：注册码配对 → 派发 → 收文件 → 回传结果 → 失联转移。

Agent 侧用一个「假 Agent」在测试线程里扮演（收发 JSON 帧 + 二进制帧），
调度器跑真实循环（tick 很小），因此这是**协议 + 网关 + 调度器**的端到端验证。
"""

from __future__ import annotations

import io
import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import pytest
from fastapi.testclient import TestClient

from wind_modeling.api_app.app import create_app
from wind_modeling.api_app.context import build_context
from wind_modeling.core.job import JobStatus
from wind_modeling.core.worker import WorkerCapabilities
from wind_modeling.db import create_database
from wind_modeling.db.repositories import JobRepository, WorkerRepository
from wind_modeling.execution.protocol import MSG, make_frame
from wind_modeling.settings import Settings

JAVA = b"""package ext.app.process.model;

public class BOPTableConfig {
}
"""


@pytest.fixture()
def env(tmp_path: Path):
    settings = Settings(
        data_dir=tmp_path,
        database_url=f"sqlite+pysqlite:///{(tmp_path / 'wm.db').as_posix()}",
        servers_file=str(tmp_path / "none.yaml"),  # 不加载直连节点，只测 Agent
        scheduler_tick_seconds=0.05,
        heartbeat_timeout_seconds=3600,  # 测试里不要触发心跳超时判定
        bootstrap_admin="admin:admin",
    )
    db = create_database(settings.resolved_database_url)
    ctx = build_context(settings, db=db)
    ctx.auth.bootstrap_admins()
    return ctx


@pytest.fixture()
def client(env):
    with TestClient(create_app(env.settings, ctx=env)) as test_client:
        assert test_client.post(
            "/api/v1/auth/login", json={"username": "admin", "password": "admin"}
        ).status_code == 200
        yield test_client


def _wait_for(predicate, timeout: float = 5.0, interval: float = 0.05):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    return None


def _post_job(client: TestClient, *, preferred_worker_id: str, version: str = "11.0", label: str = ""):
    return client.post(
        "/api/v1/jobs",
        data={
            "requested_version": version,
            "label": label,
            "preferred_worker_id": preferred_worker_id,
        },
        files=[("files", ("BOPTableConfig.java", io.BytesIO(JAVA), "text/plain"))],
    )


def _recv_until(socket, predicate, timeout: float = 6.0):
    """在 WS 上读到满足条件的帧。

    注意：``TestClient`` 的 ``receive()`` 返回的是**原始 ASGI 事件字典**
    （``{"type": "websocket.send", "text": ...}``），二进制帧是 ``bytes``。
    """
    deadline = time.time() + timeout
    while time.time() < deadline:
        event = socket.receive()
        if event.get("type") == "websocket.close":
            return None
        if event.get("bytes") is not None:
            continue  # 文件内容，测试不关心
        text = event.get("text")
        if not text:
            continue
        frame = json.loads(text)
        if predicate(frame):
            return frame
    return None


class FakeAgent:
    """测试里的 Agent 客户端：``code`` 用于首次配对，``worker_key`` 用于再次认领。"""

    def __init__(self, socket, code: str = "", worker_key: str = "") -> None:
        self.socket = socket
        self.code = code
        self.worker_key = worker_key
        self.worker_id = ""
        self.logs: list[str] = []
        self.assign: Optional[dict] = None

    def handshake(self) -> dict:
        credentials = {"worker_key": self.worker_key} if self.worker_key else {"code": self.code}
        payload = make_frame(
            MSG.HELLO,
            agent={"name": "假Agent", "version": 1, "platform": "linux"},
            caps={"wc_versions": ["11.0"], "os": "linux", "wt_home": "/ptc/Windchill_11.0/Windchill"},
            **credentials,
        )
        self.socket.send_text(json.dumps(payload))
        frame = _recv_until(self.socket, lambda f: f.get("t") in (MSG.WELCOME, MSG.ERROR))
        assert frame and frame.get("t") == MSG.WELCOME, frame
        self.worker_id = str(frame.get("worker_id") or "")
        if not self.worker_key:
            self.worker_key = str(frame.get("worker_key") or "")
        return frame

    def run_job(
        self,
        *,
        pull_input: bool = True,
        send_result: bool = True,
        report_result: bool = True,
        result_files: Optional[dict] = None,
        ok: bool = True,
        error: Optional[str] = None,
        fail_on: Optional[str] = None,
    ) -> dict:
        """跑完一次任务：收 assign → 拉输入 → 回报进度/日志 → 回传结果。"""
        assign = _recv_until(self.socket, lambda f: f.get("t") == MSG.JOB_ASSIGN)
        assert assign, "未收到任务派发"
        self.assign = assign
        job_id = assign["job_id"]

        for item in assign.get("files") or []:
            if not pull_input:
                break
            self.socket.send_text(
                json.dumps(
                    make_frame(MSG.BLOB_GET, job_id=job_id, rel_path=item["rel_path"], kind="input")
                )
            )
            blob = _recv_until(self.socket, lambda f: f.get("t") == MSG.BLOB_BEGIN)
            assert blob, "平台未返回文件流"

        for step in ("prepare", "upload", "generate", "collect"):
            if fail_on == step:
                self.socket.send_text(
                    json.dumps(make_frame(MSG.LOG, job_id=job_id, level="error",
                                          message=f"{step} 故意失败", step=step))
                )
                self.socket.send_text(
                    json.dumps(make_frame(MSG.JOB_RESULT, job_id=job_id, ok=False,
                                          error=f"{step} 故意失败", step=step))
                )
                return assign
            self.socket.send_text(
                json.dumps(make_frame(MSG.JOB_ACCEPTED, job_id=job_id, step=step))
            )
            self.socket.send_text(
                json.dumps(
                    make_frame(MSG.LOG, job_id=job_id, level="info",
                               message=f"Agent 正在 {step}", step=step)
                )
            )

        if send_result:
            for rel, content in (result_files or {"src_gen/BOPTableConfig.java": b"// generated"}
                                 ).items():
                self.socket.send_text(
                    json.dumps(
                        make_frame(MSG.BLOB_BEGIN, job_id=job_id, kind="result",
                                   rel_path=rel, size=len(content))
                    )
                )
                self.socket.send_bytes(content)
                self.socket.send_text(
                    json.dumps(make_frame(MSG.BLOB_END, job_id=job_id, rel_path=rel))
                )

        if not report_result:
            return assign  # 模拟「接了单就断线」，用于验证失联转移

        self.socket.send_text(
            json.dumps(
                make_frame(MSG.JOB_RESULT, job_id=job_id, ok=ok, error=error, step="done")
            )
        )
        return assign


# ---------------------------------------------------------------- #
# REST: 注册码
# ---------------------------------------------------------------- #
def test_create_pairing_code(client: TestClient) -> None:
    response = client.post(
        "/api/v1/workers/pairing-codes",
        json={"label": "李工的 WC11", "allowed_versions": ["11.0"], "max_uses": 2},
    )
    assert response.status_code == 201
    payload = response.json()
    assert payload["code"].startswith("WM-")
    assert payload["allowed_versions"] == ["11.0"]
    assert payload["state"] == "active"

    listed = client.get("/api/v1/workers/pairing-codes").json()
    assert len(listed) == 1 and listed[0]["label"] == "李工的 WC11"

    assert client.delete(f"/api/v1/workers/pairing-codes/{payload['code']}").json()["revoked"] is True
    assert client.delete(f"/api/v1/workers/pairing-codes/NOPE").status_code == 404


def test_pairing_code_validation(client: TestClient) -> None:
    assert client.post("/api/v1/workers/pairing-codes", json={"max_uses": 0}).status_code == 400
    assert client.post("/api/v1/workers/pairing-codes", json={"ttl_seconds": 1}).status_code == 400


# ---------------------------------------------------------------- #
# WS: 配对
# ---------------------------------------------------------------- #
def test_agent_pairing_creates_worker(client: TestClient, env) -> None:
    code = client.post(
        "/api/v1/workers/pairing-codes", json={"label": "WC11 虚拟机", "allowed_versions": ["11.0"]}
    ).json()["code"]

    with client.websocket_connect("/api/v1/agent/ws") as socket:
        agent = FakeAgent(socket, code=code)
        welcome = agent.handshake()
        assert welcome["worker_key"], "首次配对必须下发长期密钥"
        assert welcome["heartbeat_seconds"] >= 5

        # 版本能力以授权范围为准
        workers = _wait_for(lambda: client.get("/api/v1/workers").json())
        agent_worker = [w for w in workers if w["kind"] == "agent"][0]
        assert agent_worker["capabilities"]["wc_versions"] == ["11.0"]
        assert agent_worker["status"] == "online"
        assert agent_worker["current_job_id"] is None

    # 断开后立刻离线
    offline = _wait_for(
        lambda: [w for w in client.get("/api/v1/workers").json() if w["status"] == "offline"]
    )
    assert offline, "断开后应标记离线"


def test_pairing_code_is_single_use(client: TestClient, env) -> None:
    code = client.post("/api/v1/workers/pairing-codes", json={"max_uses": 1}).json()["code"]
    with client.websocket_connect("/api/v1/agent/ws") as socket:
        FakeAgent(socket, code=code).handshake()

    with client.websocket_connect("/api/v1/agent/ws") as socket:
        socket.send_text(
            json.dumps(make_frame(MSG.HELLO, agent={"name": "再来一次"}, caps={}, code=code))
        )
        frame = _recv_until(socket, lambda f: f.get("t") in (MSG.WELCOME, MSG.ERROR))
        assert frame["t"] == MSG.ERROR
        assert "已被使用" in frame["message"] or "并发使用" in frame["message"]


def test_agent_reconnects_with_worker_key(client: TestClient, env) -> None:
    code = client.post("/api/v1/workers/pairing-codes").json()["code"]
    with client.websocket_connect("/api/v1/agent/ws") as socket:
        first = FakeAgent(socket, code=code)
        key = first.handshake()["worker_key"]

    # 密钥可重复认领（不必重新注册码）
    with client.websocket_connect("/api/v1/agent/ws") as socket:
        again = FakeAgent(socket, worker_key=key)
        welcome = again.handshake()
        assert welcome["worker_id"] == first.worker_id
        assert not welcome.get("worker_key"), "老节点不应再下发密钥"


def test_bad_key_is_rejected(client: TestClient, env) -> None:
    with client.websocket_connect("/api/v1/agent/ws") as socket:
        socket.send_text(
            json.dumps(make_frame(MSG.HELLO, agent={"name": "冒名"}, caps={}, worker_key="deadbeef"))
        )
        frame = _recv_until(socket, lambda f: f.get("t") in (MSG.WELCOME, MSG.ERROR))
        assert frame["t"] == MSG.ERROR and "密钥无效" in frame["message"]


def test_first_frame_must_be_hello(client: TestClient, env) -> None:
    with client.websocket_connect("/api/v1/agent/ws") as socket:
        socket.send_text(json.dumps(make_frame(MSG.LOG, job_id="x", message="hi")))
        frame = _recv_until(socket, lambda f: f.get("t") == MSG.ERROR)
        assert "hello" in frame["message"]


def test_unknown_message_type_is_rejected(client: TestClient, env) -> None:
    with client.websocket_connect("/api/v1/agent/ws") as socket:
        socket.send_text(json.dumps({"t": "evil.command", "v": 1}))
        frame = _recv_until(socket, lambda f: f.get("t") == MSG.ERROR)
        assert "未知消息类型" in frame["message"]


# ---------------------------------------------------------------- #
# WS: 完整任务往返
# ---------------------------------------------------------------- #
def test_job_round_trip_through_agent(client: TestClient, env) -> None:
    code = client.post(
        "/api/v1/workers/pairing-codes", json={"allowed_versions": ["11.0"]}
    ).json()["code"]

    with client.websocket_connect("/api/v1/agent/ws") as socket:
        agent = FakeAgent(socket, code=code)
        agent.handshake()

        response = _post_job(
            client, preferred_worker_id=agent.worker_id, label="Agent 往返"
        )
        job = response.json()
        job_id = job["id"]

        assign = agent.run_job(result_files={"src_gen/ext/BOPTableConfig.java": b"// gen"})

        # 派发内容正确（类名 / 文件清单 / 签名 / 不泄漏 Hub 路径）
        assert assign["model_classes"] == ["ext.app.process.model.BOPTableConfig"]
        assert assign["files"] == [{"rel_path": "BOPTableConfig.java", "size": len(JAVA)}]
        assert assign["sig"] and assign["expires_at"] > 0
        assert "upload_dir" not in assign.get("options", {})

        detail = _wait_for(
            lambda: (
                client.get(f"/api/v1/jobs/{job_id}").json()
                if client.get(f"/api/v1/jobs/{job_id}").json()["status"] == JobStatus.SUCCEEDED.value
                else None
            )
        )
        assert detail, "任务未在预期时间内完成"
        assert detail["status"] == JobStatus.SUCCEEDED.value
        assert detail["worker_label"] == "假Agent"
        assert detail["step"] == "done"

        # 结果文件已落盘并可下载
        results = client.get(f"/api/v1/jobs/{job_id}/results").json()
        assert results["total"] == 1
        assert results["items"][0]["rel_path"] == "src_gen/ext/BOPTableConfig.java"
        download = client.get(f"/api/v1/jobs/{job_id}/download")
        assert download.status_code == 200

# 日志确实落库（含 Agent 上报的日志；LogBus 定时批量落库，需要等一下）
    def _has_agent_logs():
        logs = client.get(f"/api/v1/jobs/{job_id}/logs").json()["items"]
        return logs if any("Agent 正在 generate" in item["message"] for item in logs) else None

    logs = _wait_for(_has_agent_logs, timeout=5)
    assert logs, "应能看到 Agent 上报的日志"
    messages = [item["message"] for item in logs]
    assert any("已收到结果文件" in text for text in messages)


def test_version_mismatch_keeps_job_queued(client: TestClient, env) -> None:
    """Agent 只授权 11.0：12.0 的任务必须留在队列，不能派给它。"""
    code = client.post(
        "/api/v1/workers/pairing-codes", json={"allowed_versions": ["11.0"]}
    ).json()["code"]
    with client.websocket_connect("/api/v1/agent/ws") as socket:
        agent = FakeAgent(socket, code=code)
        agent.handshake()

        response = _post_job(
            client, preferred_worker_id=agent.worker_id, version="12.0"
        )
        job_id = response.json()["id"]
        time.sleep(0.6)
        assert client.get(f"/api/v1/jobs/{job_id}").json()["status"] == JobStatus.QUEUED.value


def test_agent_failure_marks_job_failed(client: TestClient, env) -> None:
    code = client.post("/api/v1/workers/pairing-codes", json={"allowed_versions": ["11.0"]}).json()["code"]
    with client.websocket_connect("/api/v1/agent/ws") as socket:
        agent = FakeAgent(socket, code=code)
        agent.handshake()
        response = _post_job(client, preferred_worker_id=agent.worker_id)
        job_id = response.json()["id"]
        agent.run_job(send_result=False, ok=False, error="generate 失败", fail_on="generate")

        detail = _wait_for(
            lambda: (
                client.get(f"/api/v1/jobs/{job_id}").json()
                if client.get(f"/api/v1/jobs/{job_id}").json()["status"] == JobStatus.FAILED.value
                else None
            )
        )
        assert detail and "故意失败" in (detail["error"] or "")


def test_disconnect_mid_job_requeues(client: TestClient, env) -> None:
    """Agent 掉线：任务标记失联并重新排队。"""
    code = client.post("/api/v1/workers/pairing-codes", json={"allowed_versions": ["11.0"]}).json()["code"]

    with client.websocket_connect("/api/v1/agent/ws") as socket:
        agent = FakeAgent(socket, code=code)
        agent.handshake()
        _post_job(client, preferred_worker_id=agent.worker_id)
        # 接了单但不报结果 → 随连接断开变成「失联」
        assign = agent.run_job(send_result=False, report_result=False)
        job_id = assign["job_id"]

    # 上下文退出即断开连接
    events = _wait_for(
        lambda: [
            event for event in client.get(f"/api/v1/jobs/{job_id}").json()["events"]
            if event["to_status"] == "lost"
        ]
        or None,
        timeout=6,
    )
    assert events, "掉线后应记录 lost"

    # 收敛：重排队后再次派发，但 Agent 已不在 → 任务以失败/排队收尾，不会永远停在 lost
    final = _wait_for(
        lambda: (
            client.get(f"/api/v1/jobs/{job_id}").json()
            if client.get(f"/api/v1/jobs/{job_id}").json()["status"]
            in (JobStatus.QUEUED.value, JobStatus.FAILED.value)
            else None
        ),
        timeout=6,
    )
    assert final is not None, "失联任务应收敛到排队或失败"
    timeline = [
        event["to_status"]
        for event in client.get(f"/api/v1/jobs/{job_id}").json()["events"]
    ]
    assert "dispatching" in timeline and "lost" in timeline, timeline
    assert timeline.index("lost") > timeline.index("dispatching"), timeline


def test_cancel_is_forwarded_to_agent(client: TestClient, env) -> None:
    code = client.post("/api/v1/workers/pairing-codes", json={"allowed_versions": ["11.0"]}).json()["code"]
    with client.websocket_connect("/api/v1/agent/ws") as socket:
        agent = FakeAgent(socket, code=code)
        agent.handshake()
        response = _post_job(client, preferred_worker_id=agent.worker_id)
        job_id = response.json()["id"]

        assign = _recv_until(socket, lambda f: f.get("t") == MSG.JOB_ASSIGN)
        assert assign and assign["job_id"] == job_id

        client.post(f"/api/v1/jobs/{job_id}/cancel")

        frame = _recv_until(socket, lambda f: f.get("t") == MSG.JOB_CANCEL, timeout=5)
        assert frame and frame["job_id"] == job_id

        # Agent 确认取消后（报告失败 + 已置取消标记）→ 任务落为已取消
        client.post(f"/api/v1/jobs/{job_id}/cancel")  # 幂等
        agent.socket.send_text(
            json.dumps(
                make_frame(MSG.JOB_RESULT, job_id=job_id, ok=False, error="用户取消", step="generate")
            )
        )
        detail = _wait_for(
            lambda: (
                client.get(f"/api/v1/jobs/{job_id}").json()
                if client.get(f"/api/v1/jobs/{job_id}").json()["status"] == JobStatus.CANCELED.value
                else None
            )
        )
        assert detail is not None


def test_agent_cannot_touch_foreign_job(client: TestClient, env) -> None:
    """串台防护：Agent 只能报自己名下任务的日志。"""
    code_a = client.post("/api/v1/workers/pairing-codes").json()["code"]
    with client.websocket_connect("/api/v1/agent/ws") as socket_a:
        agent_a = FakeAgent(socket_a, code=code_a)
        agent_a.handshake()
        other_job = _post_job(client, preferred_worker_id=agent_a.worker_id).json()["id"]

    code_b = client.post("/api/v1/workers/pairing-codes").json()["code"]
    with client.websocket_connect("/api/v1/agent/ws") as socket:
        agent = FakeAgent(socket, code=code_b)
        agent.handshake()
        agent.socket.send_text(
            json.dumps(make_frame(MSG.LOG, job_id=other_job, level="error", message="伪造日志"))
        )
        frame = _recv_until(socket, lambda f: f.get("t") == MSG.ERROR, timeout=5)
        assert frame and "不属于本节点" in frame["message"]

    logs = client.get(f"/api/v1/jobs/{other_job}/logs").json()["items"]
    assert not any("伪造日志" in item["message"] for item in logs)


def test_job_signature_rejects_tampering(env) -> None:
    """签名保护：平台用 worker_key 签，篡改 job_id / 过期即无效。"""
    from wind_modeling.execution.protocol import new_worker_key, sign_job, verify_job

    key = new_worker_key()
    signature = sign_job(key, "JOB-1")
    assert verify_job(key, "JOB-1", signature["sig"], signature["expires_at"]) is True
    assert verify_job(key, "JOB-2", signature["sig"], signature["expires_at"]) is False
    assert verify_job("other-key", "JOB-1", signature["sig"], signature["expires_at"]) is False
    assert verify_job(key, "JOB-1", signature["sig"], 1) is False  # 已过期
