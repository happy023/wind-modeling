"""源码编码检测：utf-8 / gbk 自动判定与混编拒绝。"""

from __future__ import annotations

from pathlib import Path

import pytest

from wind_modeling.core.encoding import (
    EncodingError,
    detect_bytes,
    detect_java_dir,
    detect_java_files,
    normalize_encoding,
)


def test_normalize_encoding() -> None:
    assert normalize_encoding("UTF8") == "utf-8"
    assert normalize_encoding("cp936") == "gbk"
    with pytest.raises(EncodingError):
        normalize_encoding("latin-1")


def test_detect_bytes_ascii_is_ambiguous() -> None:
    assert detect_bytes(b"package ext.app;\n") == "ambiguous"


def test_detect_bytes_utf8_chinese() -> None:
    data = "// 中文注释\n".encode("utf-8")
    assert detect_bytes(data) == "utf-8"


def test_detect_bytes_gbk_chinese() -> None:
    data = "// 中文注释\n".encode("gbk")
    assert detect_bytes(data) == "gbk"


def test_detect_java_dir_utf8(tmp_path: Path) -> None:
    (tmp_path / "Foo.java").write_text(
        "package ext.app;\n/** 你好 */\npublic class Foo {}\n", encoding="utf-8"
    )
    assert detect_java_dir(tmp_path) == "utf-8"


def test_detect_java_dir_gbk(tmp_path: Path) -> None:
    (tmp_path / "Foo.java").write_bytes(
        "package ext.app;\n/** 你好 */\npublic class Foo {}\n".encode("gbk")
    )
    assert detect_java_dir(tmp_path) == "gbk"


def test_detect_mixed_encodings_rejected(tmp_path: Path) -> None:
    (tmp_path / "Utf.java").write_text(
        "package ext.app;\n/** 你好 UTF */\npublic class Utf {}\n", encoding="utf-8"
    )
    (tmp_path / "Gbk.java").write_bytes(
        "package ext.app;\n/** 你好 GBK */\npublic class Gbk {}\n".encode("gbk")
    )
    with pytest.raises(EncodingError, match="不一致"):
        detect_java_files([tmp_path / "Utf.java", tmp_path / "Gbk.java"])


def test_ascii_plus_gbk_resolves_to_gbk(tmp_path: Path) -> None:
    """纯 ASCII 中立；与明确 GBK 文件并存时整单按 gbk。"""
    (tmp_path / "Ascii.java").write_text(
        "package ext.app;\npublic class Ascii {}\n", encoding="ascii"
    )
    (tmp_path / "Gbk.java").write_bytes(
        "package ext.app;\n/** 中文 */\npublic class Gbk {}\n".encode("gbk")
    )
    assert detect_java_dir(tmp_path) == "gbk"
