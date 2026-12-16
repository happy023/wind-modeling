"""generate_code 必须把 session encoding 写进 ant -Dclass.encoding。"""

from __future__ import annotations

from wind_modeling.engine import steps as engine_steps


class _FakeExecutor:
    platform = "linux"

    def __init__(self, *args, **kwargs):
        self.commands: list[str] = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute_command(self, command, timeout=None):
        self.commands.append(command)
        return True, "BUILD SUCCESSFUL"

    def execute_commands(self, commands):
        self.commands.extend(commands)
        # 正向确认契约：每条 ant 命令的输出须含 BUILD SUCCESSFUL
        return [(True, "BUILD SUCCESSFUL")] * len(commands)

    def execute_windchill(self, commands, timeout=None):
        self.commands.extend(commands)
        return True, "BUILD SUCCESSFUL\n" * len(commands)


def test_generate_uses_gbk_encoding(monkeypatch) -> None:
    fake = _FakeExecutor()
    monkeypatch.setattr(engine_steps, "SmartWindchillExecutor", lambda *a, **k: fake)

    ok, err = engine_steps.generate_code(
        model_classes=["ext.app.Foo"],
        ssh_config={
            "hostname": "h",
            "username": "u",
            "password": "p",
            "port": 22,
            "timeout": 30,
            "platform": "linux",
        },
        modeling_config={
            "wt_home": "/ptc/Windchill",
            "local_root": ".",
            "local_base": ".",
            "encoding": "gbk",
        },
    )
    assert ok is True and err is None
    ant_cmds = [c for c in fake.commands if "tools.xml" in c]
    assert ant_cmds
    assert all("-Dclass.encoding=GBK" in c for c in ant_cmds)
    assert all("-Dclass.encoding=UTF-8" not in c for c in ant_cmds)
