"""平台日志配置。

原则：**平台自身的运行日志**（启动、调度、异常）与**建模任务日志**（每个任务一行、
要落 ``job_logs`` 表并推前端）分开：

- 平台日志 → ``logging`` → 控制台 + ``data/logs/wind-modeling.log``；
- 任务日志 → ``engine.logs.log_sink`` → LogBus → 数据库 + WebSocket。

这两条链路都不再劫持 ``sys.stdout``。
"""

from __future__ import annotations

import logging
import logging.handlers
from typing import Optional

__all__ = ["setup_logging", "get_logger"]

_CONFIGURED = False
_FORMAT = "%(asctime)s %(levelname)-5s [%(name)s] %(message)s"


def setup_logging(settings, *, force: bool = False) -> logging.Logger:
    """配置根 logger（幂等；单元测试可 ``force=True`` 重配）。"""
    global _CONFIGURED
    root = logging.getLogger()
    if _CONFIGURED and not force:
        return root

    for handler in list(root.handlers):
        root.removeHandler(handler)

    level = getattr(logging, str(settings.log_level).upper(), logging.INFO)
    root.setLevel(level)

    if settings.log_to_stdout:
        stream = logging.StreamHandler()
        stream.setFormatter(logging.Formatter(_FORMAT))
        root.addHandler(stream)

    try:
        settings.ensure_dirs()
        file_handler = logging.handlers.RotatingFileHandler(
            settings.log_file, maxBytes=32 * 1024 * 1024, backupCount=5, encoding="utf-8"
        )
        file_handler.setFormatter(logging.Formatter(_FORMAT))
        root.addHandler(file_handler)
    except Exception:  # 只读磁盘等场景不该让服务起不来
        pass

    # paramiko 的调试日志非常吵
    logging.getLogger("paramiko").setLevel(logging.WARNING)
    _CONFIGURED = True
    return root


def get_logger(name: Optional[str] = None) -> logging.Logger:
    return logging.getLogger(name or "wind_modeling")