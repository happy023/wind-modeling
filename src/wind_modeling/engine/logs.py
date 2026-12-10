"""引擎日志：统一 ``log()`` + 任务级日志采集接缝 ``log_sink()``。

独立成模块的原因是**两个职责不同**：

1. ``log()``：引擎自己的输出（stderr + 级别标签）。独立脚本与库调用方的既有行为
   完全依赖它——**函数签名与输出格式不可随意更改**；
2. ``log_sink()``：平台编排层（``execution/runner.py``）注入的任务级日志通道。

并发安全的关键：sink 存在 ``ContextVar`` 里，每个任务线程各有一份，互不干扰。
（旧实现在 ``modeling_server.py`` 里劫持 ``sys.stdout``，并发下必然串台。）
"""

from __future__ import annotations

import sys
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Callable, Iterator, Optional

__all__ = [
    "log",
    "log_sink",
    "detect_log_level",
    "normalize_log_level",
]

# 纯 ASCII 级别标签：GBK/UTF-8 控制台、网页都安全，不用 emoji
_LEVEL_TAGS = {
    "success": "[OK]",
    "error": "[ERR]",
    "warning": "[WARN]",
    "info": "[INFO]",
}
_LEVEL_ALIASES = {
    "ok": "success",
    "done": "success",
    "succ": "success",
    "err": "error",
    "fail": "error",
    "failed": "error",
    "warn": "warning",
}
# 仅 TTY 着色；非 TTY / 重定向保持纯文本，避免污染日志文件与管道
_LEVEL_ANSI = {
    "success": "\033[1;32m",  # bold green
    "error": "\033[1;31m",    # bold red
    "warning": "\033[1;33m",  # bold yellow
    "info": "\033[0;36m",     # cyan
}
_ANSI_RESET = "\033[0m"

_ERROR_HINTS = (
    "失败", "错误", "异常", "出错", "未能",
    "failed", "error", "exception", "traceback", "build failed",
)
_SUCCESS_HINTS = ("成功", "完成", "已完成", "success", "done")
_WARN_HINTS = ("警告", "warning", "warn")

#: 任务级日志采集通道。None = 不采集（独立脚本 / CLI 的默认行为，完全不变）。
_LOG_SINK: ContextVar[Optional[Callable[[str, str], None]]] = ContextVar(
    "wind_modeling_log_sink", default=None
)


def normalize_log_level(level: Optional[str]) -> str:
    key = (level or "info").strip().lower()
    key = _LEVEL_ALIASES.get(key, key)
    return key if key in _LEVEL_TAGS else "info"


def detect_log_level(text: str) -> str:
    """从标签或关键词推断级别（前端/落盘用；正文可无 ANSI）。"""
    raw = (text or "").strip()
    if not raw:
        return "info"
    for level, tag in _LEVEL_TAGS.items():
        if raw.startswith(tag):
            return level
    lower = raw.lower()
    for hint in _ERROR_HINTS:
        if hint in raw or hint in lower:
            return "error"
    for hint in _SUCCESS_HINTS:
        if hint in raw or hint in lower:
            return "success"
    for hint in _WARN_HINTS:
        if hint in raw or hint in lower:
            return "warning"
    return "info"


def _stream_isatty(stream) -> bool:
    try:
        return bool(stream.isatty())
    except Exception:
        return False


def _safe_write(stream, text: str) -> None:
    """写入流；编码失败时用 UTF-8 replace，兼容 GBK 控制台。"""
    try:
        stream.write(text)
        stream.flush()
    except Exception:
        try:
            data = text.encode("utf-8", errors="replace")
            buf = getattr(stream, "buffer", None)
            if buf is not None:
                buf.write(data)
                buf.flush()
            else:
                sys.stderr.buffer.write(data)
                sys.stderr.buffer.flush()
        except Exception:
            pass


def log(msg: str, level: str = "info") -> None:
    """统一日志：ASCII 级别标签 + 可选 ANSI（仅 TTY）。

    - 走 stderr，避免污染 CLI JSON stdout
    - 不用 emoji，避免 GBK Windows 控制台炸编码
    - 与 Linux/Windows 远程交互无关的本地展示层，正文保持原样

    若当前上下文注入了 ``log_sink``，额外日 ``(level, 正文)`` 转交出去；
    sink 收到的是**不带级别标签的干净正文**。
    """
    lvl = normalize_log_level(level)
    tag = _LEVEL_TAGS[lvl]
    plain = f"{tag} {msg}"
    stream = sys.stderr
    if _stream_isatty(stream):
        colored = f"{_LEVEL_ANSI[lvl]}{plain}{_ANSI_RESET}\n"
        _safe_write(stream, colored)
    else:
        _safe_write(stream, plain + "\n")

    sink = _LOG_SINK.get()
    if sink is not None:
        try:
            sink(lvl, str(msg))
        except Exception:  # 日志采集失败绝不能影响建模主流程
            pass


@contextmanager
def log_sink(sink: Optional[Callable[[str, str], None]]) -> Iterator[Callable[[str, str], None]]:
    """在当前上下文（线程 / 协程）内日日志转交给 ``sink(level, message)``。

    典型用法——在 worker 线程里跑流水线，顺带日日志推给 WebSocket::

        def run_job():
            with log_sink(push_to_websocket):
                prepare(session); upload(session); generate(session); collect(session)
    """
    token = _LOG_SINK.set(sink)
    try:
        yield sink
    finally:
        _LOG_SINK.reset(token)