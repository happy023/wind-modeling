"""``wind-modeling-worker`` 命令行：在你自己的建模机上跑，让平台把它当成执行节点。

为什么需要它
------------
平台的「Hub 直连」要求平台能 SSH 到建模机、并持有建模机密码。如果建模机在你的
内网 / 虚拟机 NAT 里，或者你不愿把密码交给平台，就用 Agent：

    建模机上的 Agent  --(反向 WebSocket，出方向)-->  平台

    · 建模机不需要开端口、不需要公网 IP（Agent 主动连出去）
    · SSH 用户名 / 密码 / WT_HOME 全部留在本机，平台看不到
    · 与直连节点共用同一套排队、版本路由、日志与结果下载

安装与使用
----------
::

    pip install "wind-modeling[agent]"

    wind-modeling-worker init \
        --hub ws://your-platform:8080/api/v1/agent/ws \
        --code WM-XXXX-XXXX-XXXX-XXXX \
        --name 我的WC11 \
        --wc-versions 11.0 \
        --wt-home /ptc/Windchill_11.0/Windchill \
        --ssh-host 127.0.0.1 --ssh-user root --ssh-password xxx

    wind-modeling-worker doctor    # 自检：依赖 / 配置 / SSH / Windchill 目录
    wind-modeling-worker start     # 前台常驻，Ctrl+C 退出

配置保存在 ``~/.wind-modeling-worker/config.json``（明文、仅本机可读）。
子命令：``init`` / ``start`` / ``status`` / ``doctor`` / ``show-config``。
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from pathlib import Path

logger = logging.getLogger("wm-agent")


def _frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def _ensure_deps() -> None:
    if _frozen():
        return
    missing = []
    for module, package in (("paramiko", "paramiko"), ("websockets", "websockets")):
        try:
            __import__(module)
        except ImportError:
            missing.append(package)
    if missing:
        print(
            "缺少依赖：" + ", ".join(missing) + "\n"
            "请执行：pip install " + " ".join(missing) + "\n"
            "或从平台下载 Agent 单文件（无需 Python）",
            file=sys.stderr,
        )
        raise SystemExit(2)


def _runtime_api():
    """取 Agent 运行时入口（配置读写 + 运行时类）。

    惰性导入：``--help`` / 依赖检查不需要加载 paramiko 与 websockets。
    """
    from .runtime import (
        AgentConfig,
        AgentRuntime,
        default_config_path,
        load_config,
        save_config,
    )

    return AgentConfig, AgentRuntime, default_config_path, load_config, save_config


def _setup_logging(verbose: bool = False) -> None:
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)-5s %(message)s",
        stream=sys.stdout,
    )


# ---------------------------------------------------------------- #
# 子命令
# ---------------------------------------------------------------- #
def cmd_init(args) -> int:
    _ensure_deps()
    AgentConfig, _Runtime, default_config_path, load_config, save_config = _runtime_api()

    path = Path(args.config) if args.config else default_config_path()
    config = load_config(path) if path.is_file() else AgentConfig()
    config.hub_url = args.hub or config.hub_url
    config.pending_code = args.code or config.pending_code
    config.name = args.name or config.name
    if args.wc_versions:
        config.wc_versions = args.wc_versions
    config.wt_home = args.wt_home or config.wt_home
    ssh = dict(config.ssh or {})
    for key, value in (
        ("host", args.ssh_host),
        ("user", args.ssh_user),
        ("password", args.ssh_password),
        ("port", args.ssh_port),
        ("os", args.ssh_os),
        ("timeout", args.ssh_timeout),
    ):
        if value is not None:
            ssh[key] = value
    config.ssh = ssh

    problems = config.validate()
    target = save_config(config, path)
    print(f"配置已保存：{target}")
    if problems:
        print("以下项尚未配置（可以稍后用 init 补齐）：")
        for item in problems:
            print(f"  - {item}")
    return 0


def cmd_status(args) -> int:
    AgentConfig, _Runtime, default_config_path, load_config, _ = _runtime_api()
    path = Path(args.config) if args.config else default_config_path()
    if not path.is_file():
        print(f"未找到配置文件：{path}（先执行 init）")
        return 1
    config = load_config(path)
    safe = config.to_dict()
    safe["ssh"] = {**safe.get("ssh", {}), "password": "***" if safe.get("ssh", {}).get("password") else ""}
    safe["worker_key"] = (safe.get("worker_key") or "")[:8] + "..." if safe.get("worker_key") else ""
    safe["pending_code"] = safe.get("pending_code") or ""
    print(f"配置文件：{path}")
    print(json.dumps(safe, ensure_ascii=False, indent=2))
    problems = config.validate()
    print("\n可用性检查：" + ("通过" if not problems else "存在问题"))
    for item in problems:
        print(f"  - {item}")
    return 0 if not problems else 1


def cmd_doctor(args) -> int:
    """自检：依赖 / 配置 / 本机 SSH / Windchill 目录。"""
    _ensure_deps()
    AgentConfig, _Runtime, default_config_path, load_config, _ = _runtime_api()
    path = Path(args.config) if args.config else default_config_path()
    config = load_config(path)

    print("[1] 依赖")
    for module, package in (("paramiko", "paramiko"), ("websockets", "websockets")):
        try:
            __import__(module)
            print(f"    OK  {package}")
        except ImportError:
            print(f"    缺失 {package}")
            return 1

    print("[2] 配置")
    problems = config.validate()
    print("    " + ("OK" if not problems else "; ".join(problems)))

    print(f"[3] Windchill 目录 {config.wt_home}")
    print("    OK（存在）" if Path(config.wt_home).exists() else "    不存在，请确认 wt_home")

    print("[4] SSH 连通性")
    ssh = config.ssh or {}
    try:
        import paramiko

        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client.connect(
            hostname=str(ssh.get("host") or ""),
            port=int(ssh.get("port") or 22),
            username=str(ssh.get("user") or ""),
            password=str(ssh.get("password") or "") or None,
            timeout=int(ssh.get("timeout") or 15),
        )
        _stdin, stdout, _stderr = client.exec_command("uname -s", timeout=10)
        banner = (stdout.read() or b"").decode("utf-8", "ignore").strip()
        client.close()
        print(f"    OK（远端: {banner or 'Windows / 无 uname'}）")
    except Exception as exc:
        print(f"    失败：{exc}")
    return 0


def cmd_start(args) -> int:
    _ensure_deps()
    _setup_logging(args.verbose)
    AgentConfig, AgentRuntime, default_config_path, load_config, _ = _runtime_api()

    path = Path(args.config) if args.config else default_config_path()
    config = load_config(path)
    problems = config.validate()
    if problems:
        print("配置不完整，无法启动：", file=sys.stderr)
        for item in problems:
            print(f"  - {item}", file=sys.stderr)
        return 1

    runtime = AgentRuntime(config, config_path=path)
    logger.info("Agent 启动：hub=%s name=%s", config.hub_url, config.name or "(未命名)")

    try:
        if args.once:
            asyncio.run(_run_once(runtime))
        else:
            asyncio.run(runtime.run())
    except KeyboardInterrupt:
        logger.info("已停止")
    return 0


async def _run_once(runtime) -> None:
    """只建立一次连接：用于验证接入是否成功。"""
    await runtime._session()  # noqa: SLF001 - 诊断用


def cmd_show_config(args) -> int:
    AgentConfig, _Runtime, default_config_path, load_config, _ = _runtime_api()
    path = Path(args.config) if args.config else default_config_path()
    config = load_config(path)
    print(json.dumps(config.to_dict(), ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    prog = Path(sys.executable).stem if _frozen() else "wind-modeling-worker"
    parser = argparse.ArgumentParser(
        prog=prog,
        description="Windchill 建模机 Agent：把自己的建模机接入拉模平台",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--config", default=None, help="配置文件路径（默认 ~/.wind-modeling-worker/config.json）")
    parser.add_argument("--verbose", action="store_true", help="输出调试日志")
    sub = parser.add_subparsers(dest="command")

    init = sub.add_parser("init", help="初始化 / 修改配置")
    init.add_argument("--hub", default=None, help="平台地址，例如 ws://127.0.0.1:8080/api/v1/agent/ws")
    init.add_argument("--code", default=None, help="注册码（首次接入用，一次性）")
    init.add_argument("--name", default=None, help="节点显示名")
    init.add_argument("--wc-versions", nargs="*", default=None, help="本机能提供的 WC 版本，例如 11.0 12.0")
    init.add_argument("--wt-home", default=None, help="本机 Windchill 安装目录")
    init.add_argument("--ssh-host", default=None)
    init.add_argument("--ssh-user", default=None)
    init.add_argument("--ssh-password", default=None)
    init.add_argument("--ssh-port", type=int, default=None)
    init.add_argument("--ssh-os", default=None, choices=[None, "linux", "windows"])
    init.add_argument("--ssh-timeout", type=int, default=None)
    init.set_defaults(func=cmd_init)

    start = sub.add_parser("start", help="前台运行 Agent（常驻）")
    start.add_argument("--once", action="store_true", help="只连一次就退出（诊断）")
    start.set_defaults(func=cmd_start)

    status = sub.add_parser("status", help="查看本地配置（密码打码）")
    status.set_defaults(func=cmd_status)

    doctor = sub.add_parser("doctor", help="自检：依赖 / 配置 / SSH / Windchill 目录")
    doctor.set_defaults(func=cmd_doctor)

    show = sub.add_parser("show-config", help="打印配置文件原始内容")
    show.set_defaults(func=cmd_show_config)
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 0
    return int(args.func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())