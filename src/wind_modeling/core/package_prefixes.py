"""远程包前缀清理：校验、归一化、展开到 WT_HOME 下四棵安全子树。

只允许删除::

    {WT_HOME}/{src|src_gen|codebase|db/sql3}/{prefix}

禁止空前缀、``..``、绝对路径等，避免误删整棵 Windchill。
"""

from __future__ import annotations

import json
import re
from typing import Iterable, Sequence

__all__ = [
    "CLEAN_ROOTS",
    "DEFAULT_CLEANUP_PREFIXES",
    "MAX_PREFIXES",
    "MAX_PREFIX_LEN",
    "PackagePrefixError",
    "normalize_package_prefix",
    "normalize_package_prefixes",
    "package_dir_rel_paths",
    "prefixes_from_json",
    "prefixes_to_json",
]

CLEAN_ROOTS: tuple[str, ...] = ("src", "src_gen", "codebase", "db/sql3")
DEFAULT_CLEANUP_PREFIXES: tuple[str, ...] = ("ext", "com/example")
MAX_PREFIXES = 50
MAX_PREFIX_LEN = 200

_SEGMENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class PackagePrefixError(ValueError):
    """包前缀不合法。"""


def normalize_package_prefix(raw: str) -> str:
    """归一化并校验单条前缀；非法则抛 :class:`PackagePrefixError`。"""
    original = str(raw or "").strip()
    text = original.replace("\\", "/")
    if text.startswith("/") or re.match(r"^[A-Za-z]:", original):
        raise PackagePrefixError(f"禁止绝对路径: {raw}")
    # 必须先拦截 ``..``，再把 Java 包名里的 ``.`` 换成 ``/``，否则 ``../x`` 会被洗成 ``x``
    if ".." in text:
        raise PackagePrefixError(f"禁止父目录引用: {raw}")
    text = text.replace(".", "/")
    while "//" in text:
        text = text.replace("//", "/")
    text = text.strip("/")
    if not text:
        raise PackagePrefixError("包前缀不能为空")
    if len(text) > MAX_PREFIX_LEN:
        raise PackagePrefixError(f"包前缀过长（>{MAX_PREFIX_LEN}）: {text[:40]}…")
    segments = text.split("/")
    for segment in segments:
        if segment in ("", ".", ".."):
            raise PackagePrefixError(f"非法路径段: {text}")
        if not _SEGMENT_RE.match(segment):
            raise PackagePrefixError(
                f"包前缀段仅允许字母数字下划线，且须以字母或下划线开头: {text}"
            )
    # 禁止恰好等于清理根目录名（否则会删掉整棵 src 等）
    if text in CLEAN_ROOTS:
        raise PackagePrefixError(f"禁止使用清理根目录名作为前缀: {text}")
    return text


def normalize_package_prefixes(raw: Iterable[str]) -> list[str]:
    """批量归一化；去重保序；超上限报错。"""
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        prefix = normalize_package_prefix(item)
        if prefix in seen:
            continue
        seen.add(prefix)
        out.append(prefix)
    if len(out) > MAX_PREFIXES:
        raise PackagePrefixError(f"包前缀最多 {MAX_PREFIXES} 条")
    return out


def package_dir_rel_paths(prefixes: Sequence[str]) -> list[str]:
    """展开为相对 WT_HOME 的目录路径（已校验前缀）。"""
    normalized = normalize_package_prefixes(prefixes)
    paths: list[str] = []
    for prefix in normalized:
        for root in CLEAN_ROOTS:
            paths.append(f"{root}/{prefix}")
    return list(dict.fromkeys(paths))


def prefixes_from_json(raw: str | None) -> list[str]:
    """解析 site_settings 存的 JSON 数组（允许空数组表示管理员清空）。"""
    text = (raw or "").strip()
    if not text:
        raise PackagePrefixError("包前缀配置为空")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise PackagePrefixError(f"包前缀配置不是合法 JSON: {exc}") from exc
    if not isinstance(data, list):
        raise PackagePrefixError("包前缀配置必须是 JSON 数组")
    return normalize_package_prefixes(str(item) for item in data)


def prefixes_to_json(prefixes: Sequence[str]) -> str:
    return json.dumps(normalize_package_prefixes(prefixes), ensure_ascii=False)
