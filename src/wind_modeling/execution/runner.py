"""建模任务执行器：把「一个任务」跑成「四步流水线」。

复用 :mod:`wind_modeling.engine.steps` 的四个步骤函数，而不是直接调一把梭的
``pipeline.modeling``，原因有三：

1. **步骤级进度**：调度器需要知道当前在第几步，才能写进数据库并推给前端
   （一把梭只有「开始 / 结束」两态）；
2. **可取消**：步骤之间检查取消标记，用户点取消不必等整个 ant 任务跑完；
3. **零重复实现**：Windows / Linux 双平台、ant 与 sql_script 细节都在引擎里。

执行器**不知道队列、调度、数据库**的存在：它只收一个 :class:`RunRequest`，
通过回调上报进度与结果。SSH 直连（``ssh_backend``）与远端 Agent（``worker_agent/gateway``）
共用它，因此两种接入方式的执行行为完全一致。

流水线结束后（成功 / 失败 / 取消）始终 best-effort 清理远程本次类文件。
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence

from .. import session as session_api
from ..core.job import JobStep
from ..engine.logs import log_sink
from ..session import ModelingSession

__all__ = ["RunRequest", "RunResult", "ModelingRunner", "CancelToken", "resolve_stage"]

#: 步骤 → ``wind_modeling.session`` 门面函数名（后期绑定，便于测试替换）。
_STAGE_FUNCS = {
    JobStep.PREPARE: "prepare",
    JobStep.UPLOAD: "upload",
    JobStep.GENERATE: "generate",
    JobStep.COLLECT: "collect",
}


def resolve_stage(step: JobStep) -> Callable[[ModelingSession], dict]:
    """按步骤取门面函数（统一契约：入参 session，返回结果字典）。"""
    try:
        name = _STAGE_FUNCS[step]
    except KeyError as exc:  # pragma: no cover - 由 STEP_SEQUENCE 保证不发生
        raise KeyError(f"未知步骤: {step}") from exc
    return getattr(session_api, name)


#: 步骤顺序（与 ``core.job.STEP_SEQUENCE`` 保持一致）
STEP_SEQUENCE = JobStep.PREPARE, JobStep.UPLOAD, JobStep.GENERATE, JobStep.COLLECT


@dataclass(frozen=True, slots=True)
class RunRequest:
    """一次执行所需的全部输入（与调度、传输无关）。"""

    job_id: str
    model_classes: Sequence[str]
    upload_dir: str
    result_dir: str
    session: ModelingSession
    label: str = ""
    extra: dict = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class RunResult:
    ok: bool
    step: JobStep = JobStep.DONE
    error: Optional[str] = None
    steps_done: tuple[str, ...] = ()
    cleanup_error: Optional[str] = None


class CancelToken:
    """跨线程取消标记：调度器置位，执行器在步骤之间检查。"""

    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    @property
    def canceled(self) -> bool:
        return self._event.is_set()


class ModelingRunner:
    """同步执行器（阻塞式）。调用方负责放到线程 / 子进程里跑。"""

    def __init__(
        self,
        *,
        on_log: Optional[Callable[[str, str, Optional[str]], None]] = None,
        on_step: Optional[Callable[[JobStep], None]] = None,
        cancel: Optional[CancelToken] = None,
    ) -> None:
        # on_log(level, message, step)
        self._on_log = on_log or (lambda level, message, step: None)
        self._on_step = on_step or (lambda step: None)
        self._cancel = cancel or CancelToken()
        self._current_step: JobStep = JobStep.PENDING

    @property
    def current_step(self) -> JobStep:
        return self._current_step

    def cancel(self) -> None:
        self._cancel.cancel()

    # ---- 主流程 -------------------------------------------------------
    def run(self, request: RunRequest) -> RunResult:
        done: list[str] = []
        # RunRequest.model_classes 是权威来源；session 上漏填时补上（Agent 曾踩坑）
        if request.model_classes and not request.session.model_classes:
            request.session.model_classes = list(request.model_classes)

        def emit(level: str, message: str) -> None:
            self._on_log(level, message, self._current_step.value)

        def sink(level: str, message: str) -> None:
            emit(level, message)

        result = RunResult(ok=False, step=JobStep.PREPARE, error="未执行", steps_done=())
        with log_sink(sink):
            try:
                for step in STEP_SEQUENCE:
                    if self._cancel.canceled:
                        emit("warning", f"任务已取消（在「{step.value}」之前中止）")
                        result = RunResult(
                            ok=False, step=step, error="任务已取消", steps_done=tuple(done)
                        )
                        break
                    self._current_step = step
                    self._on_step(step)
                    emit("info", f"=== 步骤 {step.value} 开始 ===")
                    try:
                        # 门面统一签名：入参 session，返回结果字典
                        stage = resolve_stage(step)(request.session)
                    except Exception as exc:  # 单步异常不能让整个调度器崩掉
                        message = f"{step.value} 阶段异常: {exc}"
                        emit("error", message)
                        result = RunResult(
                            ok=False, step=step, error=message, steps_done=tuple(done)
                        )
                        break
                    if not stage.get("ok"):
                        message = str(stage.get("error") or f"{step.value} 失败")
                        emit("error", message)
                        result = RunResult(
                            ok=False, step=step, error=message, steps_done=tuple(done)
                        )
                        break
                    done.append(step.value)
                    emit("success", f"=== 步骤 {step.value} 完成 ===")
                else:
                    self._current_step = JobStep.DONE
                    result = RunResult(ok=True, step=JobStep.DONE, steps_done=tuple(done))
            finally:
                cleanup_error = self._cleanup_all(request.session, emit)
                if cleanup_error:
                    result = RunResult(
                        ok=result.ok,
                        step=result.step,
                        error=result.error,
                        steps_done=result.steps_done,
                        cleanup_error=cleanup_error,
                    )
        return result

    def _cleanup_all(
        self,
        session: ModelingSession,
        emit: Callable[[str, str], None],
    ) -> Optional[str]:
        """best-effort：先清本次类文件，再清配置的包前缀目录。"""
        errors: list[str] = []
        file_err = self._run_cleanup(
            "远程类文件清理", lambda: session_api.cleanup(session), emit
        )
        if file_err:
            errors.append(file_err)
        if session.cleanup_prefixes:
            pkg_err = self._run_cleanup(
                "包前缀目录清理", lambda: session_api.cleanup_packages(session), emit
            )
            if pkg_err:
                errors.append(pkg_err)
        return "；".join(errors) if errors else None

    def _run_cleanup(
        self,
        title: str,
        action: Callable[[], dict],
        emit: Callable[[str, str], None],
    ) -> Optional[str]:
        emit("info", f"=== {title}开始 ===")
        try:
            outcome = action()
        except Exception as exc:
            message = f"{title}异常: {exc}"
            emit("warning", message)
            return message
        if outcome.get("ok"):
            emit("success", f"=== {title}完成 ===")
            return None
        message = str(outcome.get("error") or f"{title}失败")
        emit("warning", message)
        return message
