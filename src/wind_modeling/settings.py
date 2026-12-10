"""平台级配置（服务端）。

与既有配置的分工：
- ``modeling.servers.yaml``：**建模机清单**（凭据、wt_home、版本），见 ``servers.py``；
- ``wind_modeling.settings``：**平台自身配置**（数据目录、数据库、服务端口、调度参数）。

全部支持环境变量覆盖（前缀 ``WIND_MODELING_``），也可用 ``.env`` 文件：

    WIND_MODELING_DATABASE_URL=postgresql+psycopg://user:pw@host/wind_modeling
    WIND_MODELING_DATA_DIR=D:/wind-modeling-data
    WIND_MODELING_PORT=9000
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Optional

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

__all__ = ["Settings", "get_settings", "package_dir", "repo_root", "redact_dsn"]

_ENV_PREFIX = "WIND_MODELING_"


def redact_dsn(url: str) -> str:
    """DSN 脱敏：去掉 userinfo（账号:密码），仅留 scheme/host/port/库名。

    用于公开接口（/system/info）与日志输出——凭据绝不出现在这两处。
    """
    if not url:
        return url
    from urllib.parse import urlsplit, urlunsplit

    try:
        parts = urlsplit(url)
    except ValueError:
        return "***"
    if not (parts.username or parts.password):
        return url
    netloc = parts.hostname or ""
    if parts.port:
        netloc = f"{netloc}:{parts.port}"
    return urlunsplit((parts.scheme, f"***@{netloc}", parts.path, "", ""))


def repo_root() -> Path:
    """仓库根目录（向上找 ``pyproject.toml``），保证路径不随 cwd 漂移。"""
    here = Path(__file__).resolve()
    for parent in here.parents:
        if (parent / "pyproject.toml").is_file():
            return parent
    # 安装态（非仓库内）：src/wind_modeling/settings.py → 上两级
    return here.parents[2] if len(here.parents) > 2 else Path.cwd()


def _default_data_dir() -> Path:
    return repo_root() / "data"


def package_dir() -> Path:
    """包安装目录。前端资源随包分发，``pip install`` 之后依然可用。"""
    return Path(__file__).resolve().parent


def _default_static_dir() -> Path:
    return package_dir() / "static"


def _default_servers_file() -> Optional[Path]:
    for candidate in (repo_root() / "modeling.servers.yaml", Path.cwd() / "modeling.servers.yaml"):
        if candidate.is_file():
            return candidate
    return None


class Settings(BaseSettings):
    """平台配置。字段名即环境变量名（``WIND_MODELING_<大写字段名>``）。"""

    model_config = SettingsConfigDict(
        env_prefix=_ENV_PREFIX,
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ---- 存储 -------------------------------------------------------
    data_dir: Path = Field(default_factory=_default_data_dir, description="数据根目录")
    database_url: str = Field(default="", description="留空则按 data_dir 推导 sqlite 路径")

    # ---- 服务 -------------------------------------------------------
    host: str = Field(default="0.0.0.0")
    port: int = Field(default=8080)
    root_path: str = Field(default="", description="反向代理子路径前缀，如 /modeling")
    reload: bool = Field(default=False)

    # ---- 建模机清单 -------------------------------------------------
    servers_file: Optional[Path] = Field(
        default_factory=_default_servers_file,
        description="modeling.servers.yaml 路径；留空表示仅使用 Agent 节点",
    )

    # ---- 调度 -------------------------------------------------------
    scheduler_tick_seconds: float = Field(default=1.0)
    heartbeat_timeout_seconds: float = Field(default=30.0)
    heartbeat_interval_seconds: float = Field(default=10.0)
    job_timeout_seconds: float = Field(default=7200.0, description="单任务最长执行时间")
    job_max_attempts: int = Field(default=0, description="失联等可重试故障的最大重排次数；0 = 不限")
    stale_queued_seconds: float = Field(default=1800.0, description="排队过久告警阈值")

    # ---- 上传 / 产物 -------------------------------------------------
    max_upload_files: int = Field(default=50)
    max_upload_bytes: int = Field(default=32 * 1024 * 1024, description="单文件上限")
    max_job_bytes: int = Field(default=64 * 1024 * 1024, description="单任务上传总量上限")
    result_retention_days: int = Field(default=7, description="上传件与结果保留天数，0 表示不清理")
    allow_directory_upload: bool = Field(default=True)

    # ---- 日志 -------------------------------------------------------
    log_level: str = Field(default="INFO")
    log_to_stdout: bool = Field(default=True)

    # ---- 鉴权 -------------------------------------------------------
    #: 逗号分隔 ``user:pass``，启动时不存在则创建为 admin
    bootstrap_admin: str = Field(default="", description="WIND_MODELING_BOOTSTRAP_ADMIN")
    session_ttl_hours: int = Field(default=168, description="Session 有效期（小时）")
    session_cookie_secure: bool = Field(
        default=False, description="生产 HTTPS 下设 true（Cookie Secure）"
    )

    # ---- UI ---------------------------------------------------------
    #: 前端静态资源目录（默认随包分发；自定义可指向独立部署的前端目录）
    static_dir: Path = Field(default_factory=_default_static_dir)

    @field_validator("data_dir", "static_dir", mode="before")
    @classmethod
    def _expand(cls, value):
        if value in (None, ""):
            return value
        return Path(str(value)).expanduser()

    @field_validator("servers_file", mode="before")
    @classmethod
    def _expand_optional(cls, value):
        if value in (None, ""):
            return None
        return Path(str(value)).expanduser()

    @field_validator("root_path")
    @classmethod
    def _normalize_root_path(cls, value: str) -> str:
        text = (value or "").strip().rstrip("/")
        if text and not text.startswith("/"):
            text = "/" + text
        return text

    @field_validator("database_url")
    @classmethod
    def _strip_url(cls, value: str) -> str:
        return (value or "").strip()

    # ---- 派生路径 ---------------------------------------------------
    @property
    def resolved_database_url(self) -> str:
        """实际使用的 DSN：显式配置优先，否则落到 ``data_dir`` 下的 sqlite。"""
        if self.database_url:
            return self.database_url
        db_path = (self.data_dir / "wind_modeling.db").as_posix()
        return f"sqlite+pysqlite:///{db_path}"

    @property
    def uploads_dir(self) -> Path:
        """上传件根目录：``data/uploads/<job_id>/``（旧 ``../model`` 不再使用）。"""
        return self.data_dir / "uploads"

    @property
    def results_dir(self) -> Path:
        """建模结果根目录：``data/results/<job_id>/``（旧 ``../dist`` 不再使用）。"""
        return self.data_dir / "results"

    @property
    def log_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def agent_bin_dir(self) -> Path:
        """预置的 Agent 单文件目录（``data/agent/wm-worker-*.exe``）。"""
        return self.data_dir / "agent"

    @property
    def log_file(self) -> Path:
        return self.log_dir / "wind-modeling.log"

    def ensure_dirs(self) -> None:
        for path in (
            self.data_dir,
            self.uploads_dir,
            self.results_dir,
            self.log_dir,
            self.agent_bin_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)

    def job_upload_dir(self, job_id: str) -> Path:
        return self.uploads_dir / job_id

    def job_result_dir(self, job_id: str) -> Path:
        return self.results_dir / job_id

    def public_dict(self) -> dict:
        """给前端 /api/v1/system/info 用（不含任何凭据，DSN 已脱敏）。"""
        return {
            "data_dir": str(self.data_dir),
            "database": redact_dsn(self.database_url) or f"sqlite:{self.data_dir / 'wind_modeling.db'}",
            "servers_file": str(self.servers_file) if self.servers_file else None,
            "scheduler": {
                "tick_seconds": self.scheduler_tick_seconds,
                "heartbeat_timeout_seconds": self.heartbeat_timeout_seconds,
                "job_timeout_seconds": self.job_timeout_seconds,
                "job_max_attempts": self.job_max_attempts,
            },
            "limits": {
                "max_upload_files": self.max_upload_files,
                "max_upload_bytes": self.max_upload_bytes,
                "max_job_bytes": self.max_job_bytes,
                "allow_directory_upload": self.allow_directory_upload,
            },
            "retention_days": self.result_retention_days,
        }


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()