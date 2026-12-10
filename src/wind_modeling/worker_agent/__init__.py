"""Agent 接入：网关（Hub 侧）与运行时（Agent 侧）。

- ``gateway``  ：Hub 侧（依赖 FastAPI）。配对、心跳、派发、文件流。
- ``runtime`` / ``cli`` ：Agent 侧。连 Hub、收任务、跑流水线；可单独打成单文件。

包级不急导入 ``gateway``，避免 Agent 单文件被拉进 FastAPI。
"""

from __future__ import annotations

__all__ = ["AgentGateway", "AgentSession"]


def __getattr__(name: str):
    if name in ("AgentGateway", "AgentSession"):
        from .gateway import AgentGateway, AgentSession

        return AgentGateway if name == "AgentGateway" else AgentSession
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
