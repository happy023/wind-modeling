import pytest

from wind_modeling.execution.check_scope import verify
from wind_modeling.execution.local_backend import over_budget, scope_command
from wind_modeling.settings import Settings


def test_security_config(monkeypatch):
    monkeypatch.setenv("WIND_MODELING_SECURITY__USER__RUNNING", "4")
    monkeypatch.setenv("WIND_MODELING_SECURITY__GUEST__FILE_KIB", "128")
    policy = Settings(_env_file=None).security
    assert policy.user.running == 4
    assert policy.user.day == 100
    assert policy.guest.file_kib == 128
    assert policy.remote_access == "admin"
    monkeypatch.setenv("WIND_MODELING_SECURITY__DISK_STOP", "50")
    with pytest.raises(ValueError):
        Settings(_env_file=None)


def test_scope_requires_effective_limits(tmp_path):
    cmd = scope_command(["bash", "modeling.sh"], Settings(_env_file=None).security, 90)
    assert "RuntimeMaxSec=90s" in cmd and "TasksMax=256" in cmd
    (tmp_path / "cpu.max").write_text("200000 100000")
    (tmp_path / "memory.max").write_text(str(2048 * 1024**2))
    (tmp_path / "pids.max").write_text("256")
    verify(tmp_path, 200, 2048, 256)
    (tmp_path / "cpu.max").write_text("max 100000")
    with pytest.raises(RuntimeError):
        verify(tmp_path, 200, 2048, 256)
    assert not over_budget(tmp_path, 1)
    (tmp_path / "large").write_bytes(bytes(1024**2))
    assert over_budget(tmp_path, 1)


def test_security_example_matches_policy():
    from pathlib import Path
    from wind_modeling.guard_settings import Security

    example = Path(__file__).resolve().parents[1] / "deploy/security.env.example"
    assert Settings(_env_file=example).security == Security()


def test_worker_scope():
    from types import SimpleNamespace
    from wind_modeling.guard_settings import Security

    policy = Security()
    worker = SimpleNamespace(kind="local", id="worker")
    assert policy.allows(worker, "guest", None)
    worker.kind = "ssh"
    assert not policy.allows(worker, "guest", None)
    policy.worker_users[worker.id] = ["alice"]
    assert policy.allows(worker, "user", "alice")
    assert not policy.allows(worker, "user", "other")
    assert policy.allows(worker, "admin", "admin")


def test_legacy_scope(tmp_path):
    from wind_modeling.execution.check_scope import verify_v1

    policy = Settings(_env_file=None).security
    policy.legacy_system_scope = True
    cmd = scope_command(["true"], policy, 90)
    assert "--user" not in cmd and "timeout" in cmd
    lines = ["1:cpu,cpuacct:/test", "2:memory:/test", "3:pids:/test"]
    for key, value in {"cpu/cpu.cfs_quota_us": 100000, "cpu/cpu.cfs_period_us": 100000,
                       "memory/memory.limit_in_bytes": 640 * 1024**2, "pids/pids.max": 128}.items():
        controller, name = key.split("/")
        folder = tmp_path / controller / "test"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(str(value))
    verify_v1(lines, tmp_path, 100, 640, 128)
    with pytest.raises(RuntimeError):
        verify_v1(lines, tmp_path, 100, 512, 128)
