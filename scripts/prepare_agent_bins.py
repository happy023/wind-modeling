#!/usr/bin/env python3
"""部署前准备 Agent 单文件到 ``data/agent/``。

- 本机：调用 ``build_worker_bin.py``（Windows → .exe，Linux → 无后缀）
- Linux 包：有 Docker 时用 ``docker/Dockerfile.agent`` 交叉构建

用法::

    python scripts/prepare_agent_bins.py
    python scripts/prepare_agent_bins.py --linux-docker-only
    python scripts/prepare_agent_bins.py --require windows,linux
"""

from __future__ import annotations

import argparse
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = ROOT / "docker" / "Dockerfile.agent"
BUILD_SCRIPT = ROOT / "scripts" / "build_worker_bin.py"
DEFAULT_OUT = ROOT / "data" / "agent"
IMAGE = "wind-modeling-agent-builder"


def _run(cmd: list[str], **kwargs) -> None:
    print("+", " ".join(str(c) for c in cmd), flush=True)
    subprocess.check_call(cmd, **kwargs)


def build_native(out_dir: Path) -> Path:
    _run([sys.executable, str(BUILD_SCRIPT), "--out-dir", str(out_dir)], cwd=ROOT)
    system = platform.system().lower()
    if system.startswith("win"):
        return out_dir / "wm-worker-windows-amd64.exe"
    if system == "linux":
        return out_dir / "wm-worker-linux-amd64"
    return out_dir / f"wm-worker-{system}-amd64"


def build_linux_docker(out_dir: Path) -> Path:
    if shutil.which("docker") is None:
        raise RuntimeError("未找到 docker。安装 Docker 后可交叉打 Linux Agent。")
    if not DOCKERFILE.is_file():
        raise RuntimeError(f"缺少 {DOCKERFILE}")
    out_dir.mkdir(parents=True, exist_ok=True)
    _run(
        ["docker", "build", "-f", str(DOCKERFILE), "-t", IMAGE, str(ROOT)],
        cwd=ROOT,
    )
    _run(
        ["docker", "run", "--rm", "-v", f"{out_dir.resolve()}:/out", IMAGE],
        cwd=ROOT,
    )
    target = out_dir / "wm-worker-linux-amd64"
    short = out_dir / "wm-worker"
    if not target.is_file() and short.is_file():
        shutil.copy2(short, target)
    if not target.is_file():
        raise RuntimeError(f"Docker 构建未产出 {target}")
    return target


def _print_status(out_dir: Path) -> dict:
    data_dir = out_dir.parent if out_dir.name == "agent" else out_dir
    sys.path.insert(0, str(ROOT / "src"))
    from wind_modeling.worker_agent.bundle import available_binaries

    status = available_binaries(data_dir)
    print("\n=== data/agent 状态 ===")
    for key, meta in (status.get("platforms") or {}).items():
        flag = "OK" if meta.get("available") else "MISSING"
        print(f"  {key:8} {flag:7} {meta.get('path') or ''}")
    return status


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="准备 Hub 用的 Agent 单文件")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT)
    parser.add_argument(
        "--no-linux-docker",
        action="store_true",
        help="跳过 Docker Linux 构建",
    )
    parser.add_argument(
        "--linux-docker-only",
        action="store_true",
        help="只打 Linux（需 Docker）",
    )
    parser.add_argument(
        "--require",
        default="",
        help="逗号分隔：windows,linux —— 缺失则退出码 1",
    )
    args = parser.parse_args(argv)
    out_dir: Path = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    do_native = not args.linux_docker_only
    do_linux = not args.no_linux_docker or args.linux_docker_only
    errors: list[str] = []

    if do_native:
        try:
            print(f"native OK: {build_native(out_dir)}")
        except Exception as exc:
            errors.append(f"native: {exc}")
            print(f"native FAILED: {exc}", file=sys.stderr)

    if do_linux:
        on_linux = platform.system().lower() == "linux"
        if on_linux and do_native and not args.linux_docker_only:
            print("skip docker linux: already built on Linux host")
        else:
            try:
                print(f"linux-docker OK: {build_linux_docker(out_dir)}")
            except Exception as exc:
                errors.append(f"linux-docker: {exc}")
                print(f"linux-docker FAILED: {exc}", file=sys.stderr)

    # 自编译源码包（Mac / 无预置二进制时用）
    try:
        sys.path.insert(0, str(ROOT / "src"))
        from wind_modeling.worker_agent.bundle import write_agent_sdk_zip

        data_dir = out_dir.parent if out_dir.name == "agent" else out_dir
        sdk = write_agent_sdk_zip(data_dir, repo_root=ROOT)
        print(f"sdk OK: {sdk}")
    except Exception as exc:
        errors.append(f"sdk: {exc}")
        print(f"sdk FAILED: {exc}", file=sys.stderr)

    status = _print_status(out_dir)
    plats = status.get("platforms") or {}
    required = {s.strip().lower() for s in args.require.split(",") if s.strip()}
    missing = [n for n in required if not plats.get(n, {}).get("available")]
    if missing:
        print(f"缺少必需平台: {', '.join(missing)}", file=sys.stderr)
        return 1
    if errors and not any(plats.get(p, {}).get("available") for p in ("windows", "linux")):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
