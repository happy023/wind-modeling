"""路由集合（全部挂在 ``/api/v1`` 前缀下）。"""

from __future__ import annotations

from . import agent, auth, jobs, system, users, workers, ws

__all__ = ["agent", "auth", "jobs", "system", "users", "workers", "ws"]
