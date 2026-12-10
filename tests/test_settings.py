"""平台配置：派生路径、环境变量覆盖、sqlite 默认 DSN。"""

from __future__ import annotations

from pathlib import Path

from wind_modeling.settings import Settings


def test_default_paths(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    assert settings.uploads_dir == tmp_path / "uploads"
    assert settings.results_dir == tmp_path / "results"
    assert settings.job_upload_dir("J1") == tmp_path / "uploads" / "J1"
    assert settings.resolved_database_url.startswith("sqlite+pysqlite:///")
    settings.ensure_dirs()
    assert (tmp_path / "uploads").is_dir()
    assert (tmp_path / "results").is_dir()
    assert (tmp_path / "logs").is_dir()


def test_explicit_database_url_wins(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, database_url="postgresql+psycopg://u:p@h/db")
    assert settings.resolved_database_url == "postgresql+psycopg://u:p@h/db"


def test_env_override(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("WIND_MODELING_DATA_DIR", str(tmp_path / "alt"))
    monkeypatch.setenv("WIND_MODELING_PORT", "9123")
    settings = Settings()
    assert settings.data_dir == tmp_path / "alt"
    assert settings.port == 9123


def test_root_path_normalized() -> None:
    assert Settings(root_path="modeling/").root_path == "/modeling"
    assert Settings(root_path="").root_path == ""


def test_public_dict_has_no_secret(tmp_path: Path) -> None:
    payload = Settings(data_dir=tmp_path).public_dict()
    assert "password" not in str(payload)
    assert payload["database"].startswith("sqlite")