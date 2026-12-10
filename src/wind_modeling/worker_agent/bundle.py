"""Agent 单文件分发：定位预置二进制、源码自编译包、zip 引导包。

管理员用 ``python scripts/prepare_agent_bins.py`` 生成后放到 ``data/agent/``，
Hub 即可给建模机用户下载；也可下载源码包在 Mac/Linux 上自行 PyInstaller。
"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from typing import Any, Optional

# platform key → (文件名候选列表，zip 内二进制名，启动脚本名，脚本内容工厂)
_PLATFORMS: dict[str, tuple[list[str], str, str]] = {
    "windows": (
        ["wm-worker-windows-amd64.exe", "wm-worker.exe"],
        "wm-worker.exe",
        "start.bat",
    ),
    "linux": (
        ["wm-worker-linux-amd64", "wm-worker"],
        "wm-worker",
        "start.sh",
    ),
}

AGENT_SDK_NAME = "wm-agent-src.zip"

_SDK_BUILD_MD = """# 自行编译 Agent 单文件

适用于 Mac / Linux / Windows（需本机 Python 3.10+）。

```bash
pip install "pyinstaller>=6.0" "paramiko>=2.12" "websockets>=12" "PyYAML>=6" "pydantic>=2.7" "pydantic-settings>=2.3"
# 若解压包内含 src/：
set PYTHONPATH=src          # Windows
export PYTHONPATH=src       # macOS / Linux
python scripts/build_worker_bin.py --out-dir .
```

产物：`wm-worker-windows-amd64.exe` / `wm-worker-linux-amd64` / `wm-worker-macos-amd64`

把二进制放到建模机后，可用平台下载的 `start-wm-agent.bat/.sh`（或本包 `config.example.json`）启动：

```bash
./wm-worker-linux-amd64 --config config.json start
# macOS:
./wm-worker-macos-arm64 --config config.json start
```

注意：PyInstaller **不能**交叉编译，必须在目标系统上执行本脚本。
"""


def agent_bin_dir(data_dir: Path) -> Path:
    return Path(data_dir) / "agent"


def resolve_binary(data_dir: Path, platform: str) -> Optional[Path]:
    key = (platform or "").strip().lower()
    spec = _PLATFORMS.get(key)
    if not spec:
        return None
    root = agent_bin_dir(data_dir)
    for name in spec[0]:
        path = root / name
        if path.is_file() and path.stat().st_size > 0:
            return path
    return None


def resolve_sdk_zip(data_dir: Path) -> Optional[Path]:
    path = agent_bin_dir(data_dir) / AGENT_SDK_NAME
    if path.is_file() and path.stat().st_size > 0:
        return path
    return None


def available_binaries(data_dir: Path) -> dict[str, Any]:
    out: dict[str, Any] = {"dir": str(agent_bin_dir(data_dir)), "platforms": {}}
    for key, (candidates, _inner, _script) in _PLATFORMS.items():
        found = resolve_binary(data_dir, key)
        out["platforms"][key] = {
            "available": found is not None,
            "path": str(found) if found else None,
            "candidates": candidates,
        }
    sdk = resolve_sdk_zip(data_dir)
    out["sdk"] = {
        "available": sdk is not None,
        "path": str(sdk) if sdk else None,
        "name": AGENT_SDK_NAME,
    }
    return out


def _repo_root_from_package() -> Optional[Path]:
    """源码检出：.../src/wind_modeling/bundle.py → 仓库根；site-packages 则返回 None。"""
    here = Path(__file__).resolve()
    # .../src/wind_modeling/worker_agent/bundle.py
    candidate = here.parents[3]
    if (candidate / "scripts" / "build_worker_bin.py").is_file() and (
        candidate / "src" / "wind_modeling"
    ).is_dir():
        return candidate
    return None


def build_agent_sdk_zip(
    *,
    repo_root: Optional[Path] = None,
    config: Optional[dict] = None,
) -> bytes:
    """打出自编译包：scripts + 精简 src + BUILD.md（+ 可选 config.json）。"""
    root = repo_root or _repo_root_from_package()
    if root is None:
        raise FileNotFoundError(
            "无法定位仓库根目录（需含 scripts/build_worker_bin.py 与 src/wind_modeling）。"
            "请在源码树执行 python scripts/prepare_agent_bins.py"
        )
    buf = io.BytesIO()
    skip_dirs = {
        "__pycache__",
        ".git",
        "api_app",
        "db",
        "scheduler",
        "static",
        "cli",
    }
    skip_files = {"gateway.py", "logbus.py", "ssh_backend.py"}

    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("BUILD.md", _SDK_BUILD_MD)
        for rel in (
            "scripts/build_worker_bin.py",
            "scripts/wm_worker_entry.py",
            "pyproject.toml",
        ):
            path = root / rel
            if path.is_file():
                zf.write(path, arcname=rel)

        src_root = root / "src" / "wind_modeling"
        for path in src_root.rglob("*"):
            if not path.is_file():
                continue
            parts = set(path.relative_to(src_root).parts)
            if parts & skip_dirs:
                continue
            if path.name in skip_files:
                continue
            if path.suffix == ".pyc":
                continue
            arc = Path("src") / "wind_modeling" / path.relative_to(src_root)
            zf.write(path, arcname=arc.as_posix())

        if config:
            zf.writestr(
                "config.json",
                json.dumps(config, ensure_ascii=False, indent=2) + "\n",
            )
            zf.writestr(
                "config.example.json",
                json.dumps(config, ensure_ascii=False, indent=2) + "\n",
            )
    return buf.getvalue()


def write_agent_sdk_zip(data_dir: Path, *, repo_root: Optional[Path] = None) -> Path:
    """写入 ``data/agent/wm-agent-src.zip``，供 Hub 下载。"""
    target = agent_bin_dir(data_dir) / AGENT_SDK_NAME
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(build_agent_sdk_zip(repo_root=repo_root))
    return target


def sdk_zip_with_config(data_dir: Path, config: dict) -> bytes:
    """自编译包 + config：优先现场打包，否则往已缓存的 sdk zip 里注入 config。"""
    try:
        return build_agent_sdk_zip(config=config)
    except FileNotFoundError:
        cached = resolve_sdk_zip(data_dir)
        if cached is None:
            raise
        buf = io.BytesIO()
        with zipfile.ZipFile(cached, "r") as src, zipfile.ZipFile(
            buf, "w", compression=zipfile.ZIP_DEFLATED
        ) as dst:
            for info in src.infolist():
                if info.filename in ("config.json", "config.example.json"):
                    continue
                dst.writestr(info, src.read(info.filename))
            payload = json.dumps(config, ensure_ascii=False, indent=2) + "\n"
            dst.writestr("config.json", payload)
            dst.writestr("config.example.json", payload)
        return buf.getvalue()


def _start_script(platform: str, binary_name: str) -> str:
    if platform == "windows":
        return (
            "@echo off\r\n"
            "cd /d \"%~dp0\"\r\n"
            f"\"%~dp0{binary_name}\" --config \"%~dp0config.json\" start\r\n"
            "if errorlevel 1 pause\r\n"
        )
    return (
        "#!/bin/sh\n"
        "cd \"$(dirname \"$0\")\" || exit 1\n"
        f"chmod +x ./\"{binary_name}\" 2>/dev/null\n"
        f"./\"{binary_name}\" --config ./config.json start\n"
    )


def build_bundle_zip(
    *,
    data_dir: Path,
    platform: str,
    config: dict,
) -> tuple[bytes, str]:
    """返回 (zip bytes, 下载文件名)。"""
    key = (platform or "").strip().lower()
    if key not in _PLATFORMS:
        raise ValueError(f"不支持的平台: {platform}（可选 windows / linux）")
    binary = resolve_binary(data_dir, key)
    if binary is None:
        raise FileNotFoundError(
            f"未找到 {key} 版 Agent 二进制。请在 Hub 主机执行："
            f"python scripts/build_worker_bin.py，产物放到 {agent_bin_dir(data_dir)}/"
        )
    _candidates, inner_name, script_name = _PLATFORMS[key]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("config.json", json.dumps(config, ensure_ascii=False, indent=2) + "\n")
        zf.writestr(script_name, _start_script(key, inner_name))
        zf.write(binary, arcname=inner_name)
        if key == "linux":
            # zipfile 默认权限过严；用外部属性标可执行
            info = zf.getinfo(inner_name)
            info.external_attr = 0o755 << 16
            info = zf.getinfo(script_name)
            info.external_attr = 0o755 << 16
    name = f"wm-agent-{key}.zip"
    return buf.getvalue(), name


def normalize_agent_config(payload: dict) -> dict:
    """把 UI/API 字段收成 AgentConfig.to_dict() 形状。"""
    ssh_in = payload.get("ssh") if isinstance(payload.get("ssh"), dict) else {}
    versions = payload.get("wc_versions") or ["*"]
    if isinstance(versions, str):
        versions = [s for s in versions.replace(",", " ").split() if s]
    port = ssh_in.get("port", payload.get("ssh_port", 22))
    try:
        port = int(port or 22)
    except (TypeError, ValueError):
        port = 22
    return {
        "hub_url": str(payload.get("hub_url") or "").strip(),
        "pending_code": str(payload.get("pending_code") or payload.get("code") or "").strip(),
        "worker_key": "",
        "name": str(payload.get("name") or "").strip(),
        "wc_versions": list(versions) or ["*"],
        "wt_home": str(payload.get("wt_home") or "").strip(),
        "ssh": {
            "host": str(ssh_in.get("host") or payload.get("ssh_host") or "127.0.0.1").strip(),
            "user": str(ssh_in.get("user") or payload.get("ssh_user") or "root").strip(),
            "password": str(ssh_in.get("password") or payload.get("ssh_password") or ""),
            "port": port,
            "os": str(ssh_in.get("os") or payload.get("ssh_os") or "") or None,
            "timeout": int(ssh_in.get("timeout") or payload.get("ssh_timeout") or 15),
        },
        "work_dir": "",
        "keep_history_days": 3,
        "max_result_bytes": 32 * 1024 * 1024,
    }
