"""Agent 侧不得依赖 Hub 专属模块，否则单文件打包会再次失败。"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "wind_modeling"

# Agent 运行时允许触及的包内模块（相对 wind_modeling.）
_ALLOWED_PREFIXES = (
    "worker_agent.cli",
    "worker_agent.runtime",
    "worker_agent.bundle",
    "worker_agent.__main__",
    "execution.protocol",
    "execution.runner",
    "execution.backend",  # runner 可能间接用到类型
    "session",
    "engine",
    "core",
    "services.uploads",
    "settings",
    "servers",
    "cli_config",
)

_FORBIDDEN_TOP = frozenset(
    {
        "fastapi",
        "uvicorn",
        "starlette",
        "sqlalchemy",
        "alembic",
    }
)

_FORBIDDEN_WM = frozenset(
    {
        "wind_modeling.db",
        "wind_modeling.api_app",
        "wind_modeling.scheduler",
        "wind_modeling.worker_agent.gateway",
        "wind_modeling.execution.logbus",
        "wind_modeling.execution.ssh_backend",
        "wind_modeling.cli.server",
    }
)

# 扫描这些入口及其同目录相关文件
_AGENT_FILES = [
    SRC / "worker_agent" / "cli.py",
    SRC / "worker_agent" / "runtime.py",
    SRC / "worker_agent" / "__main__.py",
    SRC / "execution" / "protocol.py",
    SRC / "execution" / "runner.py",
    SRC / "services" / "uploads.py",
    SRC / "session.py",
]


def _imports_of(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                found.append(node.module)
    return found


def _is_forbidden(mod: str) -> str | None:
    top = mod.split(".", 1)[0]
    if top in _FORBIDDEN_TOP:
        return top
    for bad in _FORBIDDEN_WM:
        if mod == bad or mod.startswith(bad + "."):
            return bad
    # 相对导入在 AST 里是不带包前缀的短名，下面单独处理
    return None


@pytest.mark.parametrize("path", _AGENT_FILES, ids=lambda p: p.name)
def test_agent_files_have_no_forbidden_imports(path: Path):
    assert path.is_file(), path
    for mod in _imports_of(path):
        # 包内相对：from ..db / from .gateway
        hit = _is_forbidden(mod)
        if hit:
            pytest.fail(f"{path.relative_to(ROOT)} 禁止依赖 {hit}（import {mod}）")
        # 相对导入：ast 给出 db / gateway / logbus 等短名
        if mod in {
            "db",
            "api_app",
            "scheduler",
            "gateway",
            "logbus",
            "ssh_backend",
            "fastapi",
            "sqlalchemy",
        }:
            # gateway 在 worker_agent 包内短名危险
            if path.name == "runtime.py" and mod == "gateway":
                pytest.fail(f"{path.name} 不可 import gateway")
            if mod in {"db", "api_app", "scheduler", "logbus", "ssh_backend", "fastapi", "sqlalchemy"}:
                pytest.fail(f"{path.relative_to(ROOT)} 禁止依赖 {mod}")


def test_runtime_import_does_not_load_hub_stack():
    """在干净子解释器里验证 import 边界。

    旧实现直接 purge 本进程的 ``sys.modules["wind_modeling.*"]``，会造成
    「双模块身份」：collection 期绑定的旧模块对象与 purge 后重新 import 的
    新对象并存，后续测试的 monkeypatch / 异常类匹配全部失效（14 个假失败）。
    改为子进程后本用例与其余测试完全隔离。
    """
    import os
    import subprocess

    forbidden = sorted(_FORBIDDEN_WM | _FORBIDDEN_TOP)
    script = (
        "import sys\n"
        "import wind_modeling.worker_agent.runtime  # noqa: F401\n"
        f"forbidden = {forbidden!r}\n"
        "loaded = [n for n in forbidden\n"
        "          if any(k == n or k.startswith(n + '.') for k in sys.modules)]\n"
        "assert not loaded, f'import runtime 后不应加载 Hub 栈: {loaded}'\n"
    )
    env = dict(os.environ)
    src_root = str(SRC.parent)
    env["PYTHONPATH"] = (
        src_root + os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else src_root
    )
    proc = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        env=env,
        timeout=120,
    )
    assert proc.returncode == 0, f"子进程 import 边界检查失败:\n{proc.stderr}"
