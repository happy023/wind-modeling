"""执行引擎：与 Windchill 虚拟机交互（SSH / SFTP / ant）。

模块::

    platform.py   平台差异（路径 / 提示符 / 解码 / windchill 管道）
    logs.py       log() / log_sink()
    executor.py   交互式 SSH 执行器
    steps.py      prepare / upload / generate / collect
    pipeline.py   一次性跑完四步
"""

from __future__ import annotations

from .executor import SmartWindchillExecutor
from .logs import detect_log_level, log, log_sink
from .pipeline import modeling, run_pipeline
from .steps import collect_files, generate_code, prepare_directories, upload_models

__all__ = [
    "SmartWindchillExecutor",
    "collect_files",
    "detect_log_level",
    "generate_code",
    "log",
    "log_sink",
    "modeling",
    "prepare_directories",
    "run_pipeline",
    "upload_models",
]
