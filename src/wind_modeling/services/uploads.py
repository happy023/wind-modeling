"""上传件落盘。

安全与健壮性要点：
- **路径清洗**：只保留文件名与相对目录，剥掉 ``..`` / 盘符 / 绝对路径根段，
  防目录穿越（``../../etc/passwd``、``/etc/passwd``、``C:\\Windows\\...``）；
- **拼接后 containment**：``safe_join`` 用 resolve + is_relative_to 双保险，
  任何清洗漏网的绝对路径/符号链接逃逸都会被拒绝；
- **配额**：文件数、单文件大小、单任务总量三道限制，全部来自 ``settings``；
- **完整性**：边写边算 ``sha256``，便于结果比对与问题排查；
- **失败清理**：任何一步失败都会清掉已写入的目录，不留垃圾。
"""

from __future__ import annotations

import hashlib
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional, Sequence

from ..core.errors import WindModelingError
from ..settings import Settings

__all__ = ["StoredFile", "UploadError", "sanitize_rel_path", "safe_join", "store_uploads"]


@dataclass(frozen=True, slots=True)
class StoredFile:
    """已落盘的上传件。"""

    rel_path: str
    size: int
    sha256: str = ""
    abs_path: Optional[Path] = None

_CHUNK = 1024 * 256
_UNSAFE_SEGMENTS = {"..", ".", ""}
_DRIVE_SEG_RE = re.compile(r"^[A-Za-z]:$")
_FAKEPATH_PREFIX_RE = re.compile(r"^[A-Za-z]:[\\/]fakepath[\\/]")


class UploadError(WindModelingError):
    """上传被拒绝（文件名非法、超限等）。"""


def sanitize_rel_path(raw: str) -> str:
    """把浏览器/协议传来的路径清洗成安全的相对 POSIX 路径。

    - ``C:\\fakepath\\Foo.java`` / ``/etc/passwd`` → ``Foo.java`` / ``etc/passwd``
      （绝对路径根段与盘符被剥掉，只留相对部分）
    - ``src/ext/app/Foo.java``（目录拖拽）→ 原样保留
    - ``../../secret.java`` → ``secret.java``
    - 含 ``:`` 的段（NTFS ADS / 盘符残留）一律拒绝
    """
    text = str(raw or "").strip().replace("\\", "/")
    if not text:
        raise UploadError("文件名为空")
    text = _FAKEPATH_PREFIX_RE.sub("", text)
    parts: list[str] = []
    for segment in text.split("/"):
        if segment in _UNSAFE_SEGMENTS:
            continue
        if _DRIVE_SEG_RE.match(segment) or segment == ":":
            continue
        if ":" in segment:
            raise UploadError(f"文件名含非法字符 ':'（可能是盘符或 NTFS 数据流）: {raw!r}")
        if segment.startswith("."):  # 隐藏文件与编辑器临时文件
            continue
        parts.append(segment)
    if not parts:
        raise UploadError(f"文件名不合法: {raw!r}")
    rel = "/".join(parts)
    if len(rel) > 480:
        raise UploadError(f"路径过长（{len(rel)} 字符）")
    return rel


def safe_join(root: Path, rel: str) -> Path:
    """把（已清洗的）相对路径拼到 root 下，并校验结果仍在 root 内。

    清洗函数可能漏掉新的绝对路径形态；本函数是最后一道防线：
    resolve 后用 ``is_relative_to`` 判定（带路径边界，非字符串前缀），
    越界（含符号链接逃逸）抛 :class:`UploadError`。
    """
    root_resolved = Path(root).resolve()
    target = (root_resolved / rel).resolve()
    if not target.is_relative_to(root_resolved):
        raise UploadError(f"路径越界: {rel}")
    return target


class _IncomingFile:
    """与框架无关的上传件描述（便于单测）。"""

    def __init__(self, filename: str, chunks: Iterable[bytes]) -> None:
        self.filename = filename
        self._chunks = chunks


def store_uploads(
    settings: Settings,
    job_id: str,
    uploads: Sequence[tuple[str, Iterable[bytes]]],
    *,
    allowed_suffixes: Optional[Sequence[str]] = None,
) -> list[StoredFile]:
    """把上传件写入 ``data/uploads/<job_id>/``，返回清单。

    :param uploads: ``[(原始文件名, 字节流迭代器), ...]``
    :raises UploadError: 超限 / 非法文件名 / 无有效文件
    """
    if not uploads:
        raise UploadError("没有收到任何文件")

    limits = settings
    if len(uploads) > limits.max_upload_files:
        raise UploadError(
            f"单任务最多上传 {limits.max_upload_files} 个文件，当前 {len(uploads)} 个"
        )

    root = settings.job_upload_dir(job_id)
    root.mkdir(parents=True, exist_ok=True)
    stored: list[StoredFile] = []
    total = 0

    try:
        for raw_name, chunks in uploads:
            rel = sanitize_rel_path(raw_name)
            if allowed_suffixes and not rel.lower().endswith(tuple(allowed_suffixes)):
                raise UploadError(f"不支持的文件类型: {rel}（仅支持 {', '.join(allowed_suffixes)}）")
            target = safe_join(root, rel)
            target.parent.mkdir(parents=True, exist_ok=True)

            digest = hashlib.sha256()
            size = 0
            if target.exists():
                raise UploadError("上传文件路径重复")
            with open(target, "xb") as handle:
                # 文件迭代器按行读取，单行源码也应分块处理。
                stream = iter(lambda: chunks.read(65536), b"") if hasattr(chunks, "read") else chunks
                for chunk in stream:
                    if not chunk:
                        continue
                    size += len(chunk)
                    total += len(chunk)
                    if size > limits.max_upload_bytes:
                        raise UploadError(
                            f"{rel} 超过单文件上限 "
                            f"{limits.max_upload_bytes / 1024:g} KiB"
                        )
                    if total > limits.max_job_bytes:
                        raise UploadError(
                            f"本任务上传总量超过 {limits.max_job_bytes / 1024:g} KiB"
                        )
                    digest.update(chunk)
                    handle.write(chunk)

            if size == 0:
                target.unlink(missing_ok=True)
                continue
            stored.append(StoredFile(rel_path=rel, size=size, sha256=digest.hexdigest(), abs_path=target))
    except Exception:
        shutil.rmtree(root, ignore_errors=True)
        raise

    if not stored:
        shutil.rmtree(root, ignore_errors=True)
        raise UploadError("没有收到有效的文件内容")
    return stored