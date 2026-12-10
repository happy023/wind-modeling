"""业务用例层。

- ``worker_registry``：建模机清单同步、上下线、能力维护
- ``job_service``：创建/查询/取消/重试 + 队列视图
- ``uploads``：上传落盘与路径清洗（Agent 侧只依赖 ``sanitize_rel_path``）

约束：这里**不出现 FastAPI 类型**，异常统一抛 ``core.errors``；
HTTP 状态码的翻译由 ``api_app.errors`` 负责。

包级懒加载，避免 Agent 单文件被拉进 ``db``。
"""

from __future__ import annotations

__all__ = ["JobService", "StoredFile", "WorkerRegistry"]


def __getattr__(name: str):
    if name in ("JobService", "StoredFile"):
        if name == "StoredFile":
            from .uploads import StoredFile

            return StoredFile
        from .job_service import JobService

        return JobService
    if name == "WorkerRegistry":
        from .worker_registry import WorkerRegistry

        return WorkerRegistry
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
