"""有序唯一 ID（ULID，Crockford Base32）。

选 ULID 而非自增主键的理由：
- SQLite / PostgreSQL / MySQL 都能用同一套应用侧 ID，换库无迁移成本；
- 自带毫秒时间戳，天然按创建时间排序（便于分页与排障）；
- 无中心发号器，Agent 离线场景也能独立生成。

注意：同一毫秒内生成的多个 ID **不保证严格递增**（随机段占 80 位），
因此队列的严格先后顺序必须依赖数据库的自增列（``jobs.seq``），
不要依赖 ID 大小排序。
"""

from __future__ import annotations

import os
import time
from datetime import datetime, timezone

__all__ = [
    "ULID_LENGTH",
    "new_id",
    "short_id",
    "ulid",
    "ulid_timestamp",
    "is_ulid",
]

# Crockford Base32：去掉了 I / L / O / U，避免手抄与大小写混淆
_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_DECODE_MAP = {ch: i for i, ch in enumerate(_ALPHABET)}

_TIME_LEN = 10   # 48 位毫秒时间戳
_RANDOM_LEN = 16 # 80 位随机数
ULID_LENGTH = _TIME_LEN + _RANDOM_LEN


def _encode(value: int, length: int) -> str:
    chars = []
    for _ in range(length):
        chars.append(_ALPHABET[value & 0x1F])
        value >>= 5
    return "".join(reversed(chars))


def _decode(text: str) -> int:
    acc = 0
    for ch in text:
        acc = acc * 32 + _DECODE_MAP[ch]
    return acc


def ulid() -> str:
    """生成一个 26 位 ULID。"""
    timestamp = int(time.time() * 1000)
    randomness = int.from_bytes(os.urandom(10), "big")
    return _encode(timestamp, _TIME_LEN) + _encode(randomness, _RANDOM_LEN)


def new_id() -> str:
    """生成通用实体 ID（作业、Worker、注册码等）。"""
    return ulid()


def short_id(value: str, length: int = 8) -> str:
    """UI/日志用的短 ID（取尾部随机段，全局碰撞概率可忽略）。"""
    text = str(value or "")
    if len(text) <= length:
        return text
    return text[-length:].upper()


def is_ulid(value: str) -> bool:
    if not isinstance(value, str) or len(value) != ULID_LENGTH:
        return False
    return all(ch in _DECODE_MAP for ch in value.upper())


def ulid_timestamp(value: str) -> datetime:
    """从 ULID 还原创建时间（UTC）。非法输入抛 ``ValueError``。"""
    text = str(value or "").upper()
    if not is_ulid(text):
        raise ValueError(f"非法 ULID: {value!r}")
    ms = _decode(text[:_TIME_LEN])
    return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc)