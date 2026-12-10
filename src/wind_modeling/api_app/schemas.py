"""API 请求/响应模型。

只为「值得写文档与被校验」的字段建模型；服务层返回的 dict 若有额外字段，
这里统一 ``extra="allow"``，避免前端加字段就要改后端模型。
"""

from __future__ import annotations

import re
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

__all__ = [
    "CancelResult",
    "ContactIn",
    "ContactOut",
    "JobFileOut",
    "JobOut",
    "PairingCodeOut",
    "QueueViewOut",
    "StatsOut",
    "SystemInfoOut",
    "VersionOptionOut",
    "WorkerOut",
]


class _Base(BaseModel):
    model_config = ConfigDict(extra="allow")


class JobFileOut(_Base):
    role: str = ""
    rel_path: str = ""
    size: int = 0
    sha256: str = ""


class JobOut(_Base):
    id: str
    status: str
    step: str = "pending"
    requested_version: Optional[str] = None
    version_label: str = "自动"
    worker_id: Optional[str] = None
    worker_label: str = ""
    label: str = ""
    submitted_by: str = ""
    model_classes: list[str] = Field(default_factory=list)
    file_count: int = 0
    input_bytes: int = 0
    source_encoding: str = "utf-8"
    log_count: int = 0
    error: Optional[str] = None
    cleanup_warning: Optional[str] = None
    attempt: int = 0
    created_at: Optional[str] = None
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    duration_seconds: Optional[float] = None
    files: list[JobFileOut] = Field(default_factory=list)
    events: list[dict] = Field(default_factory=list)
    status_label: str = ""
    step_label: str = ""


class QueueViewOut(_Base):
    job_id: str
    position: int = 0
    ahead: int = 0
    waiting: int = 0
    estimated_wait_seconds: Optional[int] = None
    reason: str = ""


class WorkerOut(_Base):
    id: str
    kind: str
    kind_label: str = ""
    label: str = ""
    status: str
    enabled: bool = True
    capabilities: dict = Field(default_factory=dict)
    current_job_id: Optional[str] = None
    last_heartbeat: Optional[str] = None
    stats: dict = Field(default_factory=dict)
    source_key: str = ""
    note: str = ""


class VersionOptionOut(_Base):
    version: str
    workers: int = 0
    labels: list[str] = Field(default_factory=list)


class PairingCodeOut(_Base):
    code: str
    label: str = ""
    allowed_versions: list[str] = Field(default_factory=list)
    expires_at: Optional[str] = None
    uses: int = 0
    max_uses: int = 1
    revoked: bool = False


class SystemInfoOut(_Base):
    version: str
    data_dir: str
    database: str
    servers_file: Optional[str] = None
    scheduler: dict = Field(default_factory=dict)
    limits: dict = Field(default_factory=dict)
    retention_days: int = 0


class ContactOut(_Base):
    contact_email: str = ""
    gitee_url: str = ""


class ContactIn(_Base):
    contact_email: str = ""
    gitee_url: str = ""

    @field_validator("gitee_url")
    @classmethod
    def _gitee_url_protocol(cls, value: str) -> str:
        """只允许 http/https：杜绝 javascript: 等伪协议存储型 XSS。"""
        text = (value or "").strip()
        if text and not re.match(r"^https?://", text, re.IGNORECASE):
            raise ValueError("gitee_url 仅支持 http/https 链接")
        return text


class CleanupPrefixesOut(_Base):
    prefixes: list[str] = Field(default_factory=list)


class CleanupPrefixesIn(_Base):
    prefixes: list[str] = Field(default_factory=list)


class StatsOut(_Base):
    scheduler: dict = Field(default_factory=dict)
    jobs: dict = Field(default_factory=dict)
    workers: dict = Field(default_factory=dict)
    worker_list: list[dict] = Field(default_factory=list)
    queue_depth: int = 0
    active: int = 0
    by_version: dict = Field(default_factory=dict)
    dropped_logs: int = 0
    retention: dict = Field(default_factory=dict)
    health: dict = Field(default_factory=dict)


class CancelResult(_Base):
    id: str
    status: str
    cancel_requested: bool = False
    extra: dict[str, Any] = Field(default_factory=dict)