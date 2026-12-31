"""建模机仓储。

SSH 和本地节点由 YAML 管理，Agent 通过注册接入。
单实例 Hub 通过写事务串行分配容量。current_job_id 标记其中一个在途任务，
本地节点同时查询全部在途任务，重启时一起回收。
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable, Optional, Sequence

from sqlalchemy import and_, case, func, select, update
from sqlalchemy.orm import Session

from ..base import utcnow
from ..models import JobRow, WorkerRow
from ...core.job import CLAIM_STATUSES
from ...core.errors import JobStateError
from ...core.ids import new_id
from ...core.worker import WorkerCapabilities, WorkerKind, WorkerStatus, version_matches

__all__ = ["WorkerRepository"]


class WorkerRepository:
    def __init__(self) -> None:
        self._new_id = new_id

    # ---- 同步（yaml → 托管节点） -------------------------------------
    def sync_managed(
        self,
        session: Session,
        *,
        servers: Iterable,
        on_removed: str = "disable",
    ) -> dict[str, list[str]]:
        """把 ``modeling.servers.yaml`` 同步进库（幂等）。

        - 新增 → 插入
        - 已存在 → 更新 label / 版本能力 / 并发 / enabled，**不动运行态字段**
          （status、current_job_id），避免重启把正在跑的任务踢掉
        - yaml 里已删除 → ``on_removed="disable"`` 置为停用（保留历史关联）
        """
        result = {"created": [], "updated": [], "removed": []}
        seen: list[str] = []
        for server in servers:
            kind = str(getattr(server, "kind", None) or WorkerKind.SSH.value).strip().lower()
            if kind == WorkerKind.LOCAL.value:
                source_key = f"local:{server.id}"
                worker_kind = WorkerKind.LOCAL.value
                default_os = "windows"
                note = "本机工具包（yaml）"
            else:
                source_key = f"ssh:{server.id}"
                worker_kind = WorkerKind.SSH.value
                default_os = "linux"
                note = "托管节点（yaml）"
            seen.append(source_key)
            caps = WorkerCapabilities(
                wc_versions=tuple(server.wc_versions or ("*",)),
                os=(server.os or default_os).strip().lower() or default_os,
                wt_home=server.wt_home,
                concurrency=max(1, int(server.concurrency or 1)),
                jdk_version=str(getattr(server, "jdk_version", "") or "").strip(),
            )
            row = self.get_by_source_key(session, source_key)
            if row is None:
                row = WorkerRow(
                    id=self._new_id(),
                    kind=worker_kind,
                    source_key=source_key,
                    label=server.display_label(),
                    status=WorkerStatus.ONLINE.value,
                    enabled=bool(server.enabled),
                    wc_versions=list(caps.wc_versions),
                    os_type=caps.os,
                    wt_home=caps.wt_home,
                    concurrency=caps.concurrency,
                    jdk_version=caps.jdk_version,
                    current_job_id=None,
                    last_heartbeat=utcnow(),
                    secret_ref=f"servers.yaml:{server.id}",
                    stats={},
                    note=note,
                    created_at=utcnow(),
                    updated_at=utcnow(),
                )
                session.add(row)
                result["created"].append(server.id)
            else:
                row.kind = worker_kind
                row.label = server.display_label()
                row.wc_versions = list(caps.wc_versions)
                row.os_type = caps.os
                row.wt_home = caps.wt_home
                row.concurrency = caps.concurrency
                row.jdk_version = caps.jdk_version
                row.enabled = bool(server.enabled)
                row.note = note
                row.updated_at = utcnow()
                result["updated"].append(server.id)

        if on_removed == "disable":
            stmt = select(WorkerRow).where(
                WorkerRow.kind.in_((WorkerKind.SSH.value, WorkerKind.LOCAL.value)),
                WorkerRow.enabled.is_(True),
            )
            for row in session.scalars(stmt):
                if row.source_key not in seen:
                    row.enabled = False
                    row.updated_at = utcnow()
                    result["removed"].append(row.source_key)
        session.flush()
        return result

    def register_agent(
        self,
        session: Session,
        *,
        worker_id: str,
        label: str,
        capabilities: WorkerCapabilities,
        note: str = "",
    ) -> WorkerRow:
        """Agent 首次配对落库（凭据留在 Agent 本地，这里只存元数据）。"""
        row = WorkerRow(
            id=worker_id,
            kind=WorkerKind.AGENT.value,
            source_key=f"agent:{worker_id}",
            label=label,
            status=WorkerStatus.ONLINE.value,
            enabled=True,
            wc_versions=list(capabilities.wc_versions),
            os_type=capabilities.os,
            wt_home=capabilities.wt_home,
            concurrency=max(1, capabilities.concurrency),
            jdk_version=capabilities.jdk_version,
            current_job_id=None,
            last_heartbeat=utcnow(),
            secret_ref=f"agent-key:{worker_id}",
            stats={},
            note=note or "用户自建节点",
            created_at=utcnow(),
            updated_at=utcnow(),
        )
        session.add(row)
        session.flush()
        return row

    # ---- 查询 -------------------------------------------------------
    def get(self, session: Session, worker_id: str) -> Optional[WorkerRow]:
        return session.get(WorkerRow, worker_id)

    def get_by_source_key(self, session: Session, source_key: str) -> Optional[WorkerRow]:
        stmt = select(WorkerRow).where(WorkerRow.source_key == source_key)
        return session.scalars(stmt).first()

    def get_by_auth_key(self, session: Session, auth_key: str) -> Optional[WorkerRow]:
        """Agent 节点凭长期密钥认领会话（ssh 节点没有密钥）。"""
        if not auth_key:
            return None
        stmt = select(WorkerRow).where(WorkerRow.auth_key == auth_key)
        return session.scalars(stmt).first()

    def set_auth_key(self, session: Session, worker_id: str, auth_key: str) -> None:
        session.execute(
            update(WorkerRow).where(WorkerRow.id == worker_id).values(auth_key=auth_key)
        )

    def list(
        self,
        session: Session,
        *,
        kind: Optional[str] = None,
        include_disabled: bool = True,
    ) -> list[WorkerRow]:
        stmt = select(WorkerRow)
        if kind:
            stmt = stmt.where(WorkerRow.kind == kind)
        if not include_disabled:
            stmt = stmt.where(WorkerRow.enabled.is_(True))
        stmt = stmt.order_by(WorkerRow.kind.asc(), WorkerRow.label.asc())
        return list(session.scalars(stmt))

    @staticmethod
    def claims(session: Session, worker: WorkerRow) -> set[str]:
        ids = {worker.current_job_id} if worker.current_job_id else set()
        if worker.kind == WorkerKind.LOCAL.value:
            ids.update(session.scalars(select(JobRow.id).where(
                JobRow.worker_id == worker.id, JobRow.status.in_(CLAIM_STATUSES)
            )))
        return ids

    def available(self, session: Session, worker: WorkerRow) -> int:
        capacity = worker.concurrency if worker.kind == WorkerKind.LOCAL.value else 1
        return max(0, capacity - len(self.claims(session, worker)))

    def free_candidates(
        self,
        session: Session,
        *,
        requested_version: Optional[str] = None,
    ) -> list[WorkerRow]:
        """空闲且能力匹配的节点（按「繁忙度 → 心跳新旧」排序）。"""
        stmt = select(WorkerRow).where(
            WorkerRow.enabled.is_(True),
            WorkerRow.status.in_([WorkerStatus.ONLINE.value, WorkerStatus.BUSY.value]),
        )
        rows = list(session.scalars(stmt))
        matched = [row for row in rows if self.available(session, row) and version_matches(row.wc_versions or (), requested_version)]
        matched.sort(key=lambda row: (_last_heartbeat(row), row.label))
        return matched

    def counts(self, session: Session) -> dict[str, int]:
        stmt = select(WorkerRow.status, func.count()).group_by(WorkerRow.status)
        return {str(status): int(count) for status, count in session.execute(stmt)}

    # ---- 运行态 -----------------------------------------------------
    def attach_job(self, session: Session, worker_id: str, job_id: str) -> bool:
        # 同一写事务内锁定节点后检查容量，任务状态迁移与占用一同提交。
        worker = session.scalar(select(WorkerRow).where(
            WorkerRow.id == worker_id, WorkerRow.enabled.is_(True),
            WorkerRow.status.in_([WorkerStatus.ONLINE.value, WorkerStatus.BUSY.value]),
        ).with_for_update())
        if not worker or not self.available(session, worker):
            return False
        worker.current_job_id = worker.current_job_id or job_id
        worker.status = WorkerStatus.BUSY.value
        worker.updated_at = utcnow()
        session.flush()
        return True

    def try_start_cleaning(self, session: Session, worker_id: str) -> bool:
        """原子占用节点做包前缀清理（与任务派发互斥，Windchill 不支持并发）。

        条件更新：仅空闲在线节点可被占用；与 attach_job 互为竞争条件，
        谁先提交谁生效（attach 排除 cleaning，cleaning 要求无占用）。
        """
        stmt = (
            update(WorkerRow)
            .where(
                WorkerRow.id == worker_id,
                WorkerRow.enabled.is_(True),
                WorkerRow.current_job_id.is_(None),
                WorkerRow.status.in_(
                    [WorkerStatus.ONLINE.value, WorkerStatus.BUSY.value]
                ),
            )
            .values(
                status=WorkerStatus.CLEANING.value,
                note="包前缀清理中",
                updated_at=utcnow(),
            )
        )
        return bool(session.execute(stmt).rowcount)

    def finish_cleaning(self, session: Session, worker_id: str) -> None:
        """清理结束恢复在线（仅当仍处于 cleaning，避免覆盖管理员停用等操作）。"""
        session.execute(
            update(WorkerRow)
            .where(
                WorkerRow.id == worker_id,
                WorkerRow.status == WorkerStatus.CLEANING.value,
            )
            .values(status=WorkerStatus.ONLINE.value, note="", updated_at=utcnow())
        )

    def detach_job(
        self,
        session: Session,
        worker_id: str,
        *,
        job_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> None:
        """释放节点占用。

        传 ``job_id`` 时为**守卫式释放**：仅当节点当前占用的正是该任务才清空，
        防止旧任务的迟到回调清掉新任务的占用（同机并发红线）。
        """
        worker = session.scalar(select(WorkerRow).where(
            WorkerRow.id == worker_id
        ).with_for_update())
        if not worker or (job_id and worker.current_job_id != job_id):
            return
        remaining = self.claims(session, worker) - {job_id} if job_id else set()
        worker.current_job_id = min(remaining, default=None)
        if status is not None:
            worker.status = status
        elif not remaining and worker.status == WorkerStatus.BUSY.value:
            worker.status = WorkerStatus.ONLINE.value
        worker.updated_at = utcnow()
        session.flush()

    def set_status(
        self,
        session: Session,
        worker_id: str,
        status: WorkerStatus,
        *,
        reason: str = "",
    ) -> None:
        session.execute(
            update(WorkerRow)
            .where(WorkerRow.id == worker_id)
            .values(status=status.value, updated_at=utcnow(), note=reason or "")
        )

    def set_status_if_idle(
        self,
        session: Session,
        worker_id: str,
        status: WorkerStatus,
        *,
        reason: str = "",
    ) -> bool:
        """仅当节点空闲（无占用任务）时改状态。

        在线探测回写专用：探测快照与回写之间节点可能刚被派单，
        无条件 UPDATE 会把忙碌节点刷成 offline → 误判失联重派 → 同机并发。
        """
        stmt = (
            update(WorkerRow)
            .where(
                WorkerRow.id == worker_id,
                WorkerRow.current_job_id.is_(None),
                WorkerRow.status != WorkerStatus.CLEANING.value,
            )
            .values(status=status.value, updated_at=utcnow(), note=reason or "")
        )
        return bool(session.execute(stmt).rowcount)

    def heartbeat(
        self,
        session: Session,
        worker_id: str,
        *,
        job_id: Optional[str] = None,
        stats: Optional[dict] = None,
    ) -> None:
        """心跳；节点已空闲时把状态纠正回 online（避免掉线后一直显示 busy）。

        停用（enabled=False）的节点不得被心跳刷回 online——管理员的停用
        是遏制手段，只能由管理端显式恢复。
        """
        values: dict = {"last_heartbeat": utcnow(), "updated_at": utcnow()}
        if stats is not None:
            values["stats"] = stats
        if job_id is None:
            values["status"] = case(
                (
                    and_(
                        WorkerRow.enabled.is_(True),
                        WorkerRow.status != WorkerStatus.CLEANING.value,
                    ),
                    WorkerStatus.ONLINE.value,
                ),
                else_=WorkerRow.status,
            )
        session.execute(update(WorkerRow).where(WorkerRow.id == worker_id).values(**values))

    def stale_agents(self, session: Session, *, timeout_seconds: float) -> list[WorkerRow]:
        """心跳超时的 Agent 节点（含 ssh 一律忽略：ssh 节点不依赖心跳）。"""
        stmt = select(WorkerRow).where(
            WorkerRow.kind == WorkerKind.AGENT.value,
            WorkerRow.enabled.is_(True),
        )
        now = utcnow()
        out: list[WorkerRow] = []
        for row in session.scalars(stmt):
            last = row.last_heartbeat
            if last is None:
                out.append(row)
                continue
            if last.tzinfo is None:
                last = last.replace(tzinfo=timezone.utc)
            if (now - last).total_seconds() > timeout_seconds:
                out.append(row)
        return out

    def set_enabled(self, session: Session, worker_id: str, enabled: bool) -> Optional[WorkerRow]:
        row = self.get(session, worker_id)
        if row is None:
            return None
        row.enabled = bool(enabled)
        row.status = (
            WorkerStatus.ONLINE.value
            if enabled and row.kind in (WorkerKind.SSH.value, WorkerKind.LOCAL.value)
            else row.status if enabled else WorkerStatus.DISABLED.value
        )
        row.updated_at = utcnow()
        session.flush()
        return row

    def delete(self, session: Session, worker_id: str) -> Optional[WorkerRow]:
        """删除空闲节点；忙碌中抛 ``JobStateError``。"""
        row = self.get(session, worker_id)
        if row is None:
            return None
        if row.current_job_id:
            raise JobStateError(
                f"建模机正在执行任务 {row.current_job_id}，无法删除"
            )
        session.delete(row)
        session.flush()
        return row

    def update_capabilities(
        self,
        session: Session,
        worker_id: str,
        capabilities: WorkerCapabilities,
    ) -> Optional[WorkerRow]:
        row = self.get(session, worker_id)
        if row is None:
            return None
        row.wc_versions = list(capabilities.wc_versions)
        row.os_type = capabilities.os
        row.wt_home = capabilities.wt_home
        row.concurrency = max(1, capabilities.concurrency)
        row.updated_at = utcnow()
        session.flush()
        return row

    def record_stats(self, session: Session, worker_id: str, stats: dict) -> None:
        session.execute(
            update(WorkerRow)
            .where(WorkerRow.id == worker_id)
            .values(stats=stats, updated_at=utcnow())
        )

    def busy_job_ids(self, session: Session) -> Sequence[str]:
        stmt = select(WorkerRow.current_job_id).where(WorkerRow.current_job_id.is_not(None))
        ids = set(session.scalars(stmt))
        ids.update(session.scalars(select(JobRow.id).where(JobRow.status.in_(CLAIM_STATUSES))))
        return sorted(ids)


def _last_heartbeat(row: WorkerRow) -> datetime:
    value = row.last_heartbeat
    if value is None:
        return datetime.min.replace(tzinfo=timezone.utc)
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value