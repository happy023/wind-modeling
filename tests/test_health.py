"""建模机在线探测：只有在线节点才出现在版本列表里。"""

from __future__ import annotations

import asyncio
import socket
import threading
from pathlib import Path
from typing import Optional

import pytest

from wind_modeling.core.worker import WorkerStatus
from wind_modeling.db import create_database
from wind_modeling.services import WorkerRegistry
from wind_modeling.services.health import WorkerHealthProbe
from wind_modeling.settings import Settings

SERVERS_YAML = """
default: up
servers:
  up:
    label: "在线机"
    host: {host_up}
    port: {port_up}
    user: root
    password: x
    wt_home: /ptc/Windchill_11.0/Windchill
  down:
    label: "离线机"
    host: {host_down}
    port: {port_down}
    user: root
    password: x
    wt_home: /ptc/Windchill_11.0/Windchill
"""


class _TcpServer:
    """真实监听的 TCP 端口（只握手不认证，模拟 SSH 端口可达）。"""

    def __init__(self) -> None:
        self.sock = socket.socket()
        self.sock.bind(("127.0.0.1", 0))
        self.sock.listen(8)
        self.port = self.sock.getsockname()[1]
        self._stop = False
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self) -> None:
        while not self._stop:
            try:
                self.sock.settimeout(0.2)
                conn, _addr = self.sock.accept()
                conn.close()
            except (socket.timeout, OSError):
                continue

    def close(self) -> None:
        self._stop = True
        try:
            self.sock.close()
        except OSError:
            pass


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture()
def env(tmp_path: Path):
    server = _TcpServer()
    yaml_path = tmp_path / "servers.yaml"
    yaml_path.write_text(
        SERVERS_YAML.format(
            host_up="127.0.0.1", port_up=server.port,
            host_down="127.0.0.1", port_down=_free_port(),  # 没人监听 → 超时/拒绝
        ),
        encoding="utf-8",
    )
    settings = Settings(
        data_dir=tmp_path,
        database_url=f"sqlite+pysqlite:///{(tmp_path / 'wm.db').as_posix()}",
        servers_file=str(yaml_path),
    )
    db = create_database(settings.resolved_database_url)
    registry = WorkerRegistry(db, servers_file=str(yaml_path))
    with db.write_session() as session:
        registry.sync_managed_servers(servers_file=str(yaml_path))
    yield {"db": db, "registry": registry, "settings": settings}
    server.close()
    db.dispose()


def test_probe_marks_unreachable_machine_offline(env) -> None:
    probe = WorkerHealthProbe(env["db"], env["registry"], timeout=1.0)

    results = asyncio.run(probe.run_once())

    assert len(results) == 2
    online = [r for r in results.values() if r.online]
    offline = [r for r in results.values() if not r.online]
    assert len(online) == 1 and online[0].label == "在线机"
    assert len(offline) == 1 and offline[0].label == "离线机"
    assert online[0].latency_ms is not None


def test_status_reflected_in_api_lists(env) -> None:
    asyncio.run(WorkerHealthProbe(env["db"], env["registry"], timeout=1.0).run_once())

    versions = env["registry"].available_versions()
    labels = [item["labels"][0] for item in versions]
    assert "在线机" in labels
    assert "离线机" not in labels, "离线节点不应出现在版本列表里"


def test_busy_worker_is_not_probed(env) -> None:
    """忙碌中的节点不探测（避免把在跑任务的节点刷成离线）。"""
    from wind_modeling.core.job import JobStatus
    from wind_modeling.db.repositories import JobRepository, WorkerRepository

    with env["db"].write_session() as session:
        workers = WorkerRepository()
        online_row = workers.get_by_source_key(session, "ssh:up")
        job_id = JobRepository().create(session, requested_version="11.0").id
        assert workers.attach_job(session, online_row.id, job_id)

    probe = WorkerHealthProbe(env["db"], env["registry"], timeout=1.0)
    results = asyncio.run(probe.run_once())

    assert "ssh:up" not in results  # 忙碌中跳过
    with env["db"].read_session() as session:
        row = WorkerRepository().get_by_source_key(session, "ssh:up")
        assert row.status == WorkerStatus.BUSY.value


def test_disabled_worker_is_skipped(env) -> None:
    target = next(w["id"] for w in env["registry"].list_workers() if w["label"] == "在线机")
    env["registry"].set_enabled(target, False)
    results = asyncio.run(WorkerHealthProbe(env["db"], env["registry"], timeout=1.0).run_once())
    assert all(r.label != "在线机" for r in results.values())


def test_agent_workers_are_not_probed(env) -> None:
    """Agent 节点由心跳自报状态，不做 TCP 探测。"""
    from wind_modeling.core.worker import WorkerCapabilities
    from wind_modeling.db.repositories import WorkerRepository

    with env["db"].write_session() as session:
        WorkerRepository().register_agent(
            session,
            worker_id="AGENT1",
            label="自建节点",
            capabilities=WorkerCapabilities(wc_versions=("11.0",)),
        )
    results = asyncio.run(WorkerHealthProbe(env["db"], env["registry"], timeout=1.0).run_once())
    assert all(r.worker_id != "AGENT1" for r in results.values())


def test_resolve_server_uses_mtime_cache(env, tmp_path: Path) -> None:
    """yaml 不变时不重复解析（mtime 缓存命中）。"""
    registry = env["registry"]
    with env["db"].read_session() as session:
        worker_id = env["registry"].workers.get_by_source_key(session, "ssh:up").id
    first = registry.resolve_server(worker_id)
    second = registry.resolve_server(worker_id)
    assert first is not None and first.host == "127.0.0.1"
    assert registry._servers_cache_key is not None
    assert first is second, "mtime 未变时应命中缓存"