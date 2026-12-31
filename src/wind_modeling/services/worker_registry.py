"""建模机注册表。

职责：
- 把 ``modeling.servers.yaml``（建模机唯一事实源）幂等同步进 ``workers`` 表；
- 对 Agent 节点做心跳巡检与失联下线（心跳数据来自 ``worker_agent`` 网关）；
- 对上提供统一的「节点快照」接口，调度器不关心节点来源。

启动流程::

    app startup
      └─ registry.sync_managed_servers()   # yaml → workers（kind=ssh|local）
      └─ registry.recover_on_startup()     # 崩溃残留：running → lost/重排队
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional, Sequence

from ..core.ids import new_id
from ..core.job import JobStatus
from ..core.worker import WorkerCapabilities, WorkerKind, WorkerStatus
from ..db import Database
from ..db.repositories import JobRepository, WorkerRepository
from ..servers import ServersFile, load_servers
from .mapping import worker_to_dict, worker_to_domain

__all__ = ["WorkerRegistry"]


class WorkerRegistry:
    def __init__(self, db: Database, *, servers_file: Optional[str] = None) -> None:
        self._db = db
        self._servers_file = servers_file
        self._servers_cache_key: Optional[tuple] = None
        self._servers_cache_value = None
        self.workers = WorkerRepository()
        self.jobs = JobRepository()

    # ---- yaml 同步 --------------------------------------------------
    def sync_managed_servers(
        self, *, servers_file: Optional[str] = None, default_id: Optional[str] = None
    ) -> dict:
        """从 ``modeling.servers.yaml`` 同步托管节点。文件缺失不报错（可纯 Agent 部署）。"""
        try:
            cfg: ServersFile = load_servers(servers_file)
        except FileNotFoundError:
            return {"ok": False, "error": "未找到 modeling.servers.yaml", "servers": []}
        except Exception as exc:  # 配置错误要暴露，但不能挡住服务启动
            return {"ok": False, "error": str(exc), "servers": []}

        with self._db.write_session() as session:
            result = self.workers.sync_managed(session, servers=cfg.servers.values())
        return {
            "ok": True,
            "error": None,
            "config_path": str(cfg.path),
            "default": default_id or cfg.default,
            **result,
        }

    # ---- 凭据解析（仅 Hub 直连节点） --------------------------------
    def resolve_server(self, worker_id: str):
        """凭据只从 ``modeling.servers.yaml`` 读（明文，文件已在 .gitignore）。

        带 mtime 缓存：在线探测每 30 秒调用一次、每次建任务也会调用，
        不该反复解析 yaml。
        """
        with self._db.read_session() as session:
            row = self.workers.get(session, worker_id)
            if row is None:
                return None
            secret_ref = row.secret_ref or ""
            worker_kind = row.kind
        if worker_kind not in (
            WorkerKind.SSH.value,
            WorkerKind.LOCAL.value,
        ) or not secret_ref.startswith("servers.yaml:"):
            return None
        server_id = secret_ref.split(":", 1)[1]
        cfg = self._servers_cache()
        if cfg is None:
            return None
        try:
            return cfg.get(server_id)
        except KeyError:
            return None

    def _servers_cache(self):
        """按 (路径, mtime) 缓存已解析的建模机清单。"""
        path = self._servers_file
        if not path:
            return self._load_servers(None)
        try:
            mtime = Path(path).stat().st_mtime
        except OSError:
            return self._load_servers(None)
        cached = self._servers_cache_value
        if cached and self._servers_cache_key == (str(path), mtime):
            return cached
        return self._load_servers(path)

    def _load_servers(self, explicit):
        try:
            cfg = load_servers(explicit)
        except Exception:
            return None
        if explicit:
            try:
                key = (str(explicit), Path(explicit).stat().st_mtime)
            except OSError:
                key = (str(explicit), 0)
            self._servers_cache_key = key
            self._servers_cache_value = cfg
        else:
            self._servers_cache_key = None
            self._servers_cache_value = None
        return cfg

    def build_session(self, worker_id: str, task):
        """为一次执行构造 :class:`~wind_modeling.session.ModelingSession`。

        任务级目录（上传件 / 结果）在这里拼进 session，避免像旧实现那样改全局配置
        导致二次任务路径叠加污染。
        """
        server = self.resolve_server(worker_id)
        if server is None:
            raise LookupError(f"找不到建模机 {worker_id} 的配置（modeling.servers.yaml）")
        if getattr(server, "kind", "ssh") == WorkerKind.LOCAL.value:
            raise LookupError(f"建模机 {worker_id} 为本地工具包，不走 SSH Session")
        encoding = str((task.extra or {}).get("encoding") or "utf-8")
        prefixes = list((task.extra or {}).get("cleanup_prefixes") or [])
        session = server.to_session(
            model_classes=list(task.model_classes),
            local_root=task.upload_dir,
            local_base=task.result_dir,
            encoding=encoding,
        )
        session.cleanup_prefixes = [str(item) for item in prefixes]
        # TOFU 主机密钥：首连记录指纹，之后校验（防 MITM 收取 SSH 明文口令）
        from ..settings import get_settings

        session.known_hosts = str(get_settings().data_dir / "ssh_known_hosts")
        return session

    # ---- 查询 -------------------------------------------------------
    def list_workers(self, *, kind: Optional[str] = None, visible=None) -> list[dict]:
        with self._db.read_session() as session:
            rows = self.workers.list(session, kind=kind)
            return [
                {**worker_to_dict(row), "running_count": len(self.workers.claims(session, row))}
                for row in rows if visible is None or visible(row)
            ]

    def snapshot(self, worker_id: str):
        with self._db.read_session() as session:
            row = self.workers.get(session, worker_id)
            return worker_to_domain(row) if row else None

    def available_versions(self, *, visible=None) -> list[dict]:
        """当前在线节点能提供的版本（前端版本下拉框数据源）。"""
        out: dict[str, dict] = {}
        with self._db.read_session() as session:
            for row in self.workers.list(session):
                if (visible and not visible(row)) or not row.enabled:
                    continue
                if row.status not in (
                    WorkerStatus.ONLINE.value,
                    WorkerStatus.BUSY.value,
                ):
                    continue
                for version in row.wc_versions or ():
                    key = str(version)
                    entry = out.setdefault(
                        key, {"version": key, "workers": 0, "labels": []}
                    )
                    entry["workers"] += 1
                    entry["labels"].append(row.label or row.id)
        return sorted(out.values(), key=lambda item: item["version"])

    # ---- 维护 -------------------------------------------------------
    def set_enabled(self, worker_id: str, enabled: bool) -> Optional[dict]:
        with self._db.write_session() as session:
            row = self.workers.set_enabled(session, worker_id, enabled)
            return worker_to_dict(row) if row else None

    def delete_worker(self, worker_id: str) -> Optional[dict]:
        """删除建模机行。忙碌中抛 ``JobStateError``；不存在返回 ``None``。"""
        with self._db.write_session() as session:
            row = self.workers.get(session, worker_id)
            if row is None:
                return None
            payload = worker_to_dict(row)
            self.workers.delete(session, worker_id)
            return payload

    def update_capabilities(
        self,
        worker_id: str,
        *,
        wc_versions: Sequence[str] = (),
        os_type: str = "linux",
        wt_home: str = "",
        concurrency: int = 1,
    ) -> Optional[dict]:
        caps = WorkerCapabilities.from_dict(
            {
                "wc_versions": list(wc_versions),
                "os": os_type,
                "wt_home": wt_home,
                "concurrency": concurrency,
            }
        )
        with self._db.write_session() as session:
            row = self.workers.update_capabilities(session, worker_id, caps)
            return worker_to_dict(row) if row else None

    # ---- Agent 生命周期 ---------------------------------------------
    def register_agent(
        self,
        *,
        worker_id: str,
        label: str,
        capabilities: WorkerCapabilities,
        note: str = "",
    ) -> dict:
        with self._db.write_session() as session:
            row = self.workers.get(session, worker_id)
            if row is None:
                row = self.workers.register_agent(
                    session,
                    worker_id=worker_id or new_id(),
                    label=label,
                    capabilities=capabilities,
                    note=note,
                )
            else:
                self.workers.heartbeat(session, row.id, stats=None)
                row.label = label or row.label
                row.wc_versions = list(capabilities.wc_versions)
                row.os_type = capabilities.os
                row.wt_home = capabilities.wt_home or row.wt_home
                row.concurrency = max(1, capabilities.concurrency)
                if capabilities.jdk_version:
                    row.jdk_version = capabilities.jdk_version
                # 停用是管理员的遏制手段：不得被注册/心跳路径静默复活
                if row.enabled:
                    row.status = WorkerStatus.ONLINE.value
            return worker_to_dict(row)

    def heartbeat(self, worker_id: str, *, stats: Optional[dict] = None) -> bool:
        with self._db.write_session() as session:
            if self.workers.get(session, worker_id) is None:
                return False
            self.workers.heartbeat(session, worker_id, stats=stats)
            return True

    def mark_offline(self, worker_id: str, *, reason: str = "") -> None:
        with self._db.write_session() as session:
            self.workers.set_status(
                session, worker_id, WorkerStatus.OFFLINE, reason=reason
            )

    def reap_stale_agents(self, *, timeout_seconds: float) -> list[str]:
        """心跳超时的 Agent 置为离线，返回其 worker_id 列表（供调度器处理丢失的任务）。"""
        with self._db.write_session() as session:
            stale = self.workers.stale_agents(session, timeout_seconds=timeout_seconds)
            ids = [row.id for row in stale]
            for row in stale:
                row.status = WorkerStatus.OFFLINE.value
                row.note = "心跳超时"
            return ids

    def recover_on_startup(self) -> dict[str, list[str]]:
        """进程重启后的残留态处理。

        - ``worker.current_job_id`` 仍指向任务 → 该任务结果未知，标记 ``lost``；
        - 任务随后由调度器按 ``job_max_attempts`` 决定是否重排队。
        """
        with self._db.write_session() as session:
            busy_ids = list(self.workers.busy_job_ids(session))
            lost: list[str] = []
            for job_id in busy_ids:
                if self.jobs.transition(
                    session,
                    job_id,
                    from_statuses=[JobStatus.DISPATCHING, JobStatus.RUNNING, JobStatus.CANCELING],
                    to_status=JobStatus.LOST,
                    note="平台重启，任务状态未知",
                ):
                    lost.append(job_id)
            for worker_row in self.workers.list(session):
                if worker_row.current_job_id:
                    self.workers.detach_job(session, worker_row.id)
            return {"lost": lost}