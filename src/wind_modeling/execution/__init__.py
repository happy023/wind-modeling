"""执行层：把任务交给执行位置并跑完四步。

- ``runner``    ：四步流水线（prepare → upload → generate → collect），与传输无关；
- ``backend``   ：执行后端协议（任务派发 / 取消 / 是否还在跑）；
- ``ssh_backend``：Hub 主动 SSH（拉模式）；
- ``local_backend``：Hub 本机调用离线工具包 ``modeling.ps1``；
- ``protocol``  ：与远端 Agent 的结构化作业协议；
- ``logbus``    ：任务日志的落库与实时分发（依赖 db，仅 Hub 用）。

这一层**不知道任务队列的存在**，因此 SSH 与 Agent 两种模式复用同一份执行逻辑；
local 走黑盒脚本但仍对接同一套 ``ExecutionBackend`` 契约。

包级不急导入 ``logbus`` / ``ssh_backend`` / ``local_backend``，以便 Agent 单文件排除 ``db`` / ``fastapi``。
"""

from __future__ import annotations

__all__ = [
    "MSG",
    "STEP_SEQUENCE",
    "CancelToken",
    "ExecutionBackend",
    "ExecutionCallbacks",
    "ExecutionTask",
    "LogBus",
    "LogSubscription",
    "LocalExecutionBackend",
    "ModelingRunner",
    "RunRequest",
    "RunResult",
    "SshExecutionBackend",
    "make_frame",
    "parse_frame",
    "resolve_stage",
]

_LAZY = {
    "MSG": (".protocol", "MSG"),
    "make_frame": (".protocol", "make_frame"),
    "parse_frame": (".protocol", "parse_frame"),
    "STEP_SEQUENCE": (".runner", "STEP_SEQUENCE"),
    "CancelToken": (".runner", "CancelToken"),
    "ModelingRunner": (".runner", "ModelingRunner"),
    "RunRequest": (".runner", "RunRequest"),
    "RunResult": (".runner", "RunResult"),
    "resolve_stage": (".runner", "resolve_stage"),
    "ExecutionBackend": (".backend", "ExecutionBackend"),
    "ExecutionCallbacks": (".backend", "ExecutionCallbacks"),
    "ExecutionTask": (".backend", "ExecutionTask"),
    "LogBus": (".logbus", "LogBus"),
    "LogSubscription": (".logbus", "LogSubscription"),
    "SshExecutionBackend": (".ssh_backend", "SshExecutionBackend"),
    "LocalExecutionBackend": (".local_backend", "LocalExecutionBackend"),
}


def __getattr__(name: str):
    target = _LAZY.get(name)
    if not target:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    module_name, attr = target
    from importlib import import_module

    mod = import_module(module_name, __name__)
    value = getattr(mod, attr)
    globals()[name] = value
    return value
