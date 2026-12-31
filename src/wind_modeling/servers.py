"""多建模机配置：固定几台建模服务器，与业务项目 / wc profile 无关。

配置文件：``modeling.servers.yaml``（示例见仓库根 ``modeling.servers.example.yaml``）。
查找顺序：
1. 环境变量 ``WIND_MODELING_SERVERS``（绝对或相对路径）
2. 当前工作目录 ``modeling.servers.yaml``
3. 仓库根（开发可编辑安装时）``modeling.servers.yaml``
4. ``~/.wind-modeling/servers.yaml``

本模块是**建模机清单的单一事实源**：平台启动时把它同步进 ``workers`` 表
（``kind=ssh`` / ``kind=local`` 的托管节点），Web 端的「版本选择 / 排队 / 监控」都基于它。
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .session import ModelingSession

_ENV_PATH = "WIND_MODELING_SERVERS"
_FILENAME = "modeling.servers.yaml"
_HOME_REL = Path(".wind-modeling") / "servers.yaml"

#: 从 wt_home / toolkit_root 里推断版本：Windchill_11.0 → 11.0；toolkit-11 → 11
_WT_HOME_VERSION_RE = re.compile(r"windchill[_-]?v?(\d+(?:\.\d+)*)", re.IGNORECASE)
_TOOLKIT_VERSION_RE = re.compile(
    r"windchill-model-toolkit[_-]?v?(\d+(?:\.\d+)*)", re.IGNORECASE
)

_MANAGED_KINDS = frozenset({"ssh", "local"})


def _infer_wc_versions(path_hint: str, declared: Any) -> tuple[str, ...]:
    """版本声明优先；未声明时从 wt_home / toolkit 路径推断；推断不出则通配 ``*``。"""
    if declared:
        if isinstance(declared, str):
            items = [part.strip() for part in declared.split(",")]
        else:
            items = [str(part).strip() for part in declared]
        items = [part for part in items if part and part != "*"]
        if items:
            return tuple(items)
    text = str(path_hint or "")
    match = _WT_HOME_VERSION_RE.search(text) or _TOOLKIT_VERSION_RE.search(text)
    if match:
        return (match.group(1),)
    return ("*",)


def _read_jdk_version_from_release(home: Path) -> str:
    release = home / "release"
    if not release.is_file():
        return ""
    try:
        match = re.search(r'JAVA_VERSION\s*=\s*"([^"]+)"', release.read_text(errors="replace"))
    except OSError:
        return ""
    return match.group(1).strip() if match else ""


def _probe_jdk_version(home: Path) -> str:
    binary = home / "bin" / ("java.exe" if os.name == "nt" else "java")
    if not binary.is_file():
        return ""
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        proc = subprocess.run(
            [str(binary), "-version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3,
            creationflags=creationflags,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    match = re.search(r'version "([^"]+)"', (proc.stderr or "") + (proc.stdout or ""))
    return match.group(1).strip() if match else ""


def detect_jdk_version(java_home: str = "", toolkit_root: str = "") -> str:
    """读取本机 JDK 版本字符串（如 ``1.8.0_462`` / ``11.0.25``），探测失败返回空串。

    优先 java_home，其次工具包内捆绑的 jdk1.8 / jdk，最后 JAVA_HOME 环境变量。
    先读 release 文件，没有再执行 ``java -version``。
    """
    candidates: list[Path] = []
    if java_home:
        candidates.append(Path(os.path.expandvars(java_home)).expanduser())
    if toolkit_root:
        root = Path(os.path.expandvars(toolkit_root)).expanduser()
        candidates.extend([root / "jdk1.8", root / "jdk"])
    env_home = os.environ.get("JAVA_HOME", "").strip()
    if env_home and not java_home:
        candidates.append(Path(env_home))
    for home in candidates:
        version = _read_jdk_version_from_release(home) or _probe_jdk_version(home)
        if version:
            return version
    return ""


@dataclass(frozen=True, slots=True)
class ModelingServer:
    id: str
    host: str
    user: str
    password: str
    wt_home: str
    label: str = ""
    kind: str = "ssh"  # ssh | local
    java_home: str = ""
    toolkit_root: str = ""  # local：离线工具包根目录
    port: int = 22
    timeout: int = 60
    os: str = ""  # linux / windows / 空=自动探测
    wc_versions: tuple[str, ...] = ("*",)  # 该机能产出哪些 Windchill 版本的 class
    concurrency: int = 1  # Windchill 不支持并发，默认 1
    enabled: bool = True
    jdk_version: str = ""  # JDK 版本（local 自动探测，ssh 可在 yaml 声明）

    def display_label(self) -> str:
        label = (self.label or self.id).strip() or self.id
        if self.is_local and self.label:
            match = re.fullmatch(r"云端\s*(?:WC|Windchill)\s*(\d+(?:\.\d+)*)\s*(?:离线建模机|建模工具包)", label, re.I)
            if match:
                return f"云端 Windchill {match[1]} 建模工具包"
        return label

    @property
    def is_local(self) -> bool:
        return self.kind == "local"

    def to_public_dict(self) -> dict[str, Any]:
        """列表/API 用：密码打码。"""
        return {
            "id": self.id,
            "kind": self.kind,
            "label": self.display_label(),
            "host": self.host,
            "user": self.user,
            "password": "***" if self.password else "",
            "port": self.port,
            "wt_home": self.wt_home,
            "toolkit_root": self.toolkit_root,
            "os": self.os or ("windows" if self.is_local else "auto"),
            "timeout": self.timeout,
            "wc_versions": list(self.wc_versions),
            "concurrency": self.concurrency,
            "jdk_version": self.jdk_version,
            "enabled": self.enabled,
        }

    def to_session(
        self,
        *,
        model_classes: list[str],
        local_root: str,
        local_base: str,
        encoding: str = "utf-8",
    ) -> ModelingSession:
        return ModelingSession(
            hostname=self.host or "localhost",
            username=self.user or "local",
            password=self.password,
            wt_home=self.wt_home,
            port=self.port,
            timeout=self.timeout,
            local_root=local_root,
            local_base=local_base,
            model_classes=list(model_classes),
            platform=(self.os.strip() or None),
            encoding=encoding or "utf-8",
        )


@dataclass
class ServersFile:
    path: Path
    default: str | None
    servers: dict[str, ModelingServer] = field(default_factory=dict)

    def get(self, server_id: str | None = None) -> ModelingServer:
        sid = (server_id or self.default or "").strip()
        if not sid:
            if len(self.servers) == 1:
                return next(iter(self.servers.values()))
            raise KeyError(
                "未指定建模机 id，且无 default；请传 server_id 或在配置中设置 default"
            )
        if sid not in self.servers:
            known = ", ".join(sorted(self.servers)) or "(空)"
            raise KeyError(f"未知建模机 id: {sid!r}；可选: {known}")
        return self.servers[sid]

    def list_public(self) -> list[dict[str, Any]]:
        out = [s.to_public_dict() for s in self.servers.values()]
        out.sort(key=lambda x: x["id"])
        return out


def _repo_root_candidates() -> list[Path]:
    """可编辑安装时 ``src/wind_modeling/servers.py`` → 仓库根。"""
    here = Path(__file__).resolve()
    # .../wind-modeling/src/wind_modeling/servers.py
    if here.parent.name == "wind_modeling" and here.parents[1].name == "src":
        return [here.parents[2]]
    return []


def resolve_servers_config_path(explicit: str | Path | None = None) -> Path | None:
    if explicit is not None:
        p = Path(explicit).expanduser()
        return p if p.is_file() else None
    env = (os.environ.get(_ENV_PATH) or "").strip()
    if env:
        p = Path(env).expanduser()
        if p.is_file():
            return p
        return None
    candidates: list[Path] = [
        Path.cwd() / _FILENAME,
        *(_root / _FILENAME for _root in _repo_root_candidates()),
        Path.home() / _HOME_REL,
    ]
    for c in candidates:
        if c.is_file():
            return c
    return None


def _load_yaml(path: Path) -> dict[str, Any]:
    try:
        import yaml  # type: ignore
    except ImportError as exc:
        raise ImportError(
            "读取建模机配置需要 PyYAML：pip install pyyaml"
        ) from exc
    raw = path.read_text(encoding="utf-8")
    data = yaml.safe_load(raw)
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ValueError(f"配置根须为 mapping: {path}")
    return data


def _parse_server(sid: str, raw: dict[str, Any], base: Path) -> ModelingServer:
    kind = str(raw.get("kind") or "ssh").strip().lower() or "ssh"
    if kind not in _MANAGED_KINDS:
        raise ValueError(f"servers.{sid}.kind 须为 ssh 或 local，收到: {kind!r}")

    label = str(raw.get("label") or sid).strip()
    timeout = int(raw.get("timeout") or 60)
    declared_versions = raw.get("wc_versions", raw.get("wc_version"))
    declared_jdk = str(raw.get("jdk_version") or "").strip()
    enabled = bool(raw.get("enabled", True))
    concurrency = max(1, int(raw.get("concurrency") or 1))

    if kind == "local":
        toolkit_root = str(raw.get("toolkit_root") or "").strip()
        if not toolkit_root:
            raise ValueError(f"servers.{sid}（kind=local）缺少字段: toolkit_root")
        toolkit_path = (base / Path(os.path.expandvars(toolkit_root)).expanduser()).resolve()
        java = os.path.expandvars(str(raw.get("java_home") or "").strip())
        resolved_java_home = str((base / Path(java).expanduser()).resolve()) if java else ""
        wt_home = str(raw.get("wt_home") or "").strip() or str(toolkit_path / "windchill")
        os_name = str(raw.get("os") or "windows").strip().lower() or "windows"
        version_hint = f"{toolkit_root} {wt_home}"
        return ModelingServer(
            id=sid,
            kind=kind,
            label=label,
            host="",
            user="",
            password="",
            wt_home=wt_home,
            toolkit_root=str(toolkit_path),
            java_home=resolved_java_home,
            port=0,
            timeout=timeout,
            os=os_name,
            wc_versions=_infer_wc_versions(version_hint, declared_versions),
            concurrency=concurrency,
            enabled=enabled,
            jdk_version=declared_jdk or detect_jdk_version(resolved_java_home, str(toolkit_path)),
        )

    host = str(raw.get("host") or "").strip()
    user = str(raw.get("user") or "").strip()
    # 密码必须是字符串：YAML 会把未加引号的 00123/no/true 解析成数字/布尔，
    # str()/or 静默强转会让密码失真（认证反复失败甚至变空口令），直接报错提示加引号
    raw_password = raw.get("password", "")
    if raw_password is None:
        raw_password = ""
    if not isinstance(raw_password, str):
        raise ValueError(
            f"servers.{sid} 的 password 必须是字符串：请给 YAML 中的数字/布尔样式密码加引号"
        )
    password = raw_password
    wt_home = str(raw.get("wt_home") or "").strip()
    missing = [k for k, v in (("host", host), ("user", user), ("wt_home", wt_home)) if not v]
    if missing:
        raise ValueError(f"servers.{sid} 缺少字段: {', '.join(missing)}")
    port = int(raw.get("port") or 22)
    os_name = str(raw.get("os") or "").strip().lower()
    return ModelingServer(
        id=sid,
        kind=kind,
        label=label,
        host=host,
        user=user,
        password=password,
        wt_home=wt_home,
        toolkit_root="",
        port=port,
        timeout=timeout,
        os=os_name,
        wc_versions=_infer_wc_versions(wt_home, declared_versions),
        concurrency=concurrency,
        enabled=enabled,
        jdk_version=declared_jdk,
    )


def load_servers(path: str | Path | None = None) -> ServersFile:
    resolved = resolve_servers_config_path(path)
    if resolved is None:
        hint = (
            f"未找到 {_FILENAME}。请复制 modeling.servers.example.yaml，"
            f"或设置环境变量 {_ENV_PATH}"
        )
        raise FileNotFoundError(hint)
    data = _load_yaml(resolved)
    raw_servers = data.get("servers") or {}
    if not isinstance(raw_servers, dict):
        raise ValueError(f"{resolved}: servers 须为 mapping")
    servers: dict[str, ModelingServer] = {}
    for sid, body in raw_servers.items():
        if not isinstance(body, dict):
            raise ValueError(f"{resolved}: servers.{sid} 须为 mapping")
        servers[str(sid)] = _parse_server(str(sid), body, resolved.parent)
    default = data.get("default")
    default_s = str(default).strip() if default else None
    if default_s and default_s not in servers and servers:
        raise ValueError(f"{resolved}: default={default_s!r} 不在 servers 中")
    return ServersFile(path=resolved, default=default_s, servers=servers)


def list_modeling_servers(
    path: str | Path | None = None,
) -> dict[str, Any]:
    """供 UI / CLI：列出建模机（密码打码）。"""
    try:
        cfg = load_servers(path)
    except FileNotFoundError as exc:
        return {
            "ok": False,
            "error": str(exc),
            "config_path": None,
            "default": None,
            "servers": [],
        }
    except (ValueError, ImportError) as exc:
        return {
            "ok": False,
            "error": str(exc),
            "config_path": str(path) if path else None,
            "default": None,
            "servers": [],
        }
    return {
        "ok": True,
        "error": None,
        "config_path": str(cfg.path),
        "default": cfg.default,
        "servers": cfg.list_public(),
    }


def build_session_from_config(
    server_id: str | None,
    *,
    model_classes: list[str],
    local_root: str | Path,
    local_base: str | Path,
    config_path: str | Path | None = None,
    encoding: str | None = None,
) -> tuple[ModelingServer, ModelingSession]:
    cfg = load_servers(config_path)
    server = cfg.get(server_id)
    resolved = encoding
    if not resolved:
        from .core.encoding import EncodingError, detect_java_dir

        try:
            resolved = detect_java_dir(local_root)
        except EncodingError:
            resolved = "utf-8"
    session = server.to_session(
        model_classes=model_classes,
        local_root=str(local_root),
        local_base=str(local_base),
        encoding=resolved or "utf-8",
    )
    return server, session
