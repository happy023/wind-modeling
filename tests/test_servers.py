"""modeling.servers.yaml 加载。"""

from __future__ import annotations

from pathlib import Path

import pytest

from wind_modeling.servers import load_servers, list_modeling_servers


def test_load_servers_yaml(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = tmp_path / "modeling.servers.yaml"
    cfg.write_text(
        """
default: a
servers:
  a:
    label: Alpha
    host: 10.0.0.1
    user: root
    password: secret
    wt_home: /ptc/Windchill
  b:
    host: 10.0.0.2
    user: admin
    password: x
    wt_home: C:/ptc/Windchill
    os: windows
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("WIND_MODELING_SERVERS", str(cfg))
    loaded = load_servers()
    assert loaded.default == "a"
    assert loaded.get().host == "10.0.0.1"
    assert loaded.get("b").os == "windows"
    pub = list_modeling_servers()
    assert pub["ok"] is True
    assert pub["servers"][0]["password"] == "***"
    session = loaded.get("a").to_session(
        model_classes=["ext.app.Foo"],
        local_root="/tmp/up",
        local_base="/tmp/dist",
    )
    assert session.hostname == "10.0.0.1"
    assert session.model_classes == ["ext.app.Foo"]


def test_wc_versions_inferred_from_wt_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = tmp_path / "modeling.servers.yaml"
    cfg.write_text(
        """
servers:
  wc11:
    host: 10.0.0.1
    user: root
    password: x
    wt_home: /ptc/Windchill_11.0/Windchill
  wc10:
    host: 10.0.0.2
    user: admin
    password: x
    wt_home: C:/ptc/Windchill_10.2/Windchill
    os: windows
  multi:
    host: 10.0.0.3
    user: root
    password: x
    wt_home: /ptc/Windchill_12.1/Windchill
    wc_versions: ["12.0", "12.1"]
  unknown:
    host: 10.0.0.4
    user: root
    password: x
    wt_home: /opt/windchill
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("WIND_MODELING_SERVERS", str(cfg))
    loaded = load_servers()
    assert loaded.get("wc11").wc_versions == ("11.0",)
    assert loaded.get("wc10").wc_versions == ("10.2",)
    assert loaded.get("multi").wc_versions == ("12.0", "12.1")
    assert loaded.get("unknown").wc_versions == ("*",)  # 推断不出则通配
    assert loaded.get("wc10").concurrency == 1
    assert loaded.get("wc11").kind == "ssh"


def test_local_server_detects_jdk_version(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    jdk = tmp_path / "jdk8"
    jdk.mkdir()
    (jdk / "release").write_text('JAVA_VERSION="1.8.0_462"\n', encoding="utf-8")
    toolkit = tmp_path / "kit"
    toolkit.mkdir()
    cfg = tmp_path / "modeling.servers.yaml"
    cfg.write_text(
        """
servers:
  local-wc11:
    kind: local
    label: 云端 WC11 离线建模机
    toolkit_root: ./kit
    java_home: ./jdk8
    wc_versions: ["11.0"]
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("WIND_MODELING_SERVERS", str(cfg))
    loaded = load_servers()
    assert loaded.get("local-wc11").jdk_version == "1.8.0_462"
    pub = list_modeling_servers()
    assert pub["servers"][0]["jdk_version"] == "1.8.0_462"
    assert pub["servers"][0]["label"] == "云端 Windchill 11 建模工具包"
