"""离线 CLI 配置：``modeling.cli.yaml``（本地路径 / 默认机，不含密码）。"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

__all__ = ["CliConfig", "load_cli_config", "resolve_cli_config_path"]

_FILENAME = "modeling.cli.yaml"
_ENV = "WIND_MODELING_CLI"


@dataclass(frozen=True)
class CliConfig:
    server: Optional[str] = None
    local_root: str = "./model"
    local_base: str = "./dist"
    classes: tuple[str, ...] = ()
    path: Optional[Path] = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "server": self.server,
            "local_root": self.local_root,
            "local_base": self.local_base,
            "classes": list(self.classes),
            "path": str(self.path) if self.path else None,
        }


def resolve_cli_config_path(explicit: str | Path | None = None) -> Path | None:
    if explicit is not None:
        p = Path(explicit).expanduser()
        return p if p.is_file() else None
    env = (os.environ.get(_ENV) or "").strip()
    if env:
        p = Path(env).expanduser()
        return p if p.is_file() else None
    for candidate in (Path.cwd() / _FILENAME, _repo_root() / _FILENAME):
        if candidate.is_file():
            return candidate
    return None


def load_cli_config(explicit: str | Path | None = None) -> CliConfig:
    """文件缺失时返回默认路径（``./model`` / ``./dist``），不报错。"""
    path = resolve_cli_config_path(explicit)
    if path is None:
        return CliConfig()
    try:
        import yaml  # type: ignore
    except ImportError as exc:
        raise ImportError("读取 modeling.cli.yaml 需要 PyYAML：pip install pyyaml") from exc
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: 根节点必须是 mapping")
    classes = raw.get("classes") or ()
    if isinstance(classes, str):
        classes = [c.strip() for c in classes.split(",") if c.strip()]
    server = raw.get("server")
    if server is not None:
        server = str(server).strip() or None
    return CliConfig(
        server=server,
        local_root=str(raw.get("local_root") or "./model"),
        local_base=str(raw.get("local_base") or "./dist"),
        classes=tuple(str(c) for c in classes),
        path=path,
    )


def _repo_root() -> Path:
    here = Path(__file__).resolve()
    # .../src/wind_modeling/cli_config.py → 仓库根
    if here.parent.name == "wind_modeling" and here.parents[1].name == "src":
        return here.parents[2]
    return Path.cwd()
