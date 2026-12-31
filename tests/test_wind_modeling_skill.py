"""wind-modeling skill 的零依赖 CLI（``skills/windchill-modeling/scripts/wind_modeling.py``）。

三类测试：
- 单测：假传输层，覆盖退出码、轮询、日志截尾、下载与覆盖保护、扫描识别、安装；
- 一致性：脚本里照规则重写的编码检测 / 模型类解析，必须与平台服务端得出相同结果；
- 契约：经 ASGI 传输对接真实 FastAPI 应用（不占网络端口），验证手工拼的 multipart 与整条流程。

脚本按路径加载，不 import 平台包——这正是它「独立」的含义。契约部分在没有服务端依赖时自动跳过。
"""

from __future__ import annotations

import ast
import importlib.util
import io
import json
import re
import os
import sys
import urllib.parse
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from types import ModuleType
from typing import Any, Dict, List, Optional, Tuple

import pytest

ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = ROOT / "skills" / "windchill-modeling"
SCRIPT = SKILL_DIR / "scripts" / "wind_modeling.py"


# --------------------------------------------------------------------------- #
# 夹具与工具
# --------------------------------------------------------------------------- #

@pytest.fixture(scope="module")
def cli() -> ModuleType:
    spec = importlib.util.spec_from_file_location("wind_modeling_skill_cli", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True  # 不在 skill 目录里留 __pycache__
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


@pytest.fixture()
def home(tmp_path: Path, monkeypatch) -> Path:
    """隔离配置文件、本机记录与当前目录，测试之间互不影响。"""
    monkeypatch.setenv("WM_CONFIG", str(tmp_path / "config.json"))
    monkeypatch.delenv("WM_URL", raising=False)
    monkeypatch.chdir(tmp_path)
    return tmp_path


@dataclass
class Call:
    method: str
    path: str
    query: Dict[str, str]
    body: Optional[bytes]
    headers: Dict[str, str]


class FakeHub:
    """记录请求并按 ``(方法, 路径)`` 返回预设响应的假平台。"""

    def __init__(self, cli: ModuleType) -> None:
        self._cli = cli
        self.calls: List[Call] = []
        self.routes: Dict[Tuple[str, str], Any] = {}
        self.error: Optional[BaseException] = None

    def set(self, method: str, path: str, body: Any, status: int = 200) -> None:
        self.routes[(method, path)] = (status, body)

    def transport(self, method, url, headers, body, timeout):
        if self.error is not None:
            raise self.error
        parts = urllib.parse.urlsplit(url)
        query = {key: values[0] for key, values in urllib.parse.parse_qs(parts.query).items()}
        self.calls.append(Call(method, parts.path, query, body, dict(headers)))
        route = self.routes.get((method, parts.path))
        if route is None:
            payload = b'{"detail": "Not Found", "code": ""}'
            return self._cli.Response(404, {"content-type": "application/json"}, payload)
        status, body_out = route
        if callable(body_out):  # 需要按请求参数动态作答的路由
            status, body_out = body_out(query)
        if not isinstance(body_out, bytes):
            body_out = json.dumps(body_out, ensure_ascii=False).encode("utf-8")
        return self._cli.Response(status, {"content-type": "application/json"}, body_out)

    def paths(self) -> List[Tuple[str, str]]:
        return [(call.method, call.path) for call in self.calls]


def worker(
    worker_id: str = "01WC11",
    label: str = "云端 Windchill 11 建模工具包",
    *,
    status: str = "online",
    enabled: bool = True,
    source_key: str = "local:local-wc11",
) -> Dict[str, Any]:
    return {
        "id": worker_id,
        "kind": "local",
        "label": label,
        "status": status,
        "enabled": enabled,
        "source_key": source_key,
        "capabilities": {"wc_versions": ["11.0"], "os_type": "windows", "concurrency": 1},
        "current_job_id": None,
        "stats": {},
        "note": "",
        "password": "must-not-leak",
    }


def job(job_id: str = "J1", status: str = "succeeded", **extra: Any) -> Dict[str, Any]:
    return {
        "id": job_id,
        "status": status,
        "step": "done",
        "label": "Foo",
        "model_classes": ["ext.app.model.Foo"],
        "worker_label": "云端 Windchill 11 建模工具包",
        **extra,
    }


def make_hub(cli: ModuleType, *, workers: Optional[List[Dict[str, Any]]] = None) -> FakeHub:
    hub = FakeHub(cli)
    hub.set(
        "GET",
        "/api/v1/system/info",
        {
            "version": "0.2.0",
            "limits": {
                "max_upload_files": 50,
                "max_upload_bytes": 33_554_432,
                "max_job_bytes": 67_108_864,
            },
        },
    )
    hub.set("GET", "/api/v1/workers", workers if workers is not None else [worker()])
    return hub


def _parse_out(text: str) -> Any:
    """stdout：单个 JSON；``--follow`` 时是每行一个 JSON。"""
    text = text.strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except ValueError:
        return [json.loads(line) for line in text.splitlines() if line.strip()]


def _parse_err(text: str) -> Any:
    """stderr：找出 JSON 错误体；只有进度行（或夹杂平台日志）时返回 None。"""
    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.startswith("{"):
            try:
                return json.loads("\n".join(lines[index:]))
            except ValueError:
                continue
    return None


def run(cli: ModuleType, capsys, argv: List[str], hub: Optional[FakeHub] = None):
    """跑一条命令，返回 ``(退出码, stdout 解析结果, stderr 里的错误体, stderr 原文)``。"""
    capsys.readouterr()  # 丢掉夹具阶段的输出（如平台启动日志）
    original = cli.urllib_transport
    if hub is not None:
        cli.urllib_transport = hub.transport
    try:
        code = cli.main(argv)
    finally:
        cli.urllib_transport = original
    out, err = capsys.readouterr()
    return code, _parse_out(out), _parse_err(err), err


def write_java(root: Path, rel: str, text: str, encoding: str = "utf-8") -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding=encoding)
    return path


def make_zip(entries: Dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return buffer.getvalue()


# --------------------------------------------------------------------------- #
# 独立性与约定
# --------------------------------------------------------------------------- #

def test_script_depends_only_on_stdlib() -> None:
    """零依赖：只 import 标准库，且不 import 平台包。"""
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    modules = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            modules.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            modules.add(node.module.split(".")[0])
    stdlib = getattr(sys, "stdlib_module_names", None)
    assert "wind_modeling" not in modules
    if stdlib is not None:
        assert modules <= set(stdlib), modules - set(stdlib)


def test_skill_md_contract() -> None:
    text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    assert text.startswith("---\n"), "SKILL.md 必须以 frontmatter 开头"
    front = text.split("---\n", 2)[1]
    assert "name: windchill-modeling" in front
    description = next(line for line in front.splitlines() if "description:" in line)
    assert len(description) <= 1024
    for needle in ("拉模", "建模平台", "wind-modeling"):
        assert needle in text, f"SKILL.md 缺少触发词 {needle}"
    assert "scripts/wind_modeling.py" in text, "必须告诉 agent 脚本在哪"
    assert "windchill-ext" in front and "windchill-cli" in front, "complements 须指向另两个 skill"
    local = text.split("## 本地 Java 模型", 1)[1]
    assert "wc model list" in local and "apply-artifacts" in local
    flow = text.split("## 标准流程", 1)[1].split("\n## ", 1)[0]
    assert "scan" not in flow, "识别模型源码是独立命令，不应出现在建模流程里"
    assert len(text.splitlines()) < 500


def test_default_url_is_public_service(cli: ModuleType, home: Path) -> None:
    assert cli.DEFAULT_URL == "https://wind-modeling.okcode.cn"
    assert cli.resolve_url(None) == cli.DEFAULT_URL


def test_url_precedence_and_config(cli: ModuleType, capsys, home: Path, monkeypatch) -> None:
    code, out, err, _ = run(cli, capsys, ["config", "init", "--url", "hub.local:8080/", "--worker", "local-wc11"])
    assert code == 0, err
    assert out["url"] == "http://hub.local:8080" and out["default_worker"] == "local-wc11"
    assert cli.resolve_url(None) == "http://hub.local:8080"

    monkeypatch.setenv("WM_URL", "https://env.example/")
    assert cli.resolve_url(None) == "https://env.example", "环境变量应覆盖配置文件"
    assert cli.resolve_url("http://flag.example") == "http://flag.example", "--url 优先级最高"

    code, _, err, _ = run(cli, capsys, ["config", "init", "--url", "ftp://bad.example"])
    assert code == 2 and err["error"]["code"] == "usage_error"


# --------------------------------------------------------------------------- #
# 退出码与输出约定
# --------------------------------------------------------------------------- #

def test_guardrails_exit_2_with_json_without_network(cli: ModuleType, capsys, home: Path) -> None:
    hub = make_hub(cli)
    code, out, err, _ = run(cli, capsys, ["cancel", "J1"], hub)
    assert code == 2 and err["error"]["code"] == "usage_error" and out is None

    code, _, err, _ = run(cli, capsys, ["cancel", "J1", "--yes"], hub)
    assert code == 2 and err["error"]["code"] == "not_local_job"

    code, _, err, _ = run(cli, capsys, ["retry", "J1"], hub)
    assert code == 2 and err["error"]["code"] == "not_local_job"
    assert hub.calls == [], "护栏拦截不应发出任何请求"


def test_parser_errors_are_json(cli: ModuleType, capsys, home: Path) -> None:
    code, _, err, _ = run(cli, capsys, ["no-such-command"])
    assert code == 2 and err["error"]["code"] == "usage_error"
    code, _, err, _ = run(cli, capsys, ["get"])
    assert code == 2 and err["error"]["code"] == "usage_error"


def test_unknown_command_family_prints_help(cli: ModuleType, capsys, home: Path) -> None:
    assert cli.main([]) == 0
    assert "whoami" in capsys.readouterr().out


def test_output_is_utf8_json(cli: ModuleType, capsys, home: Path) -> None:
    hub = make_hub(cli)
    code, out, _, raw_err = run(cli, capsys, ["workers"], hub)
    assert code == 0
    assert out["workers"][0]["label"] == "云端 Windchill 11 建模工具包"
    assert "password" not in json.dumps(out), "不应泄露服务端多返回的字段"
    assert raw_err == ""


def test_http_and_transport_errors(cli: ModuleType, capsys, home: Path) -> None:
    hub = make_hub(cli)
    hub.set("GET", "/api/v1/jobs/J9", {"detail": "无权查看该任务", "code": "forbidden"}, status=403)
    code, _, err, _ = run(cli, capsys, ["get", "J9"], hub)
    assert code == 4 and err["error"]["code"] == "forbidden" and err["error"]["status"] == 403

    hub.set("GET", "/api/v1/jobs/J8", {"detail": "任务不存在", "code": "job_not_found"}, status=404)
    code, _, err, _ = run(cli, capsys, ["get", "J8"], hub)
    assert code == 4 and err["error"]["code"] == "job_not_found"

    hub.set("GET", "/api/v1/jobs/J7", {"detail": [{"msg": "field required"}]}, status=422)
    code, _, err, _ = run(cli, capsys, ["get", "J7"], hub)
    assert code == 2 and err["error"]["detail"] == "field required", "请求本身有问题 → 改命令"

    hub.set("GET", "/api/v1/jobs/J5", {"detail": "上传的文件里没有可建模的类", "code": "no_model_classes"}, status=400)
    code, _, err, _ = run(cli, capsys, ["get", "J5"], hub)
    assert code == 2 and "package" in err["error"]["hint"], "平台拒绝的请求 → 改输入"

    hub.set("GET", "/api/v1/jobs/J6", b"<html>oops</html>", status=200)
    code, _, err, _ = run(cli, capsys, ["get", "J6"], hub)
    assert code == 1 and err["error"]["code"] == "bad_response"

    hub.error = ConnectionRefusedError("refused")
    code, _, err, _ = run(cli, capsys, ["whoami"], hub)
    assert code == 6 and err["error"]["code"] == "unreachable"


def test_wait_exit_codes(cli: ModuleType, capsys, home: Path) -> None:
    hub = make_hub(cli)
    hub.set("GET", "/api/v1/jobs/OK", job("OK", "succeeded"))
    code, out, err, raw = run(cli, capsys, ["wait", "OK"], hub)
    assert code == 0 and out["status"] == "succeeded" and out["local"] is False
    assert out["url"] == "https://wind-modeling.okcode.cn/app#/jobs/OK"
    assert err is None and "[wait] " in raw, "进度行走 stderr，不污染 stdout"

    hub.set("GET", "/api/v1/jobs/BAD", job("BAD", "failed", error="ant 失败"))
    code, out, _, _ = run(cli, capsys, ["wait", "BAD"], hub)
    assert code == 1 and out["error"] == "ant 失败"

    hub.set("GET", "/api/v1/jobs/LOST", job("LOST", "lost"))
    assert run(cli, capsys, ["wait", "LOST"], hub)[0] == 1

    hub.set("GET", "/api/v1/jobs/STOP", job("STOP", "canceled"))
    assert run(cli, capsys, ["wait", "STOP"], hub)[0] == 5


def test_wait_timeout_is_exit_3_and_reports_queue(cli: ModuleType, capsys, home: Path) -> None:
    hub = make_hub(cli)
    hub.set("GET", "/api/v1/jobs/Q", job("Q", "queued", step="pending"))
    hub.set(
        "GET",
        "/api/v1/jobs/Q/queue",
        {"job_id": "Q", "position": 3, "ahead": 2, "waiting": 3, "estimated_wait_seconds": 240, "reason": ""},
    )
    code, out, err, raw = run(cli, capsys, ["wait", "Q", "--timeout", "0"], hub)
    assert code == 3 and err is None
    assert out["timed_out"] is True and out["status"] == "queued"
    assert "前面还有 2 个任务" in raw


def test_polling_reaches_terminal_state(cli: ModuleType, home: Path) -> None:
    hub = make_hub(cli)
    states = ["queued", "running", "running", "succeeded"]
    hub.set("GET", "/api/v1/jobs/P", lambda query: (200, job("P", states[min(hub_index[0], 3)])))
    hub_index = [0]
    client = cli.HubClient("http://hub.test", transport=hub.transport)
    now = [0.0]
    slept: List[float] = []

    def advance():
        now[0] += 1.0
        hub_index[0] += 1
        return now[0]

    code, result = cli.poll_until_terminal(
        client, "P", timeout=30, clock=lambda: now[0], sleep=lambda seconds: slept.append(seconds) or advance()
    )
    assert code == 0 and result["status"] == "succeeded"
    assert len(slept) == 3, "每次轮询睡一次，到终态即停"


def test_logs_tail_level_and_since(cli: ModuleType, capsys, home: Path) -> None:
    hub = make_hub(cli)
    items = [
        {
            "seq": seq,
            "ts": "2026-12-12T10:00:00+00:00",
            "level": "error" if seq % 2000 == 0 else "info",
            "step": "generate",
            "message": f"line {seq}",
        }
        for seq in range(1, 5006)
    ]

    def page(query: Dict[str, str]) -> Tuple[int, Any]:
        since, limit = int(query["since_seq"]), int(query["limit"])
        return 200, {"job_id": "L", "items": [item for item in items if item["seq"] > since][:limit]}

    hub.set("GET", "/api/v1/jobs/L/logs", page)
    hub.calls.clear()
    code, out, _, _ = run(cli, capsys, ["logs", "L", "--tail", "3"], hub)
    assert code == 0 and [item["seq"] for item in out["items"]] == [5003, 5004, 5005]
    assert out["count"] == 3 and out["next_seq"] == 5005
    assert len(hub.calls) == 2, "超过单页上限 5000 条，应分两页取完"

    code, out, _, _ = run(cli, capsys, ["logs", "L", "--level", "warn", "--tail", "1"], hub)
    assert [item["seq"] for item in out["items"]] == []

    code, out, _, _ = run(cli, capsys, ["logs", "L", "--level", "error", "--tail", "2"], hub)
    assert [item["seq"] for item in out["items"]] == [2000, 4000], "先按级别过滤再截尾"

    code, out, _, _ = run(cli, capsys, ["logs", "L", "--since-seq", "5003"], hub)
    assert [item["seq"] for item in out["items"]] == [5004, 5005]

    code, out, _, _ = run(cli, capsys, ["logs", "L", "--tail", "0"], hub)
    assert out["count"] == 5005, "--tail 0 输出全部"


def test_logs_follow_streams_json_lines(cli: ModuleType, capsys, home: Path, monkeypatch) -> None:
    hub = make_hub(cli)
    state = {"status": "running", "items": [{"seq": 1, "level": "info", "message": "a", "ts": "", "step": "generate"}]}

    def logs(query: Dict[str, str]) -> Tuple[int, Any]:
        since = int(query["since_seq"])
        return 200, {"job_id": "F", "items": [item for item in state["items"] if item["seq"] > since]}

    def detail(_query: Dict[str, str]) -> Tuple[int, Any]:
        if state["status"] == "running":  # 第二次轮询：补一条日志并结束
            state["items"].append({"seq": 2, "level": "error", "message": "boom", "ts": "", "step": "generate"})
            state["status"] = "failed"
        return 200, job("F", state["status"])

    hub.set("GET", "/api/v1/jobs/F/logs", logs)
    hub.set("GET", "/api/v1/jobs/F", detail)
    monkeypatch.setattr(cli, "_sleep", lambda seconds: None)
    code, out, _, _ = run(cli, capsys, ["logs", "F", "--follow"], hub)
    assert code == 1
    assert out[-1] == {"id": "F", "status": "failed", "seq": 2, "follow_done": True}
    assert [line["message"] for line in out[:-1]] == ["a", "boom"]


# --------------------------------------------------------------------------- #
# 提交：源码收集、预检、建模机解析
# --------------------------------------------------------------------------- #

def test_collect_sources_rules(cli: ModuleType, home: Path) -> None:
    write_java(home, "src/ext/app/Foo.java", "package ext.app;\npublic class Foo {}\n")
    write_java(home, "src/ext/app/.hidden.java", "package ext.app;\npublic class Hidden {}\n")
    write_java(home, "src/target/ext/app/Gen.java", "package ext.app;\npublic class Gen {}\n")
    write_java(home, "src/build/Other.java", "package build;\npublic class Other {}\n")
    write_java(home, "src/node_modules/x/A.java", "package x;\npublic class A {}\n")
    write_java(home, "src/ext/app/Foo.java.bak", "package ext.app;\npublic class Foo {}\n")
    (home / "notes.txt").write_text("x", encoding="utf-8")

    files = cli.collect_sources([str(home / "src")])
    assert list(files) == ["ext/app/Foo.java"]

    files = cli.collect_sources([str(home / "src/ext/app/Foo.java")])
    assert list(files) == ["Foo.java"]

    with pytest.raises(cli.HubError) as exc:
        cli.collect_sources([str(home / "notes.txt")])
    assert exc.value.exit_code == 2 and "notes.txt" in exc.value.detail

    with pytest.raises(cli.HubError) as exc:
        cli.collect_sources([str(home / "missing.java")])
    assert exc.value.exit_code == 2


def test_submit_uploads_files_as_given(cli: ModuleType, capsys, home: Path) -> None:
    """提交是傻瓜式的：不解析源码，给的 .java 原样上传，由平台校验。"""
    hub = make_hub(cli)
    write_java(home, "src/ext/app/model/Foo.java", "package ext.app.model;\npublic class Foo {}\n")
    write_java(home, "src/ext/app/model/Util.java", "// 没写 package 声明\nclass Util {}\n")
    write_java(home, "src/ext/app/model/Empty.java", "", encoding="utf-8")
    hub.set("POST", "/api/v1/jobs", lambda query: (201, job("J1", "queued", step="pending")))

    code, out, err, raw_err = run(cli, capsys, ["submit", "src", "--worker", "云端 Windchill 11 建模工具包"], hub)
    assert code == 0, err
    assert out["id"] == "J1" and out["local"] is True
    assert "classes" not in out and "skipped" not in out, "CLI 不自己判定模型类"
    assert "已提交 J1 · 3 个文件" in raw_err
    assert hub.paths() == [("GET", "/api/v1/workers"), ("POST", "/api/v1/jobs")], "提交只做两件事：换算建模机、上传"

    upload = hub.calls[-1]
    body = upload.body or b""
    assert upload.headers["Content-Type"].startswith("multipart/form-data; boundary=")
    assert b'name="preferred_worker_id"\r\n\r\n01WC11' in body, "--worker 写的是名称，发给平台的应是 id"
    assert b'filename="ext/app/model/Foo.java"' in body and b"public class Foo" in body
    assert b'filename="ext/app/model/Util.java"' in body and b'filename="ext/app/model/Empty.java"' in body

    assert cli.load_history()[0]["id"] == "J1"
    assert cli.load_history()[0]["worker"] == "01WC11"
    assert cli.load_history()[0]["files"] == [
        "ext/app/model/Empty.java",
        "ext/app/model/Foo.java",
        "ext/app/model/Util.java",
    ]


def test_submit_history_feeds_jobs_list(cli: ModuleType, capsys, home: Path) -> None:
    hub = make_hub(cli)
    write_java(home, "m/Foo.java", "package m;\npublic class Foo {}\n")
    hub.set("GET", "/api/v1/jobs", {"items": [], "total": 0})
    hub.set("POST", "/api/v1/jobs", lambda query: (201, job("J1", "queued", step="pending")))
    assert run(cli, capsys, ["submit", "m", "--worker", "01WC11"], hub)[0] == 0

    code, out, _, _ = run(cli, capsys, ["jobs"], hub)
    hub.set("GET", "/api/v1/jobs/J1", job("J1", "running"))
    code, out, _, _ = run(cli, capsys, ["jobs"], hub)
    assert code == 0 and out["scope"] == "local"
    assert out["items"][0]["id"] == "J1" and out["items"][0]["status"] == "running"

    hub.set("GET", "/api/v1/jobs", {"items": [job("OTHER", "queued"), job("J1", "running")], "total": 2})
    code, out, _, _ = run(cli, capsys, ["jobs", "--all"], hub)
    assert [(item["id"], item["local"]) for item in out["items"]] == [("OTHER", False), ("J1", True)]


def test_worker_required_and_resolution(cli: ModuleType, capsys, home: Path) -> None:
    hub = make_hub(cli)
    write_java(home, "m/Foo.java", "package m;\npublic class Foo {}\n")

    code, _, err, _ = run(cli, capsys, ["submit", "m"], hub)
    assert code == 2 and err["error"]["code"] == "worker_required"

    hub.set("POST", "/api/v1/jobs", job("J2", "queued"))
    code, _, err, _ = run(cli, capsys, ["submit", "m", "--worker", "nope"], hub)
    assert code == 2 and err["error"]["code"] == "worker_not_found"
    assert err["error"]["data"]["workers"] == [{"id": "01WC11", "label": "云端 Windchill 11 建模工具包", "available": True}]
    assert ("POST", "/api/v1/jobs") not in hub.paths()

    # yaml 里的 id（source_key 冒号后一段）也能用
    assert run(cli, capsys, ["submit", "m", "--worker", "local-wc11"], hub)[0] == 0

    hub.calls.clear()
    code, _, _, raw_err = run(cli, capsys, ["submit", "m", "--worker", "local-wc11"], hub)
    assert code == 0
    assert ("POST", "/api/v1/jobs") in hub.paths()

    offline = make_hub(cli, workers=[worker(status="offline")])
    offline.set("POST", "/api/v1/jobs", job("J3", "queued"))
    code, _, _, raw_err = run(cli, capsys, ["submit", "m", "--worker", "01WC11"], offline)
    assert code == 0 and "不会改派" in raw_err, "离线不改派是产品规则，要明确告知"

    ambiguous = make_hub(cli, workers=[worker("A", "同名机"), worker("B", "同名机")])
    code, _, err, _ = run(cli, capsys, ["submit", "m", "--worker", "同名机"], ambiguous)
    assert code == 2 and "不唯一" in err["error"]["detail"]


def test_default_worker_from_config(cli: ModuleType, capsys, home: Path) -> None:
    hub = make_hub(cli)
    write_java(home, "m/Foo.java", "package m;\npublic class Foo {}\n")
    hub.set("POST", "/api/v1/jobs", job("J1", "queued"))
    assert run(cli, capsys, ["config", "init", "--worker", "local-wc11"], hub)[0] == 0
    assert run(cli, capsys, ["submit", "m"], hub)[0] == 0


# --------------------------------------------------------------------------- #
# 下载与本地文件覆盖保护
# --------------------------------------------------------------------------- #

SER = "codebase/ext/app/model/Foo.ClassInfo.ser"
SQL = "db/sql3/ext/app/model/create_Foo_Table.sql"


def test_download_protects_local_files(cli: ModuleType, tmp_path: Path) -> None:
    out = tmp_path / "proj"
    result = cli.extract_zip(make_zip({SER: b"v1", SQL: b"create 1"}), out)
    assert result["files"] == sorted([SER, SQL]) and result["count"] == 2
    assert (out / SER).read_bytes() == b"v1"

    again = cli.extract_zip(make_zip({SER: b"v1", SQL: b"create 1"}), out)
    assert again["identical"] == 2 and again["files"] == [], "内容相同不算冲突，重复下载幂等"

    (out / SER).write_bytes(b"local edit")
    with pytest.raises(cli.HubError) as exc:
        cli.extract_zip(make_zip({SER: b"v2", "codebase/new.txt": b"n"}), out)
    assert exc.value.exit_code == 2 and exc.value.code == "overwrite_conflict"
    assert exc.value.data["conflicts"] == [SER]
    assert (out / SER).read_bytes() == b"local edit", "默认不覆盖本地文件"
    assert not (out / "codebase/new.txt").exists(), "有冲突时一个文件都不写"

    replaced = cli.extract_zip(make_zip({SER: b"v2", "codebase/new.txt": b"n"}), out, overwrite=True)
    assert (out / SER).read_bytes() == b"v2" and (out / "codebase/new.txt").exists()
    assert replaced["count"] == 2


def test_download_rejects_zip_path_escape(cli: ModuleType, tmp_path: Path) -> None:
    out = tmp_path / "out"
    for evil in ("../evil.txt", "codebase/../../evil.txt"):
        with pytest.raises(cli.HubError) as exc:
            cli.extract_zip(make_zip({evil: b"x"}), out)
        assert exc.value.code == "unsafe_zip_entry" and exc.value.exit_code == 2
    assert not (tmp_path / "evil.txt").exists()


def test_download_command_reports_conflict(cli: ModuleType, capsys, home: Path) -> None:
    hub = make_hub(cli)
    payload = make_zip({SER: b"v1"})
    hub.set("GET", "/api/v1/jobs/D", job("D", "succeeded"))
    hub.set("GET", "/api/v1/jobs/D/download", payload)

    code, out, _, _ = run(cli, capsys, ["download", "D", "--out", "proj"], hub)
    assert code == 0 and out["download"]["files"] == [SER]
    assert out["url"].endswith("/app#/jobs/D")

    (home / "proj" / SER).write_bytes(b"edited")
    code, _, err, _ = run(cli, capsys, ["download", "D", "--out", "proj"], hub)
    assert code == 2 and err["error"]["code"] == "overwrite_conflict"
    assert err["error"]["data"]["conflicts"] == [SER]

    code, out, _, _ = run(cli, capsys, ["download", "D", "--out", "proj", "--overwrite"], hub)
    assert code == 0 and (home / "proj" / SER).read_bytes() == b"v1"

    hub.set("GET", "/api/v1/jobs/E", job("E", "failed"))
    hub.set("GET", "/api/v1/jobs/E/download", {"detail": "该任务还没有可下载的结果", "code": "no_results"}, status=404)
    code, _, err, _ = run(cli, capsys, ["download", "E"], hub)
    assert code == 4 and err["error"]["code"] == "no_results"


def test_run_downloads_on_success_only(cli: ModuleType, capsys, home: Path) -> None:
    write_java(home, "m/Foo.java", "package m;\npublic class Foo {}\n")
    hub = make_hub(cli)
    hub.set("POST", "/api/v1/jobs", job("R", "queued"))
    hub.set("GET", "/api/v1/jobs/R", job("R", "succeeded"))
    hub.set("GET", "/api/v1/jobs/R/download", make_zip({SER: b"ser"}))

    code, out, _, _ = run(cli, capsys, ["run", "m", "--worker", "01WC11", "--out", "dist-out"], hub)
    assert code == 0 and out["download"]["out_dir"].endswith("dist-out")
    assert (home / "dist-out" / SER).read_bytes() == b"ser"

    hub.set("GET", "/api/v1/jobs/R", job("R", "failed", error="boom"))
    code, out, _, _ = run(cli, capsys, ["run", "m", "--worker", "01WC11", "--out", "dist-out"], hub)
    assert code == 1 and "download" not in out, "任务失败不下载"


# --------------------------------------------------------------------------- #
# scan：自动识别模型源码
# --------------------------------------------------------------------------- #

def _model_tree(root: Path) -> None:
    write_java(
        root,
        "src/ext/app/model/Foo.java",
        "package ext.app.model;\n@GenAsPersistable(superClass = RevisionControlled.class)\n"
        "public class Foo { private FooMaster master; }\n",
    )
    write_java(
        root,
        "src/ext/app/model/FooMaster.java",
        "package ext.app.model;\n@GenAsPersistable(superClass = Master.class)\npublic class FooMaster {}\n",
    )
    write_java(
        root,
        "src/ext/app/model/FooLink.java",
        "package ext.app.model;\n@GenAsBinaryLink(targetRoleA = Foo.class)\npublic class FooLink {}\n",
    )
    write_java(root, "src/ext/app/util/Helper.java", "package ext.app.util;\npublic class Helper {}\n")
    # javadoc 里提到注解不算模型类
    write_java(
        root,
        "src/ext/app/util/Doc.java",
        "package ext.app.util;\n/** 等价于 @GenAsPersistable 的旧写法 */\nclass Doc {}\n",
    )
    # 生成物与构建目录里的不算
    write_java(
        root,
        "src_gen/ext/app/model/_Foo.java",
        "package ext.app.model;\n@GenAsPersistable\nclass _Foo {}\n",
    )
    write_java(root, "target/ext/app/model/T.java", "package ext.app.model;\n@GenAsPersistable\nclass T {}\n")
    (root / "codebase/ext/app/model").mkdir(parents=True)
    (root / "codebase/ext/app/model/FooMaster.ClassInfo.ser").write_bytes(b"ser")
    (root / "db/sql3/ext/app/model").mkdir(parents=True)
    (root / "db/sql3/ext/app/model/create_FooMaster_Table.sql").write_text("create", encoding="utf-8")


def test_scan_identifies_model_classes(cli: ModuleType, capsys, home: Path) -> None:
    _model_tree(home / "proj")
    scan = cli.scan_models(home / "proj")
    by_class = {item["class"]: item for item in scan["model_classes"]}
    assert set(by_class) == {"ext.app.model.Foo", "ext.app.model.FooMaster", "ext.app.model.FooLink"}
    assert scan["count"] == 3 and scan["unmodeled"] == 2
    assert scan["scanned"] == 5, "跳过 src_gen / target，只数手写源码"
    assert by_class["ext.app.model.Foo"]["file"] == "src/ext/app/model/Foo.java"
    assert by_class["ext.app.model.Foo"]["related"] == ["ext.app.model.FooMaster"]
    assert by_class["ext.app.model.FooMaster"]["modeled"] is True
    assert by_class["ext.app.model.FooMaster"]["has_sql"] is True
    assert by_class["ext.app.model.Foo"]["has_classinfo"] is False
    assert scan["layout"] == {"src": True, "src_gen": True, "codebase": True, "db": True}

    code, out, _, _ = run(cli, capsys, ["scan", "proj"])
    assert code == 0 and out["shown"] == 3
    code, out, _, _ = run(cli, capsys, ["scan", "proj", "--unmodeled"])
    assert code == 0 and [item["class"] for item in out["model_classes"]] == ["ext.app.model.Foo", "ext.app.model.FooLink"]

    code, _, err, _ = run(cli, capsys, ["scan", "missing-dir"])
    assert code == 2


def test_scan_outputs_when_no_model_classes(cli: ModuleType, capsys, home: Path) -> None:
    write_java(home, "plain/A.java", "package plain;\npublic class A {}\n")
    code, out, _, _ = run(cli, capsys, ["scan", "plain"])
    assert code == 0 and out["model_classes"] == [] and out["count"] == 0


def test_scan_is_not_wired_into_submit(cli: ModuleType, capsys, home: Path) -> None:
    """识别是独立命令：建模流程不带它，submit / run 也不接受「按识别结果提交」的参数。"""
    _model_tree(home)
    hub = make_hub(cli)
    hub.set("POST", "/api/v1/jobs", lambda query: (201, job("J1", "queued", step="pending")))
    foo = str(home / "src/ext/app/model/Foo.java")
    for command in ("submit", "run"):
        code, _, err, _ = run(cli, capsys, [command, foo, "--models"], hub)
        assert code == 2 and err["error"]["code"] == "usage_error" and "unrecognized" in err["error"]["detail"], command
        code, _, err, _ = run(cli, capsys, [command, foo, "--unmodeled"], hub)
        assert code == 2 and err["error"]["code"] == "usage_error" and "unrecognized" in err["error"]["detail"], command
    assert hub.calls == [], "--models / --unmodeled 不该被接受，更不该发请求"

    code, _, err, _ = run(cli, capsys, ["submit"], hub)
    assert code == 2 and err["error"]["code"] == "usage_error" and hub.calls == [], "没给文件就不该发任何请求"

    # 不带识别参数时，文件原样上传：Helper.java 没有建模注解，照样在请求里
    code, _, err, _ = run(
        cli, capsys, ["submit", "src/ext/app/model", "src/ext/app/util/Helper.java", "--worker", "01WC11"], hub
    )
    assert code == 0, err
    uploaded = re.findall(rb'filename="([^"]+)"', hub.calls[-1].body or b"")
    assert sorted(item.rsplit(b"/", 1)[-1] for item in uploaded) == [b"Foo.java", b"FooLink.java", b"FooMaster.java", b"Helper.java"]


# --------------------------------------------------------------------------- #
# 安装
# --------------------------------------------------------------------------- #

def test_skill_install_targets(cli: ModuleType, capsys, home: Path, tmp_path_factory) -> None:
    fake_home = tmp_path_factory.mktemp("home")
    original_home = Path.home
    Path.home = staticmethod(lambda: fake_home)  # type: ignore[assignment]
    try:
        code, out, err, _ = run(cli, capsys, ["skill", "install", "--target", "agents"])
    finally:
        Path.home = original_home  # type: ignore[assignment]
    assert code == 0, err
    assert [item["target"] for item in out["installed"]] == ["agents"]
    installed = fake_home / ".agents" / "skills" / "windchill-modeling"
    assert (installed / "SKILL.md").read_bytes() == (SKILL_DIR / "SKILL.md").read_bytes()
    assert (installed / "references" / "commands.md").is_file()
    assert (installed / "scripts" / "wind_modeling.py").is_file()

    # 项目级安装 + 重复安装整目录替换（源里删掉的文件不会残留）
    code, out, err, _ = run(cli, capsys, ["skill", "install", "--project"])
    assert code == 0, err
    project_copy = home / ".agents" / "skills" / "windchill-modeling"
    (project_copy / "stale.md").write_text("stale", encoding="utf-8")
    code, out, err, _ = run(cli, capsys, ["skill", "install", "--project"])
    assert code == 0 and out["installed"][0]["updated"] is True
    assert not (project_copy / "stale.md").exists()

    # 目标目录被别的东西占着：不覆盖
    (home / "occupied" / ".agents" / "skills" / "windchill-modeling").mkdir(parents=True)
    (home / "occupied" / ".agents" / "skills" / "windchill-modeling" / "keep.txt").write_text("keep", encoding="utf-8")
    old = Path.cwd()
    try:
        os.chdir(home / "occupied")
        code, _, err, _ = run(cli, capsys, ["skill", "install", "--project", "--target", "agents"])
    finally:
        os.chdir(old)
    assert code == 1 and err["error"]["code"] == "skill_conflict"
    assert (home / "occupied" / ".agents" / "skills" / "windchill-modeling" / "keep.txt").exists()


def test_skill_install_leaves_no_pycache_behind(cli: ModuleType) -> None:
    assert not (SKILL_DIR / "scripts" / "__pycache__").exists(), "测试与安装都不应在 skill 目录里留缓存"


# --------------------------------------------------------------------------- #
# 与平台服务端规则一致（scan 的识别规则在脚本里照平台重写——脚本不能 import
# 平台包；这里保证两边同解）
# --------------------------------------------------------------------------- #

_CASES = {
    "Utf8.java": "package ext.a;\n/** 中文注释 */\npublic class Utf8 {}".encode("utf-8"),
    "Gbk.java": "package ext.b;\n/** 中文注释 */\npublic class Gbk {}".encode("gbk"),
    "Ascii.java": b"package ext.c;\npublic interface Ascii {}",
    "Record.java": b"package ext.d;\npublic record Record(int a) {}",
    "NoPackage.java": b"class NoPackage {}",
    "NoType.java": b"package ext.e;\n// nothing here",
    "Bad.java": b"package ext.f;\npublic class Bad { String s = \"\xff\xfe\"; }",
    # 平台静默忽略：包名含非 ASCII 时拼不出带点的全路径
    "NonAsciiPackage.java": "package ext.模型;\npublic class NonAsciiPackage {}".encode("utf-8"),
}


@pytest.fixture()
def platform_rules(tmp_path: Path):
    pytest.importorskip("wind_modeling.services.class_parser")
    from wind_modeling.services.class_parser import extract_model_classes

    paths = {}
    for name, data in _CASES.items():
        case_dir = tmp_path / "case" / name
        case_dir.mkdir(parents=True)
        (case_dir / name).write_bytes(data)
        paths[name] = case_dir / name
    return extract_model_classes, paths


def test_model_class_rules_match_platform(cli: ModuleType, platform_rules) -> None:
    extract_model_classes, paths = platform_rules
    for name, path in paths.items():
        classes, warnings = extract_model_classes(path.parent, encoding="utf-8")
        fqcn, reason, _message = cli.parse_model_class(path, "utf-8")
        if classes:
            assert fqcn == classes[0], name
        elif warnings:
            assert fqcn is None and reason == warnings[0]["error"], name
        else:
            # 平台静默忽略的文件，脚本同样不计入可建模的类
            assert not (fqcn and "." in fqcn) and not reason, name
# --------------------------------------------------------------------------- #
# 契约：对接真实应用（ASGI 传输，不占网络端口）
# --------------------------------------------------------------------------- #

JAVA = "package ext.app.model;\n/** 中文注释 */\npublic class Foo {}\n"


@dataclass
class FakeBackend:
    """接单即成功，并伪造一份产物（模拟 collect 落盘）。"""

    scheduler: object = None
    settings: object = None

    def supports(self, worker_kind: str, worker_id: str) -> bool:
        return True

    async def submit(self, task) -> None:
        from wind_modeling.core.job import JobStep

        self.scheduler.on_step(task.job_id, JobStep.PREPARE)
        self.scheduler.on_log(task.job_id, "info", "开始执行", "prepare")
        result_dir = self.settings.job_result_dir(task.job_id)
        for rel, text in (
            ("codebase/ext/app/model/Foo.ClassInfo.ser", "ser"),
            ("db/sql3/ext/app/model/create_Foo_Table.sql", "create table"),
        ):
            target = result_dir / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        self.scheduler.on_finished(task.job_id, ok=True, error=None, step="done")

    async def cancel(self, job_id: str) -> None:
        return None

    def is_running(self, job_id: str) -> bool:
        return False


class _FakeServer:
    id = "wc11"
    label = "WC11 建模机"
    wt_home = "/ptc/Windchill_11.0/Windchill"
    wc_versions = ("11.0",)
    os = "linux"
    concurrency = 1
    enabled = True

    def display_label(self) -> str:
        return self.label


@pytest.fixture()
def platform(tmp_path: Path, cli: ModuleType):
    """真实 FastAPI 应用 + 假执行后端；返回 ``(ctx, TestClient, ASGI 传输)``。"""
    pytest.importorskip("fastapi.testclient")
    from fastapi.testclient import TestClient

    from wind_modeling.api_app.app import create_app
    from wind_modeling.api_app.context import build_context
    from wind_modeling.db import create_database
    from wind_modeling.db.repositories import WorkerRepository
    from wind_modeling.settings import Settings

    data_dir = tmp_path / "data"
    data_dir.mkdir()  # sqlite 不会自动建父目录
    settings = Settings(
        security={"remote_access": "public", "guest": {"files": 50}},
        data_dir=data_dir,
        database_url=f"sqlite+pysqlite:///{(data_dir / 'wm.db').as_posix()}",
        servers_file=str(tmp_path / "missing-servers.yaml"),  # 不自动发现本机清单
        scheduler_tick_seconds=3600,  # 手动控制 tick
        bootstrap_admin="admin:admin",
    )
    db = create_database(settings.resolved_database_url)
    ctx = build_context(settings, db=db)
    ctx.auth.bootstrap_admins()
    backend = FakeBackend(scheduler=ctx.scheduler, settings=settings)
    ctx.scheduler._backends.update({"ssh": backend, "agent": backend, "local": backend})
    ctx.backends.update({"ssh": backend, "agent": backend, "local": backend})
    with db.write_session() as session:
        WorkerRepository().sync_managed(session, servers=[_FakeServer()])

    with TestClient(create_app(settings, ctx=ctx)) as client:

        def transport(method, url, headers, body, timeout):
            parts = urllib.parse.urlsplit(url)
            response = client.request(
                method, parts.path + (f"?{parts.query}" if parts.query else ""), headers=headers, content=body
            )
            return cli.Response(
                response.status_code,
                {key.lower(): value for key, value in response.headers.items()},
                response.content,
            )

        yield ctx, client, transport


HUB = ["--url", "http://hub.test"]


def test_contract_full_flow(cli: ModuleType, capsys, home: Path, monkeypatch, platform) -> None:
    ctx, client, transport = platform
    monkeypatch.setattr(cli, "urllib_transport", transport)
    # 目录名含中文：验证手工拼的 multipart 文件名按 UTF-8 传到服务端（包名仍须是 ASCII）
    write_java(home, "src/ext/app/model/Foo.java", JAVA)
    write_java(home, "src/ext/app/模型/Bar.java", "package ext.app.bar;\npublic class Bar {}\n")

    code, out, err, _ = run(cli, capsys, HUB + ["whoami"])
    assert code == 0, err
    assert out["role"] == "guest" and out["platform_version"] and out["limits"]["max_upload_files"] == 50

    code, out, err, _ = run(cli, capsys, HUB + ["workers"])
    assert code == 0, err
    assert out["workers"][0]["wc_versions"] == ["11.0"] and out["workers"][0]["available"] is True

    # 调度器没 tick：任务停在排队，run 超时返回退出码 3（不是错误）
    code, out, err, _ = run(cli, capsys, HUB + ["run", "src", "--worker", "wc11", "--out", "out", "--timeout", "0"])
    assert code == 3 and err is None, err
    assert out["status"] == "queued" and out["timed_out"] is True
    job_id = out["id"]

    ctx.logbus._drain_sync()
    code, out, err, _ = run(cli, capsys, HUB + ["logs", job_id, "--level", "info"])
    assert code == 0, err
    assert any("识别到 2 个模型类" in item["message"] for item in out["items"])

    with ctx.db.read_session() as session:
        from wind_modeling.db.repositories import JobRepository

        row = JobRepository().get(session, job_id)
        assert row is not None
        assert row.submitted_by.startswith("cli@") and row.label == "Bar、Foo", "默认标签取前两个文件名"
        assert row.owner_user_id.startswith("g:"), "CLI 游客任务应绑定独立身份"
    stored = sorted(
        item["rel_path"] for item in client.get(f"/api/v1/jobs/{job_id}").json()["files"] if item["role"] == "input"
    )
    assert stored == ["ext/app/model/Foo.java", "ext/app/模型/Bar.java"], "中文相对路径应原样保留"

    # 推进调度器 → 成功 → wait 下载并解压，目录结构原样保留
    ctx.scheduler.tick()
    ctx.logbus._drain_sync()
    code, out, err, _ = run(cli, capsys, HUB + ["wait", job_id, "--out", "out"])
    assert code == 0, err
    assert out["status"] == "succeeded" and out["local"] is True
    assert out["download"]["files"] == [
        "codebase/ext/app/model/Foo.ClassInfo.ser",
        "db/sql3/ext/app/model/create_Foo_Table.sql",
    ]
    assert (home / "out" / "codebase/ext/app/model/Foo.ClassInfo.ser").read_text(encoding="utf-8") == "ser"

    code, out, err, _ = run(cli, capsys, HUB + ["results", job_id])
    assert code == 0 and out["total"] == 2, err

    code, out, err, _ = run(cli, capsys, HUB + ["get", job_id])
    assert code == 0 and out["status"] == "succeeded", err

    code, out, err, _ = run(cli, capsys, HUB + ["jobs"])
    assert code == 0 and [item["id"] for item in out["items"]] == [job_id], err
    code, out, err, _ = run(cli, capsys, HUB + ["jobs", "--all"])
    assert code == 0 and [item["id"] for item in out["items"]] == [job_id] and out["items"][0]["local"] is True, err

    # 本机提交过的任务可以取消 / 重试
    code, out, err, _ = run(cli, capsys, HUB + ["retry", job_id])
    assert code == 0 and out["status"] == "queued", err
    code, out, err, _ = run(cli, capsys, HUB + ["cancel", job_id, "--yes"])
    assert code == 0 and out["status"] == "canceled", err


def test_contract_rejections_come_from_real_server(cli: ModuleType, capsys, home: Path, monkeypatch, platform) -> None:
    ctx, client, transport = platform
    monkeypatch.setattr(cli, "urllib_transport", transport)
    write_java(home, "m/Foo.java", JAVA)

    code, _, err, _ = run(cli, capsys, HUB + ["submit", "m", "--worker", "no-such-worker"])
    assert code == 2 and err["error"]["code"] == "worker_not_found"

    # CLI 不解析源码：没有 package 声明的文件照样上传，由平台拒绝（400 → 退出码 2）
    write_java(home, "bad/Loose.java", "class Loose {}\n")
    code, _, err, _ = run(cli, capsys, HUB + ["submit", "bad", "--worker", "wc11"])
    assert code == 2 and err["error"]["code"] == "no_model_classes" and "package" in err["error"]["hint"]
    assert cli.load_history() == [], "被平台拒绝的提交不进本机记录"

    code, _, err, _ = run(cli, capsys, HUB + ["get", "NOPE"])
    assert code == 4 and err["error"]["code"] == "job_not_found"

    # 登录用户（管理员）的任务对游客不可见：403 → 退出码 4
    assert client.post("/api/v1/auth/login", json={"username": "admin", "password": "admin"}).status_code == 200
    workers = client.get("/api/v1/workers").json()
    response = client.post(
        "/api/v1/jobs",
        data={"requested_version": "11.0", "preferred_worker_id": workers[0]["id"]},
        files=[("files", ("Sec.java", io.BytesIO(JAVA.encode("utf-8")), "text/plain"))],
    )
    assert response.status_code == 201
    admin_job = response.json()["id"]
    client.post("/api/v1/auth/logout")

    code, _, err, _ = run(cli, capsys, HUB + ["get", admin_job])
    assert code == 4 and err["error"]["status"] == 403 and "登录用户" in err["error"]["hint"]
    code, _, err, _ = run(cli, capsys, HUB + ["cancel", admin_job, "--yes", "--force"])
    assert code == 4 and err["error"]["status"] == 403


def test_guest_cookie_per_origin(cli, home):
    token = cli._guest_cookie("https://hub.test/api/v1/jobs")
    assert token == cli._guest_cookie("https://hub.test/api/v1/jobs/1")
    assert token != cli._guest_cookie("http://hub.test/api/v1/jobs")
    assert token != cli._guest_cookie("https://another.test/api/v1/jobs")
