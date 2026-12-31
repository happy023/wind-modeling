"""本机离线工具包（kind=local）：yaml、同步、执行后端。"""

from __future__ import annotations

import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from wind_modeling.core.job import JobStep
from wind_modeling.core.worker import WorkerKind
from wind_modeling.db import Database, create_database
from wind_modeling.db.repositories import WorkerRepository
from wind_modeling.execution.backend import ExecutionTask
from wind_modeling.execution.local_backend import LocalExecutionBackend, toolkit_is_ready
from wind_modeling.servers import load_servers


def _write_toolkit(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "modeling.ps1").write_text("# stub\n", encoding="utf-8")
    tools = root / "windchill" / "bin"
    tools.mkdir(parents=True, exist_ok=True)
    (tools / "tools.xml").write_text("<project/>\n", encoding="utf-8")
    jdk = root / "jdk1.8" / "bin"
    jdk.mkdir(parents=True, exist_ok=True)
    (jdk / "javac.exe").write_bytes(b"")
    return root


def test_load_local_server_yaml(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    toolkit = _write_toolkit(tmp_path / "windchill-model-toolkit-11")
    cfg = tmp_path / "modeling.servers.yaml"
    cfg.write_text(
        f"""
servers:
  local-wc11:
    kind: local
    label: Local WC11
    toolkit_root: {toolkit.as_posix()}
    wc_versions: ["11.0"]
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("WIND_MODELING_SERVERS", str(cfg))
    loaded = load_servers()
    server = loaded.get("local-wc11")
    assert server.kind == "local"
    assert server.is_local
    assert Path(server.toolkit_root) == toolkit
    assert server.wt_home.replace("\\", "/").endswith("/windchill")
    assert server.wc_versions == ("11.0",)
    assert server.os == "windows"
    pub = server.to_public_dict()
    assert pub["kind"] == "local"
    assert pub["toolkit_root"]


def test_load_local_requires_toolkit_root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = tmp_path / "modeling.servers.yaml"
    cfg.write_text(
        """
servers:
  bad:
    kind: local
    label: Bad
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("WIND_MODELING_SERVERS", str(cfg))
    with pytest.raises(ValueError, match="toolkit_root"):
        load_servers()


def test_infer_version_from_toolkit_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    toolkit = _write_toolkit(tmp_path / "windchill-model-toolkit-12.1")
    cfg = tmp_path / "modeling.servers.yaml"
    cfg.write_text(
        f"""
servers:
  local12:
    kind: local
    toolkit_root: {toolkit.as_posix()}
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("WIND_MODELING_SERVERS", str(cfg))
    assert load_servers().get("local12").wc_versions == ("12.1",)


@pytest.fixture()
def db(tmp_path: Path) -> Database:
    database = create_database(f"sqlite+pysqlite:///{(tmp_path / 'wm.db').as_posix()}")
    yield database
    database.dispose()


def test_sync_managed_local_worker(db: Database, tmp_path: Path) -> None:
    toolkit = _write_toolkit(tmp_path / "kit")
    server = SimpleNamespace(
        id="local-wc11",
        kind="local",
        label="本机",
        wt_home=str(toolkit / "windchill"),
        toolkit_root=str(toolkit),
        wc_versions=("11.0",),
        os="windows",
        concurrency=1,
        enabled=True,
        display_label=lambda: "本机",
    )
    workers = WorkerRepository()
    with db.write_session() as session:
        result = workers.sync_managed(session, servers=[server])
    assert result["created"] == ["local-wc11"]
    with db.read_session() as session:
        row = workers.get_by_source_key(session, "local:local-wc11")
        assert row is not None
        assert row.kind == WorkerKind.LOCAL.value
        assert row.wt_home.endswith("windchill")
        assert row.note.startswith("本机工具包")


def test_toolkit_is_ready(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    toolkit = _write_toolkit(tmp_path / "kit")
    monkeypatch.setattr("wind_modeling.execution.local_backend._WINDOWS", True)
    ok, reason = toolkit_is_ready(toolkit)
    assert ok and reason == ""
    monkeypatch.setattr("wind_modeling.execution.local_backend._WINDOWS", False)
    ok, reason = toolkit_is_ready(toolkit)
    assert not ok
    assert "ant" in reason
    ant = toolkit / "windchill/ant/bin/ant"
    ant.parent.mkdir(parents=True)
    ant.touch()
    (toolkit / "jdk1.8/bin/javac").touch()
    assert toolkit_is_ready(toolkit) == (True, "")


def test_toolkit_is_ready_extracted_runtime(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    toolkit = _write_toolkit(tmp_path / "windchill-model-toolkit-11")
    (toolkit / "runtime").mkdir()
    (toolkit / "jdk1.8/bin/java.exe").touch()
    monkeypatch.setattr("wind_modeling.execution.local_backend._WINDOWS", True)
    assert toolkit_is_ready(toolkit, str(toolkit / "jdk1.8")) == (True, "")


class _Callbacks:
    def __init__(self) -> None:
        self.steps: list[str] = []
        self.logs: list[tuple[str, str]] = []
        self.finished: list[dict] = []

    def on_step(self, job_id: str, step: JobStep) -> None:
        self.steps.append(step.value)

    def on_log(self, job_id: str, level: str, message: str, step=None) -> None:
        self.logs.append((level, message))

    def on_finished(self, job_id: str, *, ok: bool, error=None, step="", cleanup_warning=None) -> None:
        self.finished.append({"ok": ok, "error": error, "step": step})

    def on_lost(self, job_id: str, *, reason: str) -> None:
        self.finished.append({"ok": False, "error": reason, "step": "lost"})


@pytest.mark.parametrize("layout", ["legacy", "runtime", "zip"])
def test_local_backend_runs_and_collects(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, layout: str) -> None:
    toolkit = _write_toolkit(tmp_path / "kit")
    upload = tmp_path / "upload"
    upload.mkdir()
    (upload / "Foo.java").write_text(
        "package ext.app;\npublic class Foo {}\n", encoding="utf-8"
    )
    result_dir = tmp_path / "result"
    portable = layout != "legacy"

    if layout == "runtime":
        (toolkit / "runtime").mkdir()
        (toolkit / "runtime" / "marker.txt").write_text("runtime", encoding="utf-8")
        (toolkit / "jdk1.8/bin/java.exe").touch()
    elif layout == "zip":
        (toolkit / "runtime.zip").write_bytes(b"test archive")
        (toolkit / "jdk1.8/bin/java.exe").touch()
    captured: dict[str, object] = {}

    def fake_popen(cmd, **kwargs):
        captured["cmd"] = cmd
        work = Path(kwargs["cwd"])
        assert work != toolkit
        if layout == "runtime":
            assert (work / "runtime" / "marker.txt").read_text(encoding="utf-8") == "runtime"
            assert (work / "inputs/0/Foo.java").read_bytes() == (upload / "Foo.java").read_bytes()
        elif layout == "zip":
            assert (work / "runtime.zip").read_bytes() == b"test archive"
            assert (work / "inputs/0/Foo.java").read_bytes() == (upload / "Foo.java").read_bytes()
        output = work / ("output" if portable else "dist")
        dist = output / "codebase" / "ext" / "app"
        dist.mkdir(parents=True, exist_ok=True)
        (dist / "Foo.ClassInfo.ser").write_bytes(b"ser")
        (dist / "Foo.class").write_bytes(b"cls")
        sql = output / "db" / "sql3" / "ext" / "app"
        sql.mkdir(parents=True, exist_ok=True)
        (sql / "create_Foo_Table.sql").write_text("-- sql\n", encoding="utf-8")

        class Proc:
            def __init__(self) -> None:
                self.stdout = iter(["OK -> dist\\\n"])
                self._code = 0

            def poll(self):
                return self._code

            def wait(self):
                return self._code

            def terminate(self):
                self._code = -1

        return Proc()

    monkeypatch.setattr("wind_modeling.execution.local_backend._WINDOWS", True)
    monkeypatch.setattr("wind_modeling.execution.local_backend.subprocess.Popen", fake_popen)

    server = SimpleNamespace(
        kind="local",
        toolkit_root=str(toolkit),
        java_home=str(toolkit / "jdk1.8") if portable else "",
        wt_home=str(toolkit / "windchill"),
    )
    callbacks = _Callbacks()
    backend = LocalExecutionBackend(
        callbacks=callbacks,
        resolve_server=lambda worker_id: server,
    )
    task = ExecutionTask(
        job_id="job1",
        worker_id="w1",
        worker_kind="local",
        wc_version="11.0",
        model_classes=("ext.app.Foo",),
        upload_dir=str(upload),
        result_dir=str(result_dir),
    )

    import asyncio

    asyncio.run(backend.submit(task))
    for _ in range(50):
        if callbacks.finished:
            break
        time.sleep(0.05)

    assert callbacks.finished
    assert callbacks.finished[0]["ok"] is True
    assert (result_dir / "codebase" / "ext" / "app" / "Foo.ClassInfo.ser").is_file()
    assert (result_dir / "db" / "sql3" / "ext" / "app" / "create_Foo_Table.sql").is_file()
    assert JobStep.GENERATE.value in callbacks.steps
    cmd = captured["cmd"]
    assert isinstance(cmd, list)
    assert "-Command" in cmd
    assert "-File" not in cmd
    command = cmd[cmd.index("-Command") + 1]
    assert "-ModelJava @(" in command
    assert "Foo.java" in command
    assert not (toolkit / "dist").exists()
    assert not (toolkit / "output").exists()
    if portable:
        assert "-JDK " in command
