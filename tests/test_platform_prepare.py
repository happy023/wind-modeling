"""prepare：只删本次建模相关文件，不删目录。"""

from wind_modeling.engine.platform import make_dir_cmds, remove_dir_cmds, remove_file_cmds
from wind_modeling.engine.steps import RESULT_TEMPLATES, prepare_file_rel_paths


def test_remove_file_cmds_linux_is_rm_not_rmdir():
    cmds = remove_file_cmds(
        "/ptc/Windchill",
        ["src/ext/Foo.java", "codebase/ext/Foo.class"],
        "linux",
    )
    assert cmds == [
        "rm -f /ptc/Windchill/src/ext/Foo.java",
        "rm -f /ptc/Windchill/codebase/ext/Foo.class",
    ]
    assert not any("rm -rf" in c for c in cmds)


def test_remove_file_cmds_windows_deletes_file_only():
    cmds = remove_file_cmds(
        "C:/ptc/Windchill",
        ["src/ext/Foo.java"],
        "windows",
    )
    assert len(cmds) == 1
    assert "del /f /q" in cmds[0].lower() or "del " in cmds[0].lower()
    assert "rmdir" not in cmds[0].lower()


def test_prepare_file_rel_paths_covers_class_artifacts():
    paths = prepare_file_rel_paths(["ext.app.model.Foo"])
    assert "src/ext/app/model/Foo.java" in paths
    assert "src_gen/ext/app/model/_Foo.java" in paths
    for template in RESULT_TEMPLATES:
        assert template.format(package_path="ext/app/model", class_name="Foo") in paths


def test_make_dir_cmds_does_not_remove():
    cmds = make_dir_cmds("/wt", ["src/ext/app"], "linux")
    assert cmds == ["mkdir -p /wt/src/ext/app"]
    assert remove_dir_cmds("/wt", ["src/ext/app"], "linux") == ["rm -rf /wt/src/ext/app"]
