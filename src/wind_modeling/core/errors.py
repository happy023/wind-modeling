"""领域异常。

分层约定：``core`` 不依赖 FastAPI / SQLAlchemy，异常在此定义，
API 层负责把这些异常翻译成 HTTP 状态码（见 ``wind_modeling.api_app.errors``）。
"""

from __future__ import annotations

__all__ = [
    "WindModelingError",
    "ConfigError",
    "JobNotFound",
    "JobStateError",
    "WorkerNotFound",
    "WorkerUnavailable",
    "PairingError",
    "ProtocolError",
]


class WindModelingError(Exception):
    """平台内所有可预期错误的基类。"""


class ConfigError(WindModelingError):
    """配置缺失或非法。"""


class JobNotFound(WindModelingError):
    def __init__(self, job_id: str) -> None:
        super().__init__(f"任务不存在: {job_id}")
        self.job_id = job_id


class JobStateError(WindModelingError):
    """任务当前状态不允许该操作（如取消已完成任务）。"""


class WorkerNotFound(WindModelingError):
    def __init__(self, worker_id: str) -> None:
        super().__init__(f"建模机不存在: {worker_id}")
        self.worker_id = worker_id


class WorkerUnavailable(WindModelingError):
    """没有满足版本要求且空闲的建模机。"""


class PairingError(WindModelingError):
    """Agent 注册码无效 / 过期 / 已使用。"""


class ProtocolError(WindModelingError):
    """Agent 通信协议违例。"""