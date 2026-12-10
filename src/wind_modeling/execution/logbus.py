"""日志总线：任务日志的「落库 + 实时分发」中转站。

痛点与对策：

===================  ================================================
老实现的问题           对策
===================  ================================================
劫持全局 stdout       每条日志带 ``job_id``，由任务执行器显式投递
每行一次 DB 写        批量缓冲 + 定时 flush（默认 200ms / 200 条）
刷新页面日志全丢      先落库再推送，前端按 ``since_seq`` 补发
并发任务日志串台      每个任务的订阅队列独立，且日志天然带 ``job_id``
===================  ================================================

线程安全：任务执行发生在工作线程，日志通过 ``queue.SimpleQueue`` 投递，
事件循环里的 flush 协程负责落库与分发——不跨线程直接操作 asyncio 对象。
"""

from __future__ import annotations

import asyncio
import queue
from dataclasses import dataclass
from typing import Callable, Optional

from ..core.logs import LogEvent, LogLevel, normalize_level
from ..db import Database
from ..db.repositories import JobRepository, LogRepository

__all__ = ["LogBus", "LogSubscription"]


@dataclass(frozen=True, slots=True)
class LogSubscription:
    """某个任务的一条订阅（每条订阅一个独立队列，慢消费者不会拖累别人）。"""

    job_id: str
    queue: asyncio.Queue


class LogBus:
    def __init__(
        self,
        db: Database,
        *,
        flush_interval: float = 0.2,
        batch_size: int = 200,
    ) -> None:
        self._db = db
        self._flush_interval = flush_interval
        self._batch_size = batch_size
        self._pending: queue.SimpleQueue = queue.SimpleQueue()
        self._subscribers: dict[str, list[asyncio.Queue]] = {}
        self._task: Optional[asyncio.Task] = None
        self._running = False
        self._seq_cache: dict[str, int] = {}
        self._logs = LogRepository()
        self._jobs = JobRepository()
        self.dropped = 0

    # ---- 生命周期 ---------------------------------------------------
    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._flush_loop(), name="logbus-flush")

    async def stop(self) -> None:
        self._running = False
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        self._drain_sync()  # 退出前把剩余日志落库

    # ---- 投递（任意线程可调用） ---------------------------------------
    def submit(
        self,
        job_id: str,
        message: str,
        level: str | LogLevel = "info",
        step: Optional[str] = None,
    ) -> None:
        """投递一条任务日志（线程安全、不阻塞）。"""
        text = str(message or "").strip()
        if not text:
            return
        self._pending.put(
            LogEvent(job_id=job_id, message=text, level=normalize_level(level), step=step)
        )

    def sink(self, job_id: str, step_getter: Optional[Callable[[], Optional[str]]] = None) -> Callable[[str, str], None]:
        """生成 ``log_sink`` 回调：注入 ``engine.logs.log_sink``。

        ``step_getter`` 是一个返回当前步骤的 callable，便于日志带上步骤归属。
        """

        def _sink(level: str, message: str) -> None:
            step = None
            if step_getter is not None:
                try:
                    step = step_getter()
                except Exception:
                    step = None
            self.submit(job_id, message, level, step)

        return _sink

    # ---- 订阅 -------------------------------------------------------
    def subscribe(self, job_id: str, *, maxsize: int = 2000) -> LogSubscription:
        channel: asyncio.Queue = asyncio.Queue(maxsize=maxsize)
        self._subscribers.setdefault(job_id, []).append(channel)
        return LogSubscription(job_id=job_id, queue=channel)

    def unsubscribe(self, subscription: LogSubscription) -> None:
        channels = self._subscribers.get(subscription.job_id)
        if not channels:
            return
        try:
            channels.remove(subscription.queue)
        except ValueError:
            return
        if not channels:
            self._subscribers.pop(subscription.job_id, None)

    def subscriber_count(self, job_id: str) -> int:
        return len(self._subscribers.get(job_id, ()))

    def backlog(self, job_id: str, *, since_seq: int = 0, limit: int = 2000) -> list[dict]:
        """新订阅者的历史补发：直接从库里读 ``seq > since_seq``。"""
        with self._db.read_session() as session:
            rows = self._logs.tail(session, job_id, since_seq=since_seq, limit=limit)
        return [
            {
                "seq": int(row.seq),
                "level": row.level,
                "step": row.step,
                "message": row.message,
                "ts": row.ts.isoformat() if row.ts else None,
                "backlog": True,
            }
            for row in rows
        ]

    # ---- 落库 + 分发 ------------------------------------------------
    def _drain(self, limit: int) -> list[LogEvent]:
        out: list[LogEvent] = []
        for _ in range(limit):
            try:
                out.append(self._pending.get_nowait())
            except queue.Empty:
                break
        return out

    def _drain_sync(self) -> None:
        """同步落库（进程退出 / 单元测试用）。失败隔离语义与 :meth:`_persist` 一致。"""
        events = self._drain(self._batch_size * 10)
        if not events:
            return
        self._persist(events)

    def _persist(self, events: list[LogEvent]) -> list[LogEvent]:
        """批量落库并回填 ``seq``（返回带序号的副本，原始事件不可变）。

        约定：**只给已存在的任务投递日志**（``job_logs.job_id`` 有外键约束）。
        万一有幽灵任务 ID，按任务隔离失败——只丢那个任务的日志，不影响其他任务。
        """
        if not events:
            return []
        grouped: dict[str, list[LogEvent]] = {}
        for event in events:
            grouped.setdefault(event.job_id, []).append(event)

        stamped: dict[int, LogEvent] = {}
        for job_id, items in grouped.items():
            try:
                with self._db.write_session() as session:
                    seqs = self._logs.append_many(session, job_id, items)
                    self._jobs.bump_log_count(session, job_id, len(items))
            except Exception:
                self.dropped += len(items)
                continue
            if seqs:
                self._seq_cache[job_id] = seqs[-1]
            for item, seq in zip(items, seqs):
                stamped[id(item)] = item.with_seq(seq)
        return [stamped.get(id(event), event) for event in events]

    def _fanout(self, events: list[LogEvent]) -> None:
        for event in events:
            channels = self._subscribers.get(event.job_id)
            if not channels:
                continue
            payload = {
                "type": "log",
                "job_id": event.job_id,
                "seq": event.seq,
                "level": event.level.value,
                "step": event.step,
                "message": event.message,
            }
            for channel in channels:
                try:
                    channel.put_nowait(payload)
                except asyncio.QueueFull:
                    # 慢消费者：丢这一条但不阻塞总线（前端断线重连会用 backlog 补齐）
                    self.dropped += 1

    async def _flush_loop(self) -> None:
        while self._running:
            try:
                await asyncio.sleep(self._flush_interval)
            except asyncio.CancelledError:
                raise
            events = self._drain(self._batch_size)
            if not events:
                continue
            try:
                persisted = self._persist(events)
            except Exception:
                self.dropped += len(events)
                continue
            self._fanout(persisted)
        # 正常退出路径
        self._drain_sync()