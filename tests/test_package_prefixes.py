"""包前缀校验与目录展开。"""

from __future__ import annotations

import pytest

from wind_modeling.core.package_prefixes import (
    DEFAULT_CLEANUP_PREFIXES,
    PackagePrefixError,
    normalize_package_prefix,
    normalize_package_prefixes,
    package_dir_rel_paths,
    prefixes_from_json,
    prefixes_to_json,
)


def test_normalize_accepts_dot_form() -> None:
    assert normalize_package_prefix("com.example") == "com/example"
    assert normalize_package_prefix("ext/") == "ext"


def test_normalize_rejects_dangerous() -> None:
    for bad in ("", "..", "../x", "/ext", "src", "C:/ext", "ext/../y", "a b"):
        with pytest.raises(PackagePrefixError):
            normalize_package_prefix(bad)


def test_package_dir_rel_paths_four_roots() -> None:
    paths = package_dir_rel_paths(["ext", "com/example"])
    assert "src/ext" in paths
    assert "src_gen/com/example" in paths
    assert "codebase/ext" in paths
    assert "db/sql3/com/example" in paths
    assert len(paths) == 8


def test_defaults_roundtrip_json() -> None:
    raw = prefixes_to_json(DEFAULT_CLEANUP_PREFIXES)
    assert prefixes_from_json(raw) == list(DEFAULT_CLEANUP_PREFIXES)


def test_empty_list_allowed() -> None:
    assert normalize_package_prefixes([]) == []
    assert prefixes_from_json("[]") == []
