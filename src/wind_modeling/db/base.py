"""SQLAlchemy 声明基类与跨库可移植的公共列类型。

**为什么自定义 ``UtcDateTime``**：SQLite 的 ``DATETIME`` 存不出时区，读回来是
naive datetime；MySQL 的 ``DATETIME`` 默认秒级精度。这里统一在绑定期/取回期
把时间归一到 UTC aware datetime，仓储层与领域层就再也不用关心方言差异。
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import DateTime, JSON, String
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.types import TypeDecorator

__all__ = ["Base", "UtcDateTime", "JSONColumn", "ID_LEN", "utcnow", "to_ms", "from_ms"]


class Base(DeclarativeBase):
    """所有 ORM 模型的基类。"""


#: 业务 ID 统一 ULID（26 位 Crockford Base32）
ID_LEN = 26


class UtcDateTime(TypeDecorator):
    """时区安全的 datetime：写入与读出统一为 UTC aware。"""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):  # noqa: D102 - TypeDecorator 协议
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def process_result_value(self, value, dialect):  # noqa: D102
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)


#: JSON 列：SQLite→TEXT / PG→JSON / MySQL→JSON，统一按 dict、list 读写，
#: 绝不在 SQL 里对 JSON 内部做检索（可移植性红线）。
JSONColumn = JSON


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def to_ms(value: datetime | None) -> int | None:
    """datetime → epoch 毫秒（队列排序用，避免 MySQL 秒级精度坑）。"""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return int(value.timestamp() * 1000)


def from_ms(value: int | None) -> datetime | None:
    if value is None:
        return None
    return datetime.fromtimestamp(value / 1000.0, tz=timezone.utc)


def id_column(**kwargs):
    return String(ID_LEN, primary_key=True, **kwargs)