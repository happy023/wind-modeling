"""建模机（执行节点）的领域模型。

**一切执行节点都是 Worker**，区别只在 backend：

- ``kind=ssh``   Hub 主动 SSH 拉取执行（走 ``engine.steps``），
                 不需要在建模机上装任何东西，代价是 Hub 必须能直连 + 持有凭据；
- ``kind=agent`` 用户在建模机上跑 ``wind-modeling-worker`` 脚本，反向 WebSocket
                 连到 Hub 出方向指令，代价极低（穿透 NAT/防火墙），是「用户自带虚拟机」的场景；
- ``kind=local`` Hub 本机调用离线工具包 ``modeling.ps1``（无 SSH），产物从工具包
                 ``dist\\`` 拷入任务结果目录；同一工具包不可并发。

三类节点共用同一份调度器、同一套排队规则与同一个 UI，版本能力（wc_versions）
也走同一套匹配逻辑。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, Optional, Sequence, Tuple

__all__ = [
    "WorkerKind",
    "WorkerStatus",
    "WorkerCapabilities",
    "Worker",
    "normalize_version",
    "normalize_version_request",
    "version_matches",
]

#: 用户「不限定版本」的各类写法（前端下拉框的中文文案也在这里归一）
_ANY_VERSION_ALIASES = frozenset({"", "any", "auto", "*", "自动", "不限", "默认", "default"})


def normalize_version(version: Optional[str]) -> str:
    """归一化版本号：去空格、转小写、剥掉 ``windchill`` / ``wc`` 前缀。

    ``" 11.0 "`` → ``"11.0"``；``"WC_11"`` → ``"11"``；``None`` → ``""``。
    """
    text = str(version or "").strip().lower()
    if text in _ANY_VERSION_ALIASES:
        return ""
    for prefix in ("windchill", "wc_", "wc", "wct"):
        if text.startswith(prefix):
            text = text[len(prefix):]
            break
    return text.strip(" _-")


def normalize_version_request(version: Optional[str]) -> Optional[str]:
    """把「用户选择的版本」归一化为可比对值；不限定时返回 ``None``。"""
    text = normalize_version(version)
    if text in _ANY_VERSION_ALIASES:
        return None
    return text


def _version_parts(version: str) -> tuple[str, ...]:
    return tuple(part for part in version.replace("-", ".").replace("_", ".").split(".") if part)


def _parts_match(capability: str, requested: str) -> bool:
    """按「主要号 + 次要号」比对。

    - 请求只给主要号（``12``）→ 匹配该整条版本线（``12.0`` / ``12.1``）；
    - 请求给到次要号（``12.1``）→ 必须精确到次要号，``12.0`` **不**匹配。

    Windchill 的 class 文件由完整版本决定，故不允许"就近"匹配。
    """
    have = _version_parts(capability)
    want = _version_parts(requested)
    if not have or not want:
        return False
    depth = min(len(want), len(have), 2)
    return have[:depth] == want[:depth]


def version_matches(capability: "str | Sequence[str] | None", requested: Optional[str]) -> bool:
    """节点能力是否满足用户选择的 Windchill 版本。

    - 请求为空 / ``any`` / ``自动`` → 任何能力都可接；
    - 能力里有 ``*`` → 该节点通吃所有版本；
    - 否则按 :func:`_parts_match` 比对。

    ``capability`` 既接受 ``("11.0", "12.0")`` 这样的序列，也接受 ``"11.0"`` 这样的单值。
    """
    want = normalize_version_request(requested)
    if want is None:
        return True
    if capability is None:
        return False
    if isinstance(capability, str):
        capability = [capability]
    for item in capability:
        have = normalize_version(item)
        if have in ("", "*", "any"):
            return True
        if have == want or _parts_match(have, want):
            return True
    return False


class WorkerKind(str, Enum):
    SSH = "ssh"
    AGENT = "agent"
    LOCAL = "local"

    def __str__(self) -> str:  # pragma: no cover
        return self.value


class WorkerStatus(str, Enum):
    ONLINE = "online"
    BUSY = "busy"
    OFFLINE = "offline"
    DISABLED = "disabled"
    CLEANING = "cleaning"  # 包前缀清理占用（与任务派发互斥）

    def __str__(self) -> str:  # pragma: no cover
        return self.value


@dataclass(frozen=True, slots=True)
class WorkerCapabilities:
    """节点能力声明。``wc_versions`` 是版本选择功能的核心字段。"""

    wc_versions: Tuple[str, ...] = ("*",)
    os: str = "linux"
    wt_home: str = ""
    concurrency: int = 1  # 仅 local 支持配置并发
    jdk_version: str = ""

    def supports(self, requested_version: Optional[str]) -> bool:
        return version_matches(self.wc_versions, requested_version)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "wc_versions": list(self.wc_versions),
            "os": self.os,
            "wt_home": self.wt_home,
            "concurrency": max(1, int(self.concurrency)),
            "jdk_version": self.jdk_version,
        }

    @classmethod
    def from_dict(cls, raw: Optional[Dict[str, Any]]) -> "WorkerCapabilities":
        data = raw or {}
        versions = data.get("wc_versions") or data.get("wc_version") or ("*",)
        if isinstance(versions, str):
            versions = [v.strip() for v in versions.split(",") if v.strip()]
        return cls(
            wc_versions=tuple(str(v).strip() for v in versions if str(v).strip()) or ("*",),
            os=str(data.get("os") or "linux").strip().lower() or "linux",
            wt_home=str(data.get("wt_home") or "").strip(),
            concurrency=max(1, int(data.get("concurrency") or 1)),
            jdk_version=str(data.get("jdk_version") or "").strip(),
        )


@dataclass(slots=True)
class Worker:
    """调度器视角的节点快照（由 DB 行装配，不直接持有 ORM 会话）。"""

    id: str
    kind: WorkerKind
    label: str
    status: WorkerStatus
    capabilities: WorkerCapabilities
    enabled: bool = True
    current_job_id: Optional[str] = None
    last_heartbeat: Optional[datetime] = None
    version: int = 1
    stats: Dict[str, Any] = field(default_factory=dict)
    secret_ref: str = ""
    created_at: Optional[datetime] = None

    @property
    def display_label(self) -> str:
        return (self.label or self.id).strip() or self.id

    @property
    def busy(self) -> bool:
        return self.current_job_id is not None

    @property
    def usable(self) -> bool:
        return self.enabled and self.status in (WorkerStatus.ONLINE, WorkerStatus.BUSY)

    def is_stale(self, timeout_seconds: float, now: Optional[datetime] = None) -> bool:
        """心跳是否已超时（Agent 掉线判定）。SSH / local 节点不依赖心跳。"""
        if self.kind in (WorkerKind.SSH, WorkerKind.LOCAL):
            return False
        if self.last_heartbeat is None:
            return True
        now = now or datetime.now(timezone.utc)
        last = self.last_heartbeat
        if last.tzinfo is None:
            last = last.replace(tzinfo=timezone.utc)
        return (now - last).total_seconds() > timeout_seconds

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind.value,
            "label": self.display_label,
            "status": self.status.value,
            "enabled": self.enabled,
            "capabilities": self.capabilities.to_dict(),
            "current_job_id": self.current_job_id,
            "last_heartbeat": (
                self.last_heartbeat.isoformat() if self.last_heartbeat else None
            ),
            "stats": dict(self.stats or {}),
        }