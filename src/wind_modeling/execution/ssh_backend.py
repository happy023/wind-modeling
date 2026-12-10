"""SSH 执行后端：Hub 主动连建模机，在 Hub 进程内起线程跑流水线。

线程模型：一个任务一个 ``threading.Thread``（paramiko 是阻塞库，不适合直接跑
在事件循环里）。日志通过 ``log_sink`` 就地投递到 LogBus（线程安全），
调度器与事件循环都不阻塞。
"""

from __future__ import annotations

import threading
from typing import Callable, Optional

from ..core.worker import WorkerKind
from .backend import ExecutionCallbacks, ExecutionTask
from .runner import CancelToken, ModelingRunner, RunRequest, RunResult

__all__ = ["SshExecutionBackend"]


class SshExecutionBackend:
    kind = WorkerKind.SSH.value

    def __init__(
        self,
        *,
        callbacks: ExecutionCallbacks,
        build_session: Callable[[str, ExecutionTask], object],
        log: Optional[Callable[[str], None]] = None,
    ) -> None:
        """
        :param callbacks: 调度器回调（步骤 / 日志 / 完成 / 失联）
        :param build_session: ``(worker_id, task) -> ModelingSession``，
            由 :class:`~wind_modeling.services.WorkerRegistry` 提供（凭据只从 yaml 读）
        """
        self._callbacks = callbacks
        self._build_session = build_session
        self._log = log or (lambda message: None)
        self._lock = threading.RLock()
        self._running: dict[str, CancelToken] = {}

    # ---- ExecutionBackend -------------------------------------------
    def supports(self, worker_kind: str, worker_id: str) -> bool:
        return worker_kind == WorkerKind.SSH.value

    async def submit(self, task: ExecutionTask) -> None:
        token = CancelToken()
        with self._lock:
            self._running[task.job_id] = token
        thread = threading.Thread(
            target=self._execute,
            args=(task, token),
            name=f"wm-ssh-{task.job_id[-8:]}",
            daemon=True,
        )
        thread.start()

    async def cancel(self, job_id: str) -> None:
        with self._lock:
            token = self._running.get(job_id)
        if token is not None:
            token.cancel()

    def is_running(self, job_id: str) -> bool:
        with self._lock:
            return job_id in self._running

    # ---- 内部 -------------------------------------------------------
    def _is_current(self, job_id: str, token: CancelToken) -> bool:
        """本线程是否仍是该任务的当前代际。

        任务失联重排后可能再次派发（新 token 覆盖旧 entry）；旧线程的
        迟到回调必须丢弃，否则会推进/终结新 attempt、误清占用。
        """
        with self._lock:
            return self._running.get(job_id) is token

    def _execute(self, task: ExecutionTask, token: CancelToken) -> None:
        def on_log(level: str, message: str, step) -> None:
            if self._is_current(task.job_id, token):
                self._callbacks.on_log(task.job_id, level, message, step)

        def on_step(step) -> None:
            if self._is_current(task.job_id, token):
                self._callbacks.on_step(task.job_id, step)

        def on_finished(**kwargs) -> None:
            if self._is_current(task.job_id, token):
                self._callbacks.on_finished(task.job_id, **kwargs)

        runner = ModelingRunner(
            on_log=on_log,
            on_step=on_step,
            cancel=token,
        )
        try:
            session = self._build_session(task.worker_id, task)
        except Exception as exc:
            on_log("error", f"无法获取建模机凭据: {exc}", None)
            on_finished(ok=False, error=f"建模机凭据不可用: {exc}")
            self._forget(task.job_id, token)
            return

        request = RunRequest(
            job_id=task.job_id,
            model_classes=tuple(task.model_classes),
            upload_dir=task.upload_dir,
            result_dir=task.result_dir,
            session=session,
            label=task.label,
        )
        try:
            result: RunResult = runner.run(request)
        except Exception as exc:  # 兜底：绝不让线程静默死掉
            on_log("error", f"执行异常: {exc}", runner.current_step.value)
            on_finished(ok=False, error=str(exc), step=runner.current_step.value)
            self._forget(task.job_id, token)
            return

        if result.ok:
            on_log("success", "建模流程全部完成", result.step.value)
        elif result.error:
            on_log("error", f"建模失败: {result.error}", result.step.value)
        on_finished(
            ok=result.ok,
            error=result.error,
            step=result.step.value,
            cleanup_warning=result.cleanup_error,
        )
        self._forget(task.job_id, token)

    def _forget(self, job_id: str, token: CancelToken) -> None:
        with self._lock:
            # 只清理自己的代际：旧线程不得删掉新 attempt 的 token
            if self._running.get(job_id) is token:
                self._running.pop(job_id, None)