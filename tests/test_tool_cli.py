"""?? CLI?list / ?????"""

from __future__ import annotations

from pathlib import Path

from wind_modeling.cli.modeling import main


def test_list_servers(tmp_path: Path, monkeypatch) -> None:
    yaml_path = tmp_path / "modeling.servers.yaml"
    yaml_path.write_text(
        """
default: lab
servers:
  lab:
    label: Lab
    host: 127.0.0.1
    user: root
    password: secret
    wt_home: /ptc/Windchill
    wc_versions: ["11.0"]
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("WIND_MODELING_SERVERS", str(yaml_path))
    assert main(["list", "--servers", str(yaml_path)]) == 0


def test_prepare_missing_server(tmp_path: Path) -> None:
    yaml_path = tmp_path / "modeling.servers.yaml"
    yaml_path.write_text("default: x\nservers: {}\n", encoding="utf-8")
    assert main(["prepare", "--servers", str(yaml_path), "--class", "ext.Foo"]) == 1
