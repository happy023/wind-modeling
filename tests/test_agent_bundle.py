"""Agent 单文件分发：配置归一化与 zip 打包。"""

from __future__ import annotations

import json
import zipfile
from io import BytesIO
from pathlib import Path

import pytest

from wind_modeling.worker_agent.bundle import (
    available_binaries,
    build_bundle_zip,
    normalize_agent_config,
    resolve_binary,
)


def test_normalize_agent_config():
    cfg = normalize_agent_config(
        {
            "hub_url": " ws://h/api/v1/agent/ws ",
            "code": "WM-TEST",
            "name": "n1",
            "wc_versions": "11.0, 12.0",
            "wt_home": "/ptc/Windchill",
            "ssh_host": "127.0.0.1",
            "ssh_user": "root",
            "ssh_password": "x",
            "ssh_port": "2222",
        }
    )
    assert cfg["hub_url"].startswith("ws://")
    assert cfg["pending_code"] == "WM-TEST"
    assert cfg["wc_versions"] == ["11.0", "12.0"]
    assert cfg["ssh"]["port"] == 2222
    assert cfg["ssh"]["password"] == "x"


def test_build_bundle_zip(tmp_path: Path):
    agent = tmp_path / "agent"
    agent.mkdir()
    binary = agent / "wm-worker-windows-amd64.exe"
    binary.write_bytes(b"MZ-fake-binary")

    payload, name = build_bundle_zip(
        data_dir=tmp_path,
        platform="windows",
        config=normalize_agent_config(
            {
                "hub_url": "ws://h/api/v1/agent/ws",
                "code": "WM-A",
                "name": "box",
                "wt_home": "/wt",
            }
        ),
    )
    assert name == "wm-agent-windows.zip"
    with zipfile.ZipFile(BytesIO(payload)) as zf:
        names = set(zf.namelist())
        assert names == {"config.json", "start.bat", "wm-worker.exe"}
        cfg = json.loads(zf.read("config.json"))
        assert cfg["pending_code"] == "WM-A"
        assert zf.read("wm-worker.exe") == b"MZ-fake-binary"


def test_missing_binary(tmp_path: Path):
    assert resolve_binary(tmp_path, "windows") is None
    status = available_binaries(tmp_path)
    assert status["platforms"]["windows"]["available"] is False
    with pytest.raises(FileNotFoundError):
        build_bundle_zip(
            data_dir=tmp_path,
            platform="windows",
            config={"hub_url": "ws://x", "pending_code": "c", "name": "n", "wt_home": "/w", "ssh": {}},
        )


def test_resolve_binary_short_name(tmp_path: Path):
    agent = tmp_path / "agent"
    agent.mkdir()
    (agent / "wm-worker.exe").write_bytes(b"MZ")
    assert resolve_binary(tmp_path, "windows").name == "wm-worker.exe"
