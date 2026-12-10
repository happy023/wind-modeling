"""库入口：可注入会话的建模门面（``windchill-cli`` 等外部工具依赖这一层）。

::

    from wind_modeling import ModelingSession, run_pipeline

一次任务 = 一个 :class:`ModelingSession`（连接 + 路径 + 类清单）。
所有步骤必须通过 session 注入配置，不再读取全局默认密码文件。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

from .engine import pipeline
from .engine import steps as engine_steps

__all__ = [
    "ModelingSession",
    "prepare",
    "upload",
    "generate",
    "collect",
    "cleanup",
    "cleanup_packages",
    "run_pipeline",
]


@dataclass
class ModelingSession:
    """一次建模任务的连接与路径配置。"""

    hostname: str
    username: str
    password: str
    wt_home: str
    port: int = 22
    timeout: int = 60
    local_base: str = "./dist"
    local_root: str = "./model"
    model_classes: list[str] = field(default_factory=list)
    platform: Optional[str] = None  # 'linux'/'windows'；None = 连接后自动探测
    encoding: str = "utf-8"  # 源码编码：utf-8 / gbk
    cleanup_prefixes: list[str] = field(default_factory=list)
    known_hosts: str = ""  # TOFU 主机密钥文件；空 = 兼容旧行为（AutoAddPolicy）

    def ssh_config(self) -> dict:
        return {
            "hostname": self.hostname,
            "username": self.username,
            "password": self.password,
            "port": self.port,
            "timeout": self.timeout,
            "platform": self.platform,
            "known_hosts": self.known_hosts,
        }

    def modeling_config(self) -> dict:
        return {
            "wt_home": self.wt_home,
            "local_base": self.local_base,
            "local_root": self.local_root,
            "encoding": self.encoding or "utf-8",
            "cleanup_prefixes": list(self.cleanup_prefixes or []),
        }

    def _kwargs(self) -> dict:
        return {
            "model_classes": list(self.model_classes),
            "ssh_config": self.ssh_config(),
            "modeling_config": self.modeling_config(),
        }


def _result(ok: bool, error: Optional[str], step: str) -> dict[str, Any]:
    out: dict[str, Any] = {"ok": ok, "step": step}
    if error:
        out["error"] = error
    return out


def prepare(session: ModelingSession) -> dict[str, Any]:
    ok, err = engine_steps.prepare_directories(**session._kwargs())
    return _result(ok, err, "prepare")


def upload(session: ModelingSession) -> dict[str, Any]:
    ok, err = engine_steps.upload_models(**session._kwargs())
    return _result(ok, err, "upload")


def generate(session: ModelingSession) -> dict[str, Any]:
    ok, err = engine_steps.generate_code(**session._kwargs())
    return _result(ok, err, "generate")


def collect(session: ModelingSession) -> dict[str, Any]:
    ok, err = engine_steps.collect_files(**session._kwargs())
    return _result(ok, err, "collect")


def cleanup(session: ModelingSession) -> dict[str, Any]:
    ok, err = engine_steps.cleanup_remote(**session._kwargs())
    return _result(ok, err, "cleanup")


def cleanup_packages(session: ModelingSession) -> dict[str, Any]:
    ok, err = engine_steps.cleanup_package_dirs(**session._kwargs())
    return _result(ok, err, "cleanup_packages")


def run_pipeline(session: ModelingSession) -> dict[str, Any]:
    ok, err = pipeline.modeling(**session._kwargs())
    out = _result(ok, err, "pipeline")
    out["classes"] = list(session.model_classes)
    return out
