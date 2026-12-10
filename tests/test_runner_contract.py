"""回归测试：runner 与 ``wind_modeling.session`` 门面的调用契约。

背景：重构后曾出现两处契约不匹配，导致真实建模在 prepare 阶段直接失败：
  1. 把 ``ModelingSession`` 当位置参数传给引擎步骤 → ``object is not iterable``；
  2. 直连 ``engine.steps``，拿到 ``(ok, error)`` 元组却按 dict 解析 → ``tuple has no get``。

正确契约：**runner 只认 api 门面**——入参 session，返回 ``{"ok":…, "step":…}``。
"""

import pytest

from wind_modeling.session import ModelingSession, collect, generate, prepare, upload
from wind_modeling.core.job import JobStep
from wind_modeling.execution.runner import ModelingRunner, RunRequest, resolve_stage


def _session() -> ModelingSession:
    return ModelingSession(
        hostname="fake",
        username="tester",
        password="x",
        wt_home="/ptc/Windchill_11.0/Windchill",
        local_root="data/uploads",
        local_base="data/results",
        model_classes=["ext.app.Foo"],
    )


def test_resolve_stage_returns_api_facade() -> None:
    """resolve_stage 必须返回 api 门面函数（而不是 engine.steps 的裸函数）。"""
    assert resolve_stage(JobStep.PREPARE) is prepare
    assert resolve_stage(JobStep.UPLOAD) is upload
    assert resolve_stage(JobStep.GENERATE) is generate
    assert resolve_stage(JobStep.COLLECT) is collect


def test_resolve_stage_is_late_bound(monkeypatch) -> None:
    """后期绑定：替换 api 上的实现后，resolve_stage 立即生效。"""
    import wind_modeling.session as api

    monkeypatch.setattr(api, "prepare", lambda session: {"ok": True, "step": "prepare"})
    assert resolve_stage(JobStep.PREPARE) is api.prepare


def test_api_facade_normalizes_engine_return(monkeypatch) -> None:
    """门面把引擎的 (ok, error) 元组翻译成 dict —— runner 依赖这个约定。"""
    import wind_modeling.engine.steps as engine_steps

    calls: list[dict] = []

    def _fake(*args, **kwargs):
        calls.append(kwargs)
        return (False, "故意失败")

    monkeypatch.setattr(engine_steps, "prepare_directories", _fake)
    result = prepare(_session())

    assert result == {"ok": False, "step": "prepare", "error": "故意失败"}
    # 门面把 session 展开成引擎的三个关键字参数
    assert set(calls[0]) == {"model_classes", "ssh_config", "modeling_config"}
    assert calls[0]["model_classes"] == ["ext.app.Foo"]


def test_runner_uses_facade_contract(monkeypatch) -> None:
    """runner 每次以 session 为位置参数调用门面，并按 dict 解析返回值。"""
    import wind_modeling.session as api

    seen: list[ModelingSession] = []

    def _fake(session):
        seen.append(session)
        return {"ok": True, "step": "x"}

    for name in ("prepare", "upload", "generate", "collect", "cleanup", "cleanup_packages"):
        monkeypatch.setattr(api, name, _fake)

    result = ModelingRunner().run(
        RunRequest(
            job_id="J1",
            model_classes=("ext.app.Foo",),
            upload_dir="up",
            result_dir="dist",
            session=_session(),
        )
    )

    assert result.ok is True
    assert len(seen) == 5  # 四步 + cleanup（无前缀时不跑 cleanup_packages）
    assert all(item is not None for item in seen)


def test_runner_fills_session_model_classes_from_request(monkeypatch) -> None:
    """session 漏填 model_classes 时，runner 用 RunRequest 补上。"""
    import wind_modeling.session as api

    seen: list[list[str]] = []

    def _fake(session):
        seen.append(list(session.model_classes))
        return {"ok": True, "step": "x"}

    for name in ("prepare", "upload", "generate", "collect", "cleanup", "cleanup_packages"):
        monkeypatch.setattr(api, name, _fake)

    session = ModelingSession(
        hostname="fake",
        username="tester",
        password="x",
        wt_home="/ptc/Windchill_11.0/Windchill",
        model_classes=[],  # 模拟 Agent 旧 bug
    )
    result = ModelingRunner().run(
        RunRequest(
            job_id="J1",
            model_classes=("ext.app.Foo",),
            upload_dir="up",
            result_dir="dist",
            session=session,
        )
    )
    assert result.ok is True
    assert seen[0] == ["ext.app.Foo"]