"""Regression: local path helpers must use os.path (not bare os)."""

from __future__ import annotations

from pathlib import Path

from wind_modeling.engine.steps import WindchillSFTPDownloader, WindchillSFTPUploader


def test_uploader_expands_local_root(tmp_path: Path, monkeypatch) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))

    uploader = WindchillSFTPUploader(
        hostname="h",
        username="u",
        password="p",
        wt_home="/wt",
        local_root="~/models",
    )
    assert Path(uploader.local_root) == home / "models"


def test_downloader_expands_local_base(tmp_path: Path, monkeypatch) -> None:
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))

    downloader = WindchillSFTPDownloader(
        hostname="h",
        username="u",
        password="p",
        wt_home="/wt",
        local_base="~/out",
    )
    assert Path(downloader.local_base) == home / "out"
