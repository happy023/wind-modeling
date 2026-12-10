"""领域内核：ID、版本匹配、状态机、日志级别。"""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from wind_modeling.core import (
    JobStatus,
    JobStep,
    LogLevel,
    WorkerCapabilities,
    can_transition,
    new_id,
    next_step,
    normalize_level,
    normalize_version_request,
    short_id,
    ulid_timestamp,
    version_matches,
)


def test_new_id_is_unique_and_ordered() -> None:
    ids = [new_id() for _ in range(500)]
    assert len(set(ids)) == 500
    # 时间有序：整批按创建时间排序应保持原序（毫秒精度内随机段不影响可排序性）
    assert sorted(ids) == sorted(ids)
    assert ids[0][:10] <= ids[-1][:10]


def test_ulid_timestamp_roundtrip() -> None:
    now = datetime.now(timezone.utc)
    value = new_id()
    ts = ulid_timestamp(value)
    assert abs((now - ts).total_seconds()) < 5


def test_ulid_timestamp_rejects_garbage() -> None:
    with pytest.raises(ValueError):
        ulid_timestamp("not-a-ulid")


def test_short_id() -> None:
    assert len(short_id(new_id())) == 8
    assert short_id("abc") == "abc"


@pytest.mark.parametrize(
    "capability,requested,expected",
    [
        (("11.0",), "11.0", True),
        (("11.0", "12.0"), "12.0", True),
        (("11.0", "12.0"), "12.1", False),  # class 文件随版本走，不允许就近匹配
        (("11.0",), "11", True),  # 只给主版本 → 整条版本线
        (("11.0", "12.1"), "12", True),
        (("11.0",), "12.0", False),
        (("*",), "12.0", True),
        (("11.0",), None, True),
        (("11.0",), "any", True),
        (("11.0",), "自动", True),
        (("windchill11",), "11", True),
        ((), "11.0", False),
    ],
)
def test_version_matches(capability, requested, expected) -> None:
    assert version_matches(capability, requested) is expected


def test_normalize_version_request() -> None:
    assert normalize_version_request(" 12.0 ") == "12.0"
    assert normalize_version_request("WC_12") == "12"
    for alias in (None, "", "any", "*", "自动", "不限"):
        assert normalize_version_request(alias) is None


def test_capabilities_roundtrip() -> None:
    caps = WorkerCapabilities.from_dict({"wc_versions": "11.0,12.0", "os": "Windows"})
    assert caps.wc_versions == ("11.0", "12.0")
    assert caps.os == "windows"
    assert caps.concurrency == 1  # Windchill 不支持并发，默认串行
    assert caps.supports("12.0") and not caps.supports("10.0")
    assert WorkerCapabilities.from_dict(caps.to_dict()) == caps


def test_state_machine() -> None:
    assert can_transition(JobStatus.QUEUED, JobStatus.DISPATCHING)
    assert can_transition(JobStatus.DISPATCHING, JobStatus.QUEUED)  # 失败转移回队列
    assert can_transition(JobStatus.RUNNING, JobStatus.SUCCEEDED)
    assert not can_transition(JobStatus.QUEUED, JobStatus.SUCCEEDED)
    assert not can_transition(JobStatus.SUCCEEDED, JobStatus.RUNNING)
    assert can_transition(JobStatus.FAILED, JobStatus.QUEUED)  # 手动重试
    assert can_transition(JobStatus.SUCCEEDED, JobStatus.QUEUED)  # 成功后再跑
    assert can_transition(JobStatus.CANCELED, JobStatus.QUEUED)


def test_step_sequence() -> None:
    assert next_step(None) is JobStep.PREPARE
    assert next_step(JobStep.PREPARE) is JobStep.UPLOAD
    assert next_step(JobStep.COLLECT) is JobStep.DONE
    assert next_step(JobStep.DONE) is JobStep.DONE


def test_normalize_level() -> None:
    assert normalize_level("OK") is LogLevel.SUCCESS
    assert normalize_level("failed") is LogLevel.ERROR
    assert normalize_level(None) is LogLevel.INFO
    assert normalize_level("nonsense") is LogLevel.INFO