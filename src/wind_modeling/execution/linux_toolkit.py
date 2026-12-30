"""Run WC11 Ant targets in a private work tree on Linux."""
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path


def _install_sigterm_handler() -> None:
    """SIGTERM 转 SystemExit：让 TemporaryDirectory.__exit__ 得以执行。

    默认处置是立即终止，取消/崩溃会在工具包根目录遗留整份 windchill
    工作树（GB 级）；转换后上下文管理器正常清理。
    """
    def _handler(signum, _frame):
        raise SystemExit(128 + signum)

    try:
        signal.signal(signal.SIGTERM, _handler)
    except (ValueError, OSError):
        pass  # 非主线程或平台不支持时忽略


def _sweep_stale_worktrees(root: Path) -> None:
    """清扫残留 tmp* 工作树（工具包锁保证无并发 build，残留必为崩溃/取消遗留）。"""
    for entry in root.glob("tmp*"):
        if entry.is_dir():
            shutil.rmtree(entry, ignore_errors=True)


def build(root, files, encoding="utf-8"):
    _install_sigterm_handler()
    _sweep_stale_worktrees(root)
    enc = str(encoding or "utf-8").strip().lower() or "utf-8"
    read_encoding = "utf-8-sig" if enc in ("utf-8", "utf8") else enc
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        wt = Path(tmp) / "windchill"
        subprocess.run(["cp", "-a", "--reflink=auto", root / "windchill", wt], check=True)
        jdk = root / "jdk1.8"
        env = dict(HOME="/tmp", LANG="C.UTF-8", JAVA_HOME=str(jdk), WT_HOME=str(wt), wt_home=str(wt),
                   PATH=str(jdk / "bin") + ":" + "/usr/bin:/bin")
        # Log4j calls InetAddress.getLocalHost(). Keep DNS and host identity outside the sandbox.
        hosts = Path(tmp) / "hosts"
        hosts.write_text("127.0.0.1 localhost\n", encoding="ascii")
        sandbox = ["bwrap", "--unshare-all", "--die-with-parent", "--cap-drop", "ALL",
                   "--hostname", "localhost", "--ro-bind", str(hosts), "/etc/hosts",
                   "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin",
                   "--symlink", "usr/lib64", "/lib64", "--symlink", "usr/lib", "/lib",
                   "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
                   "--ro-bind", str(jdk), str(jdk), "--bind", str(wt), str(wt), "--chdir", str(wt)]
        packages = {}
        out = Path(tmp) / "dist"
        for src in files:
            match = re.search(r"^\s*package\s+(\w+(?:\.\w+)*)\s*;", src.read_text(encoding=read_encoding), re.M)
            if not match or not re.fullmatch(r"[\w$]+", src.stem):
                raise ValueError(f"Invalid model: {src.name}")
            packages.setdefault(match[1], []).append(src)
        for pkg, sources in packages.items():
            rel = Path(*pkg.split("."))
            for folder in ["src", "src_gen", "db/sql3", "codebase"]:
                (wt / folder / rel).mkdir(parents=True, exist_ok=True)
            for src in sources:
                shutil.copyfile(src, wt / "src" / rel / src.name)
        # tools.xml javac 读的是 class.encoding（默认 UTF-8），不是 encoding
        ant_enc = "GBK" if enc in ("gbk", "cp936") else "UTF-8"
        for pkg, sources in packages.items():
            rel = Path(*pkg.split("."))
            for target, prop in [("class", f"-Dclass.includes={rel}/*.java"),
                                 ("sql_script", f"-Dgen.input={pkg}.*")]:
                subprocess.run([*sandbox, "bash", wt / "ant/bin/ant", "-f", "bin/tools.xml", target, prop,
                                f"-Dclass.encoding={ant_enc}"],
                               cwd=wt, env=env, check=True)
            # SQL 仅 Persistable 才有；Identity / TypeInfo / TypeInterface 等没有建表脚本
            got_sql = False
            for src in sources:
                cls = src.stem
                required = [wt / folder / rel / name for folder, name in [
                    ("src", src.name), ("src_gen", f"_{cls}.java"), ("codebase", f"{cls}.class"),
                    ("codebase", f"_{cls}.class"), ("codebase", f"{cls}.ClassInfo.ser")]]
                optional = [wt / "db/sql3" / rel / f"create_{cls}_Table.sql"]
                for pattern in [f"*{cls}*.sql", "Make_pkg_*", "Drop_pkg_*"]:
                    optional.extend((wt / "db/sql3" / rel).glob(pattern))
                for path in required:
                    if path.resolve() != path or not path.is_file():
                        raise ValueError(f"Invalid generated file: {path}")
                    dest = out / path.relative_to(wt)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(path, dest)
                seen: set[Path] = set()
                for path in optional:
                    if not path.is_file() or path in seen:
                        continue
                    seen.add(path)
                    if path.resolve() != path:
                        raise ValueError(f"Invalid generated file: {path}")
                    dest = out / path.relative_to(wt)
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(path, dest)
                    if path.name.startswith("create_") and path.name.endswith(".sql"):
                        got_sql = True
            if not got_sql:
                raise ValueError("No create_*_Table.sql generated for package")
        if (root / "dist").exists():
            shutil.rmtree(root / "dist")
        out.rename(root / "dist")


if __name__ == "__main__":
    args = sys.argv[1:]
    encoding = "utf-8"
    if "--encoding" in args:
        i = args.index("--encoding")
        encoding = args[i + 1] if i + 1 < len(args) else "utf-8"
        del args[i:i + 2]
    build(Path.cwd(), [Path(arg).resolve() for arg in args], encoding=encoding)
