"""进程内滑动窗口限流（登录/注册防撞库、防邀请码在线爆破）。

适用边界：默认单进程部署（与调度器/写锁同一假设）。多进程/多实例部署
需要把计数挪到共享存储（Redis/DB），本模块接口保持不变即可替换。
"""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

__all__ = ["RateLimiter"]


class RateLimiter:
    """滑动窗口：``window_seconds`` 内同一 key 最多 ``limit`` 次。"""

    def __init__(self, limit: int, window_seconds: float) -> None:
        self._limit = max(1, int(limit))
        self._window = float(window_seconds)
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            if len(self._hits) > 10000:
                self._sweep(now)
            dq = self._hits[key]
            while dq and now - dq[0] > self._window:
                dq.popleft()
            if len(dq) >= self._limit:
                return False
            dq.append(now)
            return True

    def reset(self, key: str) -> None:
        """成功登录后清零该 key 的失败计数。"""
        with self._lock:
            self._hits.pop(key, None)

    def _sweep(self, now: float) -> None:
        stale = [
            key
            for key, dq in self._hits.items()
            if not dq or now - dq[-1] > self._window
        ]
        for key in stale:
            del self._hits[key]
