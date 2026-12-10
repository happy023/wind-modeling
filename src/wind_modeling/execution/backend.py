"""执行后端抽象。

平台要同时支持两种执行位置，但对调度器来说必须长得一样：

============  ===============================================  ==================
backend kind  场景                                            通信方向
============  ===============================================  ==================
``ssh``       Hub 能直连建模机，凭据在 Hub（``servers.yaml``）   Hub 拉（SSH）
``agent``     用户自建节点 / Hub 不可达 / 不愿交出凭据         Agent 推（WebSocket）
``local``     Hub 本机离线工具包（``modeling.ps1``）            本机子进程
============  ===============================================  ==================

后端只负责「把任务交出去、把结果与进度报回来」，**不碰队列与状态机**——
那些是 ``scheduler`` 的职责。这样新增执行位置（比如未来的 K8s Job）只需实现
``submit`` / ``cancel`` 两个方法。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Optional, Protocol, Sequence, runtime_checkable

from ..core.job import JobStep

__all__ = ["ExecutionTask", "ExecutionCallbacks", "ExecutionBackend"]


@dataclass(frozen=True, slots=True)
class ExecutionTask:
    """交给某个执行位置的一次性任务描述。"""

    job_id: str
    worker_id: str
    worker_kind: str
    wc_version: Optional[str]
    model_classes: tuple[str, ...]
    upload_dir: str
    result_dir: str
    label: str = ""
    submitted_by: str = ""
    extra: dict = field(default_factory=dict)


@runtime_checkable
class ExecutionCallbacks(Protocol):
    """调度器实现的回调接口（后端→调度器的唯一通道）。"""

    def on_step(self, job_id: str, step: JobStep) -> None:
        """任务进入某一步。"""

    def on_log(
        self,
        job_id: str,
        level: str,
        message: str,
        step: Optional[str] = None,
    ) -> None:
        """一行任务日志（后端负责线程安全投递）。"""

    def on_finished(
        self,
        job_id: str,
        *,
        ok: bool,
        error: Optional[str],
        step: str = "",
        cleanup_warning: Optional[str] = None,
    ) -> None:
        """任务结束（成功 / 失败 / 取消）。``cleanup_warning`` 为远程清理失败文案。"""

    def on_lost(self, job_id: str, *, reason: str) -> None:
        """执行位置失联，结果未知（调度器决定是否重排队）。"""


@runtime_checkable
class ExecutionBackend(Protocol):
    kind: str

    def supports(self, worker_kind: str, worker_id: str) -> bool:
        """能否执行指定节点上的任务。"""

    async def submit(self, task: ExecutionTask) -> None:
        """派发任务（应尽快返回，实际执行在别处）。"""

    async def cancel(self, job_id: str) -> None:
        """请求取消（尽力而为：步骤之间生效）。"""

    def is_running(self, job_id: str) -> bool:
        """本地是否还持有该任务的执行句柄。"""


LogSink = Callable[[str, str, Optional[str]], None]