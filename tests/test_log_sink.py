"""日志 sink：并发隔离 + 干净正文 + 不影响 stderr。"""

from __future__ import annotations

import threading

from wind_modeling.engine.logs import log, log_sink


def test_sink_receives_clean_message_without_level_tag(capsys) -> None:
    captured: list[tuple[str, str]] = []
    with log_sink(lambda level, message: captured.append((level, message))):
        log("目录准备完成", "success")
    assert captured == [("success", "目录准备完成")]
    # stderr 行为保持不变（独立脚本 / wc model 依赖它）
    assert "[OK] 目录准备完成" in capsys.readouterr().err


def test_no_sink_is_silent(capsys) -> None:
    log("纯 CLI 输出")
    assert "纯 CLI 输出" in capsys.readouterr().err


def test_sink_is_context_local_across_threads() -> None:
    results: dict[str, list[str]] = {}

    def worker(name: str) -> None:
        with log_sink(lambda level, message: results.setdefault(name, []).append(message)):
            log(f"{name}-1")
            log(f"{name}-2")

    threads = [threading.Thread(target=worker, args=(f"t{i}",)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(results) == ["t0", "t1", "t2", "t3"]
    for name, lines in results.items():
        assert lines == [f"{name}-1", f"{name}-2"]  # 不串台


def test_sink_reset_after_exit() -> None:
    captured: list[str] = []
    with log_sink(lambda level, message: captured.append(message)):
        log("内层")
    log("外层")
    assert captured == ["内层"]


def test_sink_exception_does_not_break_pipeline(capsys) -> None:
    def boom(level: str, message: str) -> None:
        raise RuntimeError("sink 挂了")

    with log_sink(boom):
        log("主流程继续", "info")
    assert "主流程继续" in capsys.readouterr().err