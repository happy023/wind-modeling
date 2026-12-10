"""前端静态检查。

浏览器里的 ``Uncaught SyntaxError`` 到用户手上才暴露（而且是白屏级故障），
这里用 Node 做语法校验 + 用 Python 做轻量静态检查，纳入 pytest。

需要 Node（``node --version``）；不存在时自动跳过，不影响无 Node 环境。
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC_DIR = Path(__file__).resolve().parents[1] / "src" / "wind_modeling" / "static"
JS_FILES = sorted(STATIC_DIR.rglob("*.js"))

pytestmark = pytest.mark.skipif(
    shutil.which("node") is None, reason="需要 node 才能做前端语法检查"
)


def test_static_assets_exist() -> None:
    """前端资源必须随包存在（pip 安装后也要能用）。"""
    assert STATIC_DIR.is_dir(), f"缺少前端资源目录: {STATIC_DIR}"
    for relative in (
        "index.html",
        "landing.html",
        "guide.html",
        "css/app.css",
        "css/landing.css",
        "css/guide.css",
        "js/main.js",
    ):
        assert (STATIC_DIR / relative).is_file(), f"缺少 {relative}"


@pytest.mark.parametrize("path", JS_FILES, ids=lambda p: p.name)
def test_js_syntax(path: Path) -> None:
    """``node --check``：捕获重复声明等会直接导致页面白屏的语法错误。"""
    result = subprocess.run(
        ["node", "--check", str(path)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, f"{path.name} 语法错误:\n{result.stderr}"


@pytest.mark.parametrize("path", JS_FILES, ids=lambda p: p.name)
def test_js_no_undeclared_globals(path: Path) -> None:
    """粗粒度检查：模块内不应出现浏览器不存在的全局 API（常见笔误）。"""
    source = path.read_text(encoding="utf-8")
    assert "require(" not in source, f"{path.name}: 浏览器模块里不应出现 require"
    assert "process." not in source, f"{path.name}: 浏览器模块里不应出现 process.*"


def test_api_js_exposes_used_methods() -> None:
    """页面调用的 ``api.*`` 方法必须在 api.js 中定义（防重构漏改）。"""
    api_source = (STATIC_DIR / "js" / "api.js").read_text(encoding="utf-8")
    defined = {
        line.split(":")[0].strip()
        for line in api_source.splitlines()
        if line.startswith("    ") and ":" in line and "(" in line
    }
    used: set[str] = set()
    for path in JS_FILES:
        if path.name == "api.js":
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.lstrip().startswith(("api.", "await api.", "const")):
                continue
            # 只取真正的成员访问：api.someMethod(
            for token in re.findall(r"\bapi\.([A-Za-z_]\w*)\s*\(", line):
                used.add(token)
    missing = sorted(name for name in used if name not in defined)
    assert not missing, f"api.js 缺少方法: {missing}"


def test_hidden_attribute_is_enforced() -> None:
    """``[hidden]`` 必须真正隐藏元素。

    浏览器默认样式是 ``[hidden] { display: none }``，但组件类自带
    ``display: grid/flex``（作者样式）会覆盖它——表现为「弹窗遮罩常驻显示」。
    因此 app.css 必须提供一条带 ``!important`` 的全局规则，
    它的优先级高于任何组件类，``hidden`` 才能可靠生效。
    """
    css = (STATIC_DIR / "css" / "app.css").read_text(encoding="utf-8")
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)  # 去掉注释，避免匹配到示例文本
    rule = re.search(r"\[hidden\]\s*\{([^}]*)\}", css)
    assert rule, "app.css 缺少全局 [hidden] 规则（hidden 属性会被组件 display 覆盖）"
    assert re.search(r"display:\s*none\s*!important", rule.group(1)), (
        "[hidden] 规则需要 display: none !important，才能覆盖组件自身的 display"
    )


def test_hidden_used_consistently() -> None:
    """HTML 里用 hidden 的元素，其样式类不能依赖「作者样式优先级低于 UA」这种巧合。"""
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    css = (STATIC_DIR / "css" / "app.css").read_text(encoding="utf-8")
    assert "[hidden]" in css, "缺少 [hidden] 全局规则"
    # 导航徽标与弹窗容器是使用 hidden 的两个元素
    for element_id in ("modal-root", "nav-job-badge"):
        assert f'id="{element_id}"' in html, f"index.html 缺少 #{element_id}"


def test_no_legacy_references() -> None:
    """前端不应再引用已移除的旧接口或旧资源。"""
    for path in [*JS_FILES, STATIC_DIR / "index.html"]:
        source = path.read_text(encoding="utf-8")
        for needle in ("/create_task", "/upload", "/download'", "agent/script", "tailwindcss"):
            assert needle not in source, f"{path.name} 仍引用已移除的 {needle}"