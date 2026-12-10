"""类名解析：只认「有 package 声明」的 .java。"""

from __future__ import annotations

from pathlib import Path

from wind_modeling.services.class_parser import extract_model_classes, scan_java_files

GOOD = """package ext.app.process.model;

public class BOPTableConfig {
}
"""

NO_PACKAGE = "// 只有注释，没有 package 也没有 class 声明\n"
NO_TYPE = "package ext.app.process.model;\n"


def _write(root: Path, name: str, text: str) -> Path:
    path = root / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_extracts_qualified_names(tmp_path: Path) -> None:
    _write(tmp_path, "BOPTableConfig.java", GOOD)
    _write(tmp_path, "BOPColumnConfig.java", GOOD.replace("BOPTableConfig", "BOPColumnConfig"))

    classes, warnings = extract_model_classes(tmp_path)

    # 按文件名排序，保证 ant 命令顺序稳定
    assert classes == [
        "ext.app.process.model.BOPColumnConfig",
        "ext.app.process.model.BOPTableConfig",
    ]
    assert warnings == []


def test_skips_files_without_package_declaration(tmp_path: Path) -> None:
    """没有 package 的文件不能被当成模型类（否则 ant 会跑出垃圾结果）。"""
    _write(tmp_path, "Loose.java", NO_PACKAGE)
    _write(tmp_path, "NoType.java", NO_TYPE)

    classes, warnings = extract_model_classes(tmp_path)

    assert classes == []
    assert {item["file"] for item in warnings} == {"Loose.java", "NoType.java"}


def test_mixed_upload_keeps_valid_ones_with_warnings(tmp_path: Path) -> None:
    _write(tmp_path, "BOPTableConfig.java", GOOD)
    _write(tmp_path, "Loose.java", NO_PACKAGE)

    classes, warnings = extract_model_classes(tmp_path)

    assert classes == ["ext.app.process.model.BOPTableConfig"]
    assert len(warnings) == 1
    assert warnings[0]["error"] == "missing_package"


def test_deduplicates_same_class(tmp_path: Path) -> None:
    _write(tmp_path, "a/BOPTableConfig.java", GOOD)
    _write(tmp_path, "b/BOPTableConfig.java", GOOD)

    classes, _ = extract_model_classes(tmp_path)

    assert classes == ["ext.app.process.model.BOPTableConfig"]


def test_ignores_non_java_and_temp_files(tmp_path: Path) -> None:
    _write(tmp_path, "BOPTableConfig.java", GOOD)
    _write(tmp_path, "notes.txt", "hello")
    _write(tmp_path, "BOPTableConfig.java.bak", GOOD)
    _write(tmp_path, "~$BOPTableConfig.java", GOOD)

    assert [path.name for path in scan_java_files(tmp_path)] == ["BOPTableConfig.java"]
    classes, warnings = extract_model_classes(tmp_path)
    assert classes == ["ext.app.process.model.BOPTableConfig"]
    assert warnings == []


def test_empty_dir(tmp_path: Path) -> None:
    classes, warnings = extract_model_classes(tmp_path)
    assert classes == [] and warnings == []