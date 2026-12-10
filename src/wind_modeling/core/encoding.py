"""Java 源文件编码检测：仅支持 ``utf-8`` / ``gbk``。

提交与 Agent 本地复检共用同一规则，避免 Hub / 建模机各判各的。
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable, Literal, Optional, Sequence, Union

__all__ = [
    "SUPPORTED_ENCODINGS",
    "SourceEncoding",
    "EncodingError",
    "detect_bytes",
    "detect_java_files",
    "detect_java_dir",
    "normalize_encoding",
]

SUPPORTED_ENCODINGS = ("utf-8", "gbk")
SourceEncoding = Literal["utf-8", "gbk"]
_FileVote = Literal["utf-8", "gbk", "ambiguous"]


class EncodingError(ValueError):
    """上传源编码无法判定或不一致。"""


def normalize_encoding(value: Optional[str]) -> SourceEncoding:
    raw = (value or "utf-8").strip().lower().replace("_", "-")
    if raw in ("utf8", "utf-8"):
        return "utf-8"
    if raw in ("gbk", "cp936"):
        return "gbk"
    raise EncodingError(f"不支持的编码: {value!r}（仅 utf-8 / gbk）")


def detect_bytes(data: bytes) -> _FileVote:
    """判定单份字节的编码投票。

    - 纯 ASCII（UTF-8/GBK 皆可）→ ``ambiguous``，汇总时不单独否决
    - 合法 UTF-8 且含非 ASCII → ``utf-8``（即便 GBK 也能「解」出乱码）
    - 仅 GBK → ``gbk``
    - 皆不可 → 抛错
    """
    utf8_ok = _decodable(data, "utf-8")
    gbk_ok = _decodable(data, "gbk")
    if utf8_ok and _is_ascii(data):
        return "ambiguous"
    if utf8_ok:
        return "utf-8"
    if gbk_ok:
        return "gbk"
    raise EncodingError("既不是合法 UTF-8 也不是合法 GBK")


def detect_java_files(paths: Sequence[Union[str, Path]]) -> SourceEncoding:
    """多文件汇总；明确 utf-8 与 gbk 并存则报错。"""
    files = [Path(p) for p in paths]
    if not files:
        return "utf-8"

    utf8_hits: list[str] = []
    gbk_hits: list[str] = []
    bad: list[str] = []

    for path in files:
        try:
            data = path.read_bytes()
        except OSError as exc:
            bad.append(f"{path.name}: 读取失败（{exc}）")
            continue
        try:
            vote = detect_bytes(data)
        except EncodingError:
            bad.append(f"{path.name}: 无法识别为 UTF-8 或 GBK")
            continue
        if vote == "utf-8":
            utf8_hits.append(path.name)
        elif vote == "gbk":
            gbk_hits.append(path.name)

    if bad:
        raise EncodingError("；".join(bad))
    if utf8_hits and gbk_hits:
        raise EncodingError(
            "上传文件编码不一致："
            f"UTF-8（{', '.join(utf8_hits)}）与 GBK（{', '.join(gbk_hits)}）不能混传，"
            "请统一编码后重新提交"
        )
    if gbk_hits:
        return "gbk"
    return "utf-8"


def detect_java_dir(root: Union[str, Path], *, recursive: bool = True) -> SourceEncoding:
    """扫描目录下 ``*.java``（跳过临时/备份名），再汇总编码。"""
    root = Path(root)
    if not root.exists():
        return "utf-8"
    iterator: Iterable[Path] = root.rglob("*.java") if recursive else root.glob("*.java")
    paths: list[Path] = []
    for path in sorted(iterator):
        name = path.name
        if name.startswith((".", "~$")) or name.endswith((".bak", ".orig", ".tmp")):
            continue
        if path.is_file():
            paths.append(path)
    return detect_java_files(paths)


def _decodable(data: bytes, encoding: str) -> bool:
    try:
        data.decode(encoding)
        return True
    except UnicodeDecodeError:
        return False


def _is_ascii(data: bytes) -> bool:
    try:
        data.decode("ascii")
        return True
    except UnicodeDecodeError:
        return False
