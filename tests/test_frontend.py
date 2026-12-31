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
        "css/app.css",
        "css/landing.css",
        "js/main.js",
        "js/i18n-messages.js",
        "js/boot.js",
    ):
        assert (STATIC_DIR / relative).is_file(), f"缺少 {relative}"


@pytest.mark.parametrize("html_name", ["index.html", "landing.html"])
def test_shell_translates_before_modules_and_first_paint(html_name: str) -> None:
    """静态壳层必须在模块加载前同步翻译，并在翻译前隐藏内容，避免英文界面闪现中文。"""
    html = (STATIC_DIR / html_name).read_text(encoding="utf-8")
    messages_at = html.find('<script src="/static/js/i18n-messages.js"></script>')
    boot_at = html.find('<script src="/static/js/boot.js"></script>')
    shell_at = html.find("WM_BOOT.applyShell()")
    module_at = html.find('<script type="module"')
    assert 0 <= messages_at < boot_at < shell_at < module_at, (
        f"{html_name} 首屏脚本顺序错误：文案字典 → boot.js → applyShell → module"
    )
    css_name = "app.css" if html_name == "index.html" else "landing.css"
    css = (STATIC_DIR / "css" / css_name).read_text(encoding="utf-8")
    assert "wm-shell-pending" in css, f"{css_name} 缺少首屏翻译前的隐藏规则"


def test_static_shell_keys_exist_in_both_locales() -> None:
    """HTML 中使用的 data-i18n* 键必须在 zh / en 字典中都存在。"""
    script = r"""
const fs = require('fs');
const path = require('path');
const { pathToFileURL } = require('url');
const dir = process.argv[1];
const html = ['index.html', 'landing.html']
  .map((name) => fs.readFileSync(path.join(dir, name), 'utf8'))
  .join('\n');
const keys = new Set();
for (const m of html.matchAll(/data-i18n(?:-[a-z]+)?="([^"]+)"/g)) keys.add(m[1]);
(async () => {
  await import(pathToFileURL(path.join(dir, 'js', 'i18n-messages.js')).href);
  const dict = globalThis.WM_STRINGS || {};
  const missing = [];
  for (const loc of ['zh', 'en']) {
    for (const key of keys) {
      if (!dict[loc] || !dict[loc][key]) missing.push(`${loc}:${key}`);
    }
  }
  if (missing.length) {
    console.error(missing.join('\n'));
    process.exit(1);
  }
})();
"""
    result = subprocess.run(
        ["node", "-e", script, str(STATIC_DIR)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr or result.stdout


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


def test_platform_messages_translate_in_english() -> None:
    """英文界面应翻译已知平台消息，并保留编译器原文和中文界面原文。"""
    script = r"""
const store = { 'wm.locale': 'en' };
Object.defineProperty(globalThis, 'localStorage', { value: { getItem: (k) => store[k] ?? null, setItem: (k, v) => { store[k] = String(v); } } });
Object.defineProperty(globalThis, 'navigator', { value: { language: 'en-US' } });
globalThis.document = { documentElement: {}, dispatchEvent() {} };
globalThis.window = { matchMedia: () => ({ matches: false, addEventListener() {}, addListener() {} }) };
globalThis.CustomEvent = class CustomEvent { constructor() {} };
const { platformMessage } = await import(process.argv[1]);
const { workerDisplayName } = await import(new URL('./prefs.js', process.argv[1]));
if (workerDisplayName('云端 Windchill 12.1 建模工具包') !== 'Cloud Windchill 12.1 Modeling Toolkit') process.exit(3);
if (workerDisplayName('自定义建模机') !== '自定义建模机') process.exit(4);
const cases = [
  ['文件就位，进入排队', 'Files ready. Job queued.'],
  ['已接收 2 个文件，识别到 1 个模型类（源码编码 gbk），等待空闲建模机',
   'Files received: 2. Model classes found: 1. Source encoding: gbk. Waiting for an available worker.'],
  ['已派发给建模机「云端 Windchill 11.0 离线建模机」（版本 自动）',
   'Dispatched to Cloud Windchill 11.0 Modeling Toolkit (version: Auto)'],
  ['校验本机工具包: /opt/wc11-offline', 'Checking local toolkit: /opt/wc11-offline'],
  ['待建模 1 个类: ExampleItem.java', 'Classes to model (1): ExampleItem.java'],
  ['运行离线建模 …', 'Running offline modeling…'],
  ['等待空闲建模机', 'Waiting for an available worker'],
  ['当前状态：排队中', 'Current status: Queued'],
  ['执行端失联 → 重新排队', 'Worker disconnected → Requeued'],
  ['建模失败: 离线建模失败（退出码 1）', 'Modeling failed: Offline modeling failed (exit code 1)'],
  ['=== 远程类文件清理开始 ===', '=== Starting Remote class file cleanup ==='],
  ['准备目录失败: rm -f a.java', 'Prepare directories failed: rm -f a.java'],
  ['用户名或密码错误', 'Incorrect username or password'],
  ['javac: 找不到符号', 'javac: 找不到符号'],
];
for (const [input, expected] of cases) {
  const got = platformMessage(input);
  if (got !== expected) {
    console.error(JSON.stringify({ input, expected, got }));
    process.exit(1);
  }
}
store['wm.locale'] = 'zh';
if (platformMessage('已派发给建模机「云端 WC10.2 离线建模机」（版本 自动）') !==
    '已派发给建模机「云端 Windchill 10.2 建模工具包」（版本 自动）') process.exit(5);
if (platformMessage('文件就位，进入排队') !== '文件就位，进入排队') process.exit(2);
"""
    module = (STATIC_DIR / "js" / "messages.js").resolve().as_uri()
    result = subprocess.run(
        ["node", "--input-type=module", "-e", script, module],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr or result.stdout