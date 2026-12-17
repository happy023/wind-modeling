"""linux_toolkit：UnPersistable 无建表 SQL 时仍应收齐 Persistable 产物。"""

from __future__ import annotations

from pathlib import Path

import pytest


def _touch(path: Path, data: bytes = b"x") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def test_optional_sql_for_unpersistable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from wind_modeling.execution import linux_toolkit as lt

    root = tmp_path / "kit"
    (root / "windchill").mkdir(parents=True)
    (root / "jdk1.8" / "bin").mkdir(parents=True)

    upload = tmp_path / "upload"
    upload.mkdir()
    sources = []
    for name in ("Foo.java", "FooIdentity.java"):
        p = upload / name
        p.write_text(f"package ext.app;\npublic class {name[:-5]} {{}}\n", encoding="utf-8")
        sources.append(p)

    def fake_run(cmd, **kwargs):
        # ant 两次：class / sql_script；在第一次后准备产物树
        wt = Path(kwargs["cwd"])
        rel = Path("ext/app")
        for cls in ("Foo", "FooIdentity"):
            _touch(wt / "src" / rel / f"{cls}.java")
            _touch(wt / "src_gen" / rel / f"_{cls}.java")
            _touch(wt / "codebase" / rel / f"{cls}.class")
            _touch(wt / "codebase" / rel / f"_{cls}.class")
            _touch(wt / "codebase" / rel / f"{cls}.ClassInfo.ser")
        _touch(wt / "db/sql3" / rel / "create_Foo_Table.sql", b"-- sql\n")
        # FooIdentity：GenAsUnPersistable，无 create_*_Table.sql
        return type("R", (), {"returncode": 0})()

    monkeypatch.setattr(lt.subprocess, "run", fake_run)
    monkeypatch.setattr(lt.shutil, "rmtree", lambda *a, **k: None)

    # 跳过 cp -a 工具包拷贝：直接造 TemporaryDirectory 内容太重，改为 stub build 前置
    real_td = lt.tempfile.TemporaryDirectory

    class _FakeTmp:
        def __init__(self, dir=None):
            self.name = str(tmp_path / "work")
            Path(self.name, "windchill").mkdir(parents=True, exist_ok=True)

        def __enter__(self):
            return self.name

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(lt.tempfile, "TemporaryDirectory", _FakeTmp)
    monkeypatch.setattr(lt, "_sweep_stale_worktrees", lambda root: None)
    monkeypatch.setattr(lt, "_install_sigterm_handler", lambda: None)

    # cp -a 被 fake_run 之外的第一次 subprocess.run 调用；一并吞掉
    calls = {"n": 0}

    def run_dispatch(cmd, **kwargs):
        calls["n"] += 1
        if calls["n"] == 1:
            # cp -a windchill
            return type("R", (), {"returncode": 0})()
        return fake_run(cmd, **kwargs)

    monkeypatch.setattr(lt.subprocess, "run", run_dispatch)

    lt.build(root, sources, encoding="utf-8")

    dist = root / "dist"
    assert (dist / "codebase/ext/app/Foo.ClassInfo.ser").is_file()
    assert (dist / "codebase/ext/app/FooIdentity.ClassInfo.ser").is_file()
    assert (dist / "db/sql3/ext/app/create_Foo_Table.sql").is_file()
    assert not (dist / "db/sql3/ext/app/create_FooIdentity_Table.sql").exists()
