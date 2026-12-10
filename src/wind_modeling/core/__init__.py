"""领域内核：纯数据类型与规则，**不依赖任何 IO 框架**。

约束（评审红线）：
- 不得 import fastapi / sqlalchemy / paramiko / yaml；
- 不得访问数据库、文件系统、网络；
- 一切 IO 编排放在 ``services`` / ``scheduler`` / ``execution`` / ``api`` 层。

好处：领域规则可被单测直接覆盖，且更换 Web 框架 / 存储引擎不影响业务语义。
"""

from __future__ import annotations

from .errors import (
    ConfigError,
    JobNotFound,
    JobStateError,
    PairingError,
    ProtocolError,
    WindModelingError,
    WorkerNotFound,
    WorkerUnavailable,
)
from .ids import is_ulid, new_id, short_id, ulid, ulid_timestamp
from .job import (
    ACTIVE_STATUSES,
    CLAIM_STATUSES,
    STEP_SEQUENCE,
    TERMINAL_STATUSES,
    JobQueueView,
    JobRequest,
    JobStatus,
    JobStep,
    can_transition,
    next_step,
)
from .logs import LogEvent, LogLevel, normalize_level
from .worker import (
    Worker,
    WorkerCapabilities,
    WorkerKind,
    WorkerStatus,
    normalize_version,
    normalize_version_request,
    version_matches,
)

__all__ = [
    "ACTIVE_STATUSES",
    "CLAIM_STATUSES",
    "STEP_SEQUENCE",
    "TERMINAL_STATUSES",
    "ConfigError",
    "JobNotFound",
    "JobQueueView",
    "JobRequest",
    "JobStateError",
    "JobStatus",
    "JobStep",
    "LogEvent",
    "LogLevel",
    "PairingError",
    "ProtocolError",
    "WindModelingError",
    "Worker",
    "WorkerCapabilities",
    "WorkerKind",
    "WorkerNotFound",
    "WorkerStatus",
    "WorkerUnavailable",
    "can_transition",
    "is_ulid",
    "new_id",
    "next_step",
    "normalize_level",
    "normalize_version",
    "normalize_version_request",
    "short_id",
    "ulid",
    "ulid_timestamp",
    "version_matches",
]