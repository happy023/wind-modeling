"""平台服务端入口：``wind-modeling-server``。"""

from __future__ import annotations

import argparse
import sys
from typing import Optional, Sequence

from ..settings import Settings, get_settings

__all__ = ["main", "build_parser"]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="wind-modeling-server",
        description="Windchill 拉模在线建模平台（多版本排队调度）",
    )
    parser.add_argument("--host", default=None, help="监听地址（默认 0.0.0.0）")
    parser.add_argument("--port", type=int, default=None, help="监听端口（默认 8080）")
    parser.add_argument("--root-path", default=None, help="反向代理子路径，如 /modeling")
    parser.add_argument("--data-dir", default=None, help="数据目录（默认 <仓库>/data）")
    parser.add_argument("--database-url", default=None, help="数据库 DSN（换库只改这个）")
    parser.add_argument("--servers", default=None, help="modeling.servers.yaml 路径")
    parser.add_argument("--reload", action="store_true", help="开发模式：改代码自动重启")
    parser.add_argument("--log-level", default=None, help="DEBUG / INFO / WARNING / ERROR")
    parser.add_argument(
        "--init-db", action="store_true", help="只建库/升级表结构后退出（部署第一步）"
    )
    parser.add_argument(
        "--sync-only", action="store_true", help="只从 modeling.servers.yaml 同步建模机清单"
    )
    return parser


def _overrides_from_args(args: argparse.Namespace) -> dict:
    overrides: dict = {}
    if args.host:
        overrides["host"] = args.host
    if args.port:
        overrides["port"] = args.port
    if args.root_path:
        overrides["root_path"] = args.root_path
    if args.data_dir:
        overrides["data_dir"] = args.data_dir
    if args.database_url:
        overrides["database_url"] = args.database_url
    if args.servers:
        overrides["servers_file"] = args.servers
    if args.log_level:
        overrides["log_level"] = args.log_level
    if args.reload:
        overrides["reload"] = True
    return overrides


def _settings_from_args(args: argparse.Namespace) -> Settings:
    overrides = _overrides_from_args(args)
    return Settings(**overrides) if overrides else get_settings()


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    settings = _settings_from_args(args)

    from ..api_app.app import create_app
    from ..services.logging_setup import setup_logging

    setup_logging(settings)

    if args.init_db:
        from ..db import create_database

        settings.ensure_dirs()
        db = create_database(settings.resolved_database_url)
        from ..settings import redact_dsn

        __import__("logging").getLogger("wind_modeling").info(
            "数据库已就绪: %s", redact_dsn(settings.resolved_database_url)
        )
        db.dispose()
        return 0

    if args.sync_only:
        from ..db import create_database
        from ..services import WorkerRegistry

        settings.ensure_dirs()
        db = create_database(settings.resolved_database_url)
        registry = WorkerRegistry(
            db, servers_file=str(settings.servers_file) if settings.servers_file else None
        )
        result = registry.sync_managed_servers(
            servers_file=str(settings.servers_file) if settings.servers_file else None
        )
        print(result)
        db.dispose()
        return 0 if result.get("ok") else 1

    import uvicorn

    app = create_app(settings)
    print(f"Windchill 拉模在线建模平台  →  http://{settings.host}:{settings.port}/")
    try:
        from ..worker_agent.bundle import available_binaries

        agent = available_binaries(settings.data_dir)
        win_ok = (agent.get("platforms") or {}).get("windows", {}).get("available")
        sdk_ok = (agent.get("sdk") or {}).get("available")
        if not win_ok or not sdk_ok:
            bits = []
            if not win_ok:
                bits.append("windows exe")
            if not sdk_ok:
                bits.append("wm-agent-src.zip")
            print(
                "提示: data/agent 缺少 "
                + "/".join(bits)
                + "，接入向导可能不可用。"
                " 请执行: python scripts/prepare_agent_bins.py"
            )
    except Exception:
        pass
    if args.reload:
        # reload 子进程走 get_settings()（env/.env）：把 CLI 覆盖经环境变量
        # 传下去，避免 --data-dir/--database-url/--servers 在开发模式被静默丢弃
        import os

        for key, value in _overrides_from_args(args).items():
            os.environ[f"WIND_MODELING_{key.upper()}"] = str(value)
        uvicorn.run(
            "wind_modeling.cli.server:_reload_app",
            host=settings.host,
            port=settings.port,
            root_path=settings.root_path or "",
            reload=True,
            factory=False,
        )
    else:
        uvicorn.run(app, host=settings.host, port=settings.port)
    return 0


def _reload_app():
    from ..api_app.app import create_app

    return create_app(get_settings())


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
