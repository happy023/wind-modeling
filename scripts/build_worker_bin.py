#!/usr/bin/env python3
"""把 Agent CLI 打成单文件，供建模机用户下载（无需本机 Python）。

用法（在仓库根目录）::

    pip install "pyinstaller>=6.0"
    python scripts/build_worker_bin.py

产物默认写入 ``data/agent/wm-worker-<platform>-amd64[.exe]``，
Hub 的「接入 Agent」下载会从该目录取文件。
"""

from __future__ import annotations

import argparse
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENTRY = ROOT / "scripts" / "wm_worker_entry.py"


def _target_name() -> str:
    system = platform.system().lower()
    machine = platform.machine().lower()
    arch = "amd64" if machine in ("x86_64", "amd64") else machine
    if system.startswith("win"):
        return f"wm-worker-windows-{arch}.exe"
    if system == "linux":
        return f"wm-worker-linux-{arch}"
    if system == "darwin":
        return f"wm-worker-macos-{arch}"
    return f"wm-worker-{system}-{arch}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="打包 wind-modeling Agent 单文件")
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=ROOT / "data" / "agent",
        help="输出目录（默认 data/agent）",
    )
    parser.add_argument("--name", default=None, help="输出文件名（默认按当前 OS 命名）")
    args = parser.parse_args(argv)

    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("请先安装: pip install \"pyinstaller>=6.0\"", file=sys.stderr)
        return 2

    if not ENTRY.is_file():
        print(f"找不到入口: {ENTRY}", file=sys.stderr)
        return 1

    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    work = ROOT / "build" / "worker-bin"
    dist = work / "dist"
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)

    final_name = args.name or _target_name()
    # PyInstaller --name 不要带 .exe
    pi_name = final_name.removesuffix(".exe")

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--onefile",
        "--console",
        "--clean",
        "--noconfirm",
        f"--name={pi_name}",
        f"--paths={ROOT / 'src'}",
        f"--distpath={dist}",
        f"--workpath={work / 'work'}",
        f"--specpath={work}",
        "--hidden-import=wind_modeling.worker_agent.cli",
        "--hidden-import=wind_modeling.worker_agent.runtime",
        "--hidden-import=wind_modeling.session",
        "--hidden-import=wind_modeling.execution.runner",
        "--hidden-import=wind_modeling.execution.protocol",
        "--hidden-import=wind_modeling.engine.steps",
        "--hidden-import=wind_modeling.engine.executor",
        "--hidden-import=wind_modeling.engine.platform",
        "--hidden-import=paramiko",
        "--hidden-import=websockets",
        "--collect-submodules=wind_modeling.engine",
        "--exclude-module=fastapi",
        "--exclude-module=uvicorn",
        "--exclude-module=starlette",
        "--exclude-module=sqlalchemy",
        "--exclude-module=alembic",
        "--exclude-module=wind_modeling.api_app",
        "--exclude-module=wind_modeling.db",
        "--exclude-module=wind_modeling.scheduler",
        "--exclude-module=wind_modeling.cli",
        "--exclude-module=wind_modeling.worker_agent.gateway",
        "--exclude-module=wind_modeling.execution.logbus",
        "--exclude-module=wind_modeling.execution.ssh_backend",
        "--exclude-module=boto3",
        "--exclude-module=botocore",
        "--exclude-module=numpy",
        "--exclude-module=PIL",
        "--exclude-module=cv2",
        "--exclude-module=torch",
        "--exclude-module=tensorflow",
        "--exclude-module=rich",
        "--exclude-module=IPython",
        "--exclude-module=matplotlib",
        "--exclude-module=pandas",
        str(ENTRY),
    ]
    print("运行:", " ".join(cmd))
    subprocess.check_call(cmd, cwd=ROOT)

    built = dist / (pi_name + (".exe" if sys.platform.startswith("win") else ""))
    if not built.is_file():
        # 某些环境下 name 已含后缀
        alt = dist / pi_name
        if alt.is_file():
            built = alt
        else:
            print(f"未找到产物: {built}", file=sys.stderr)
            return 1

    target = out_dir / final_name
    shutil.copy2(built, target)
    # 兼容短名
    if sys.platform.startswith("win"):
        shutil.copy2(target, out_dir / "wm-worker.exe")
    else:
        shutil.copy2(target, out_dir / "wm-worker")

    size_mb = target.stat().st_size / (1024 * 1024)
    print(f"OK → {target} ({size_mb:.1f} MB)")
    print("留在 Hub 的 data/agent/ 下即可。跨平台请用: python scripts/prepare_agent_bins.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
