"""建模任务的领域模型（纯数据 + 状态机规则，不含 IO）。

状态流转::

    queued ──▶ dispatching ──▶ running ──▶ succeeded
       ▲           │             │
       │           ├──▶ canceled│
       └── requeue ┘             ├──▶ failed
         (worker 掉线)           └──▶ lost ──▶ queued (可重试)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, Tuple

__all__ = [
    "JobStatus",
    "JobStep",
    "JobRequest",
    "JobQueueView",
    "ACTIVE_STATUSES",
    "CLAIM_STATUSES",
    "PENDING_STATUSES",
    "TERMINAL_STATUSES",
    "STEP_SEQUENCE",
    "can_transition",
    "next_step",
]


class JobStatus(str, Enum):
    #: 草稿：历史状态（库中可能仍有旧行）；新任务不再创建 draft。
    DRAFT = "draft"
    QUEUED = "queued"
    DISPATCHING = "dispatching"
    RUNNING = "running"
    CANCELING = "canceling"
    CANCELED = "canceled"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    LOST = "lost"  # 执行节点失联，任务结果未知

    def __str__(self) -> str:  # pragma: no cover
        return self.value


class JobStep(str, Enum):
    PENDING = "pending"
    PREPARE = "prepare"
    UPLOAD = "upload"
    GENERATE = "generate"
    COLLECT = "collect"
    DONE = "done"

    def __str__(self) -> str:  # pragma: no cover
        return self.value


#: 建模流水线固定四步（与 ``wind_modeling.session.run_pipeline`` 一致）
STEP_SEQUENCE: Tuple[JobStep, ...] = (
    JobStep.PREPARE,
    JobStep.UPLOAD,
    JobStep.GENERATE,
    JobStep.COLLECT,
)

ACTIVE_STATUSES = frozenset(
    {
        JobStatus.QUEUED,
        JobStatus.DISPATCHING,
        JobStatus.RUNNING,
        JobStatus.CANCELING,
    }
)

#: 已占用执行节点的状态
CLAIM_STATUSES = frozenset(
    {
        JobStatus.DISPATCHING,
        JobStatus.RUNNING,
        JobStatus.CANCELING,
    }
)

TERMINAL_STATUSES = frozenset(
    {
        JobStatus.SUCCEEDED,
        JobStatus.FAILED,
        JobStatus.CANCELED,
        JobStatus.LOST,
    }
)

#: 还没进入调度视野的状态（草稿 / 排队中）
PENDING_STATUSES = frozenset({JobStatus.DRAFT, JobStatus.QUEUED})

_ALLOWED_TRANSITIONS = {
    JobStatus.DRAFT: frozenset(
        {JobStatus.QUEUED, JobStatus.CANCELED, JobStatus.FAILED}
    ),
    JobStatus.QUEUED: frozenset(
        {JobStatus.DISPATCHING, JobStatus.CANCELED, JobStatus.FAILED}
    ),
    JobStatus.DISPATCHING: frozenset(
        {JobStatus.RUNNING, JobStatus.QUEUED, JobStatus.LOST, JobStatus.FAILED, JobStatus.CANCELED}
    ),
    JobStatus.RUNNING: frozenset(
        {
            JobStatus.SUCCEEDED,
            JobStatus.FAILED,
            JobStatus.CANCELED,
            JobStatus.CANCELING,
            JobStatus.LOST,
        }
    ),
    JobStatus.CANCELING: frozenset(
        {JobStatus.CANCELED, JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.LOST}
    ),
    JobStatus.LOST: frozenset({JobStatus.QUEUED, JobStatus.FAILED}),
    JobStatus.SUCCEEDED: frozenset({JobStatus.QUEUED}),  # 手动重试（再跑一遍）
    JobStatus.FAILED: frozenset({JobStatus.QUEUED}),  # 手动重试
    JobStatus.CANCELED: frozenset({JobStatus.QUEUED}),  # 手动重试
}


def can_transition(src: JobStatus, dst: JobStatus) -> bool:
    return dst in _ALLOWED_TRANSITIONS.get(src, frozenset())


def next_step(step: Optional[JobStep]) -> Optional[JobStep]:
    """给定当前步骤，返回下一步骤；已是最后一步返回 ``DONE``。"""
    if step is None:
        return JobStep.PREPARE
    try:
        index = STEP_SEQUENCE.index(step)
    except ValueError:
        return JobStep.DONE
    if index + 1 >= len(STEP_SEQUENCE):
        return JobStep.DONE
    return STEP_SEQUENCE[index + 1]


@dataclass(frozen=True, slots=True)
class JobRequest:
    """创建任务时的入参（与传输层无关）。"""

    requested_version: Optional[str] = None  # None / "any" = 不限定版本
    preferred_worker_id: Optional[str] = None  # 必填：指定建模机；创建时不可为空
    model_classes: Tuple[str, ...] = ()
    file_names: Tuple[str, ...] = ()
    label: str = ""
    priority: int = 0
    submitted_by: str = ""
    owner_user_id: Optional[str] = None  # g: 前缀为游客，None 为无归属的历史任务
    job_id: Optional[str] = None  # 由调用方预分配（上传目录需要先知道 id）
    source_encoding: str = "utf-8"  # utf-8 / gbk，提交时自动检测

    @property
    def effective_version(self) -> Optional[str]:
        """归一化版本诉求：空串 / "any" / "*" 均视为不限定。"""
        version = (self.requested_version or "").strip()
        if version.lower() in ("", "any", "*", "auto", "自动"):
            return None
        return version


@dataclass(frozen=True, slots=True)
class JobQueueView:
    """队列位置视图：给前端展示「前面还有几个 / 预计等待多久」。"""

    job_id: str
    position: int  # 从 1 开始；1 表示下一个执行
    ahead: int
    waiting: int
    estimated_wait_seconds: Optional[int] = None
    reason: str = ""
    extra: dict = field(default_factory=dict)