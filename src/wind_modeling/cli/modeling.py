"""离线建模 CLI：``wind-modeling``。

配置来源（后者覆盖前者）：
``modeling.cli.yaml`` → 命令行 ``--server/--root/--out/--class``。
凭据只读 ``modeling.servers.yaml``。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional, Sequence

from ..cli_config import load_cli_config
from ..servers import build_session_from_config, list_modeling_servers
from ..services.class_parser import extract_model_classes
from ..session import ModelingSession, collect, generate, prepare, run_pipeline, upload

__all__ = ["main", "build_parser"]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="wind-modeling",
        description="Windchill 远程建模 CLI（prepare / upload / generate / collect / run）",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    def add_servers(p: argparse.ArgumentParser) -> None:
        p.add_argument("--servers", default=None, help="modeling.servers.yaml 路径")
        p.add_argument("--cli-config", default=None, help="modeling.cli.yaml 路径")

    list_p = sub.add_parser("list", help="列出建模机")
    add_servers(list_p)

    def add_common(p: argparse.ArgumentParser) -> None:
        add_servers(p)
        p.add_argument("--server", "-s", default=None, help="建模机 id（覆盖 cli 配置）")
        p.add_argument(
            "--class",
            dest="classes",
            action="append",
            default=[],
            help="模型类全名，可多次",
        )
        p.add_argument("--root", default=None, help="本地源码目录（覆盖 cli 配置）")
        p.add_argument("--out", default=None, help="本地结果目录（覆盖 cli 配置）")

    for name, help_text in (
        ("prepare", "准备远程目录（清理并重建）"),
        ("upload", "上传模型源码"),
        ("generate", "执行 ant 生成代码/SQL"),
        ("collect", "回收集成结果"),
        ("run", "完整流程 prepare→upload→generate→collect"),
    ):
        p = sub.add_parser(name, help=help_text)
        add_common(p)

    return parser


def _resolve_classes(explicit: list[str], root: Path, from_config: tuple[str, ...]) -> list[str]:
    if explicit:
        return list(explicit)
    if from_config:
        return list(from_config)
    classes, _warnings = extract_model_classes(root)
    if not classes:
        raise SystemExit(f"未指定 --class，且在 {root} 下未解析到可建模的 Java 类（需含 package）")
    return classes


def _session_from_args(args: argparse.Namespace) -> ModelingSession:
    cfg = load_cli_config(getattr(args, "cli_config", None))
    root = Path(args.root or cfg.local_root)
    out = Path(args.out or cfg.local_base)
    server_id = args.server if args.server is not None else cfg.server
    classes = _resolve_classes(args.classes, root, cfg.classes)
    _server, session = build_session_from_config(
        server_id,
        model_classes=classes,
        local_root=root,
        local_base=out,
        config_path=args.servers,
    )
    return session


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)

    if args.cmd == "list":
        try:
            items = list_modeling_servers(args.servers)
        except FileNotFoundError as exc:
            print(f"未找到 modeling.servers.yaml: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return 0

    try:
        session = _session_from_args(args)
    except Exception as exc:
        print(f"配置错误: {exc}", file=sys.stderr)
        return 1

    runners = {
        "prepare": prepare,
        "upload": upload,
        "generate": generate,
        "collect": collect,
        "run": run_pipeline,
    }
    result = runners[args.cmd](session)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
