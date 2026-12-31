"""ORM 模型（表结构唯一事实源）。

设计约束见 ``docs/ARCHITECTURE.md``：
- 业务主键一律用应用侧 ULID，不依赖任何数据库的自增/序列；
- 只用跨库通用特性（``String`` / ``Integer`` / ``BigInteger`` / ``Boolean`` / ``JSON`` /
  ``UtcDateTime``），不写任何方言原生 SQL；
- ``job_logs`` 用 ``(job_id, seq)`` 唯一约束保证日志序号单调且可断线补发；
- ``workers.source_key`` 唯一，保证 ``modeling.servers.yaml`` 重复同步幂等。
"""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    Boolean,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .base import ID_LEN, Base, JSONColumn, UtcDateTime, utcnow

__all__ = [
    "WorkerRow",
    "JobRow",
    "JobFileRow",
    "JobLogRow",
    "JobEventRow",
    "PairingCodeRow",
    "UserRow",
    "InviteCodeRow",
    "SessionRow",
    "SiteSettingRow",
]


class AdmissionRow(Base):
    """独立于任务生命周期的配额流水。guard 行作为事务互斥锁。"""
    __tablename__ = "admissions"
    id: Mapped[str] = mapped_column(String(ID_LEN), primary_key=True)
    job: Mapped[str] = mapped_column(String(ID_LEN), index=True)
    owner: Mapped[str] = mapped_column(String(ID_LEN), index=True)
    address: Mapped[str] = mapped_column(String(64), index=True)
    created_at: Mapped[object] = mapped_column(UtcDateTime, default=utcnow, index=True)


class WorkerRow(Base):
    """建模机（执行节点）。

    ``kind=ssh|local`` 由 yaml 同步；``kind=agent`` 由用户注册。
    """

    __tablename__ = "workers"

    id: Mapped[str] = mapped_column(String(ID_LEN), primary_key=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False, default="ssh")
    #: 稳定来源标识：ssh/local 为 "{kind}:<yaml id>"；agent 为 "agent:<worker id>"
    source_key: Mapped[str] = mapped_column(String(160), nullable=False, unique=True)
    label: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="offline")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    # ---- 能力（版本选择的核心） ----
    wc_versions: Mapped[list] = mapped_column(JSONColumn, nullable=False, default=list)
    os_type: Mapped[str] = mapped_column(String(16), nullable=False, default="linux")
    wt_home: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    concurrency: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    jdk_version: Mapped[str] = mapped_column(String(64), nullable=False, default="")

    # ---- 运行态 ----
    current_job_id: Mapped[str | None] = mapped_column(
        String(ID_LEN), ForeignKey("jobs.id", ondelete="SET NULL"), nullable=True
    )
    last_heartbeat: Mapped[object | None] = mapped_column(UtcDateTime, nullable=True)
    secret_ref: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    #: Agent 节点的长期密钥（配对时下发）；ssh 节点为空
    auth_key: Mapped[str] = mapped_column(String(128), nullable=False, default="")
    stats: Mapped[dict] = mapped_column(JSONColumn, nullable=False, default=dict)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")

    created_at: Mapped[object] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[object] = mapped_column(
        UtcDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )

    __table_args__ = (
        Index("ix_workers_status", "status", "kind"),
        Index("ix_workers_current_job", "current_job_id"),
    )


class JobRow(Base):
    """建模任务。执行状态的唯一事实源。"""

    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(ID_LEN), primary_key=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="queued")
    step: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")

    # ---- 版本选择 ----
    requested_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    requested_version_raw: Mapped[str] = mapped_column(String(32), nullable=False, default="")

    # ---- 队列 / 调度 ----
    worker_id: Mapped[str | None] = mapped_column(
        String(ID_LEN), ForeignKey("workers.id", ondelete="SET NULL"), nullable=True
    )
    #: 提交时指定的建模机，缺失时不派发
    preferred_worker_id: Mapped[str | None] = mapped_column(String(ID_LEN), nullable=True)
    retention_done: Mapped[int] = mapped_column(Integer, default=0)
    retention_role: Mapped[str | None] = mapped_column(String(16), nullable=True)
    #: 任务归属：NULL 为历史无归属任务，g: 前缀为游客，登录用户填 users.id
    owner_user_id: Mapped[str | None] = mapped_column(String(ID_LEN), nullable=True)
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: 排序键：epoch 毫秒（MySQL DATETIME 秒级精度的兜底）
    enqueue_ms: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    attempt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cancel_requested: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    # ---- 输入输出 ----
    label: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    submitted_by: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    model_classes: Mapped[list] = mapped_column(JSONColumn, nullable=False, default=list)
    file_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    input_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    #: 上传源编码（utf-8 / gbk），提交时自动检测
    source_encoding: Mapped[str] = mapped_column(String(16), nullable=False, default="utf-8")
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: 远程清理失败时的警告（任务终态仍按原结果）
    cleanup_warning: Mapped[str | None] = mapped_column(Text, nullable=True)
    log_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    created_at: Mapped[object] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[object] = mapped_column(
        UtcDateTime, nullable=False, default=utcnow, onupdate=utcnow
    )
    started_at: Mapped[object | None] = mapped_column(UtcDateTime, nullable=True)
    finished_at: Mapped[object | None] = mapped_column(UtcDateTime, nullable=True)

    worker: Mapped["WorkerRow | None"] = relationship(
        "WorkerRow", foreign_keys=[worker_id], lazy="selectin"
    )

    __table_args__ = (
        Index("ix_jobs_queue", "status", "priority", "enqueue_ms"),
        Index("ix_jobs_worker", "worker_id"),
        Index("ix_jobs_created", "created_at"),
        Index("ix_jobs_version", "requested_version"),
        Index("ix_jobs_owner", "owner_user_id"),
    )


class JobFileRow(Base):
    """任务文件：``role=input`` 为上传的模型源码，``role=result`` 为生成物。"""

    __tablename__ = "job_files"

    id: Mapped[str] = mapped_column(String(ID_LEN), primary_key=True)
    job_id: Mapped[str] = mapped_column(
        String(ID_LEN), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="input")
    rel_path: Mapped[str] = mapped_column(String(512), nullable=False)
    size: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[object] = mapped_column(UtcDateTime, nullable=False, default=utcnow)

    __table_args__ = (
        Index("ix_job_files_job", "job_id", "role"),
    )


class JobLogRow(Base):
    """任务日志。``(job_id, seq)`` 唯一：前端按 ``since_seq`` 增量补发。"""

    __tablename__ = "job_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(
        String(ID_LEN), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    level: Mapped[str] = mapped_column(String(16), nullable=False, default="info")
    step: Mapped[str | None] = mapped_column(String(16), nullable=True)
    message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    ts: Mapped[object] = mapped_column(UtcDateTime, nullable=False, default=utcnow)

    __table_args__ = (
        UniqueConstraint("job_id", "seq", name="uq_job_logs_job_seq"),
        Index("ix_job_logs_job", "job_id", "seq"),
    )


class JobEventRow(Base):
    """任务状态变更时间线（审计与排障用）。"""

    __tablename__ = "job_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_id: Mapped[str] = mapped_column(
        String(ID_LEN), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False
    )
    ts: Mapped[object] = mapped_column(UtcDateTime, nullable=False, default=utcnow)
    from_status: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    to_status: Mapped[str] = mapped_column(String(16), nullable=False, default="")
    worker_id: Mapped[str | None] = mapped_column(String(ID_LEN), nullable=True)
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")


class PairingCodeRow(Base):
    """Agent 注册码：一次性配对，换发长期 worker_key。"""

    __tablename__ = "pairing_codes"

    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    label: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    allowed_versions: Mapped[list] = mapped_column(JSONColumn, nullable=False, default=list)
    max_uses: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    uses: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expires_at: Mapped[object] = mapped_column(UtcDateTime, nullable=False)
    revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    worker_id: Mapped[str | None] = mapped_column(String(ID_LEN), nullable=True)
    created_at: Mapped[object] = mapped_column(UtcDateTime, nullable=False, default=utcnow)


class UserRow(Base):
    """平台登录用户（guest 不入库）。"""

    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(ID_LEN), primary_key=True)
    username: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False, default="user")
    disabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    display_name: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    #: 可空；有值时全局唯一（空串应规范为 NULL）
    email: Mapped[str | None] = mapped_column(String(255), nullable=True, unique=True)
    #: 邀请人；bootstrap 管理员为空
    invited_by_user_id: Mapped[str | None] = mapped_column(String(ID_LEN), nullable=True)
    #: 注册所用邀请码
    invite_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[object] = mapped_column(UtcDateTime, nullable=False, default=utcnow)

    __table_args__ = (Index("ix_users_invited_by", "invited_by_user_id"),)


class InviteCodeRow(Base):
    """用户邀请码（与 Agent pairing_codes 分开）。"""

    __tablename__ = "invite_codes"

    code: Mapped[str] = mapped_column(String(64), primary_key=True)
    created_by_user_id: Mapped[str] = mapped_column(String(ID_LEN), nullable=False)
    max_uses: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    use_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    expires_at: Mapped[object | None] = mapped_column(UtcDateTime, nullable=True)
    revoked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[object] = mapped_column(UtcDateTime, nullable=False, default=utcnow)

    __table_args__ = (Index("ix_invite_created_by", "created_by_user_id"),)


class SessionRow(Base):
    """服务端 Session（Cookie 存 session id）。"""

    __tablename__ = "sessions"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        String(ID_LEN), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    expires_at: Mapped[object] = mapped_column(UtcDateTime, nullable=False)
    created_at: Mapped[object] = mapped_column(UtcDateTime, nullable=False, default=utcnow)

    __table_args__ = (Index("ix_sessions_user", "user_id"),)


class SiteSettingRow(Base):
    """站点级键值配置（公开联系信息等）。"""

    __tablename__ = "site_settings"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False, default="")