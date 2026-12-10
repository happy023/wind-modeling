"""数据库会话工厂。

方言差异**只允许出现在本文件**，仓储层一律用 ORM 表达式（见
``docs/ARCHITECTURE.md`` 的可移植性红线）。

SQLite 需要三件事才能在并发下正常工作：
1. ``journal_mode=WAL`` —— 读写不互相阻塞（Web 请求读 + 调度器写）；
2. ``busy_timeout`` —— 写冲突时等待而不是立刻抛 ``database is locked``；
3. ``check_same_thread=False`` —— 连接池会把连接交给不同线程使用。

另外本进程内的写事务用一把锁串行化：SQLite 本身只有单写者，与其撞锁重试，
不如排队，顺便保证「调度器是任务状态唯一写者」这条约定在代码层面成立。
"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from .base import Base

__all__ = ["Database", "create_database"]

_SQLITE_PREFIX = "sqlite"


def _is_sqlite(url: str) -> bool:
    return url.startswith(_SQLITE_PREFIX)


def _apply_sqlite_pragmas(engine: Engine) -> None:
    @event.listens_for(engine, "connect")
    def _set_pragma(dbapi_connection, _record) -> None:  # pragma: no cover - 驱动回调
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.execute("PRAGMA synchronous=NORMAL")
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=8000")
        finally:
            cursor.close()


class Database:
    """引擎 + 会话工厂。构造后调用 :meth:`create_all` 或 :mod:`.migrations`。"""

    def __init__(
        self,
        url: str,
        *,
        echo: bool = False,
        auto_migrate: bool = True,
    ) -> None:
        self.url = url
        self._is_sqlite = _is_sqlite(url)
        self._sqlite_path: Optional[Path] = self._extract_sqlite_path(url)
        self._write_lock = threading.RLock()
        self.engine = self._build_engine(url, echo=echo)
        self._factory = sessionmaker(bind=self.engine, expire_on_commit=False, future=True)
        if auto_migrate:
            from .migrations import upgrade

            upgrade(self)

    # ---- 构造 -------------------------------------------------------
    @staticmethod
    def _extract_sqlite_path(url: str) -> Optional[Path]:
        if not url.startswith(_SQLITE_PREFIX):
            return None
        _, _, tail = url.partition(":///")
        if not tail or tail == ":memory:":
            return None
        return Path(tail)

    def _build_engine(self, url: str, *, echo: bool) -> Engine:
        kwargs: dict = {"echo": echo, "future": True, "pool_pre_ping": True}
        if self._is_sqlite:
            kwargs["connect_args"] = {"check_same_thread": False, "timeout": 15}
        engine = create_engine(url, **kwargs)
        if self._is_sqlite:
            _apply_sqlite_pragmas(engine)
        return engine

    # ---- 属性 -------------------------------------------------------
    @property
    def dialect_name(self) -> str:
        return self.engine.dialect.name

    @property
    def sqlite_path(self) -> Optional[Path]:
        return self._sqlite_path

    # ---- 会话 -------------------------------------------------------
    @contextmanager
    def read_session(self) -> Iterator[Session]:
        """只读会话：异常回滚，不提交。"""
        session = self._factory()
        try:
            yield session
        finally:
            session.close()

    @contextmanager
    def write_session(self) -> Iterator[Session]:
        """写会话：进程内串行（RLock），正常退出提交，异常回滚。"""
        with self._write_lock:
            session = self._factory()
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise
            finally:
                session.close()

    # ---- 建表 / 迁移 ------------------------------------------------
    def create_all(self) -> None:
        Base.metadata.create_all(self.engine)

    def drop_all(self) -> None:
        Base.metadata.drop_all(self.engine)

    def dispose(self) -> None:
        self.engine.dispose()


def create_database(
    database_url: str,
    *,
    echo: bool = False,
    auto_migrate: bool = True,
) -> Database:
    """按 DSN 创建数据库门面。切库只需要换 ``WIND_MODELING_DATABASE_URL``。"""
    return Database(database_url, echo=echo, auto_migrate=auto_migrate)