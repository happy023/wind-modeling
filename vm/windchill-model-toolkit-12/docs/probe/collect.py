"""Collect a WC12 Windows candidate in a NEW directory. Use trusted models only."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("toolkit", "models", "jdk", "destination"):
        parser.add_argument(arg, type=Path)
    args = parser.parse_args()
    jdk = args.jdk.resolve() / "bin"
    dest = args.destination.resolve()
    if " " in str(dest):
        parser.error("use a destination without spaces for _JAVA_OPTIONS")
    src = args.toolkit.resolve()
    if src in dest.parents or args.models.resolve() in dest.parents:
        parser.error("choose a destination outside the toolkit and models")
    dest.mkdir(parents=True)
    base = dest / "baseline"
    shutil.copytree(src / "runtime", base / "runtime")
    shutil.copy2(src / "modeling.ps1", base)
    probe = Path(__file__).with_name("ReadProbe.java")
    subprocess.run([jdk / "javac.exe", "-d", dest, probe], check=True)
    (dest / "MF").write_text("Premain-Class: ReadProbe\n", encoding="ascii")
    jar = dest / "probe.jar"
    subprocess.run([jdk / "jar.exe", "cfm", jar, dest / "MF",
                    "-C", dest, "ReadProbe.class"], check=True)
    env = os.environ.copy()
    env["_JAVA_OPTIONS"] = f"-Dlog4j2.disableJmx=true -javaagent:{jar}={dest}"
    subprocess.run(["powershell.exe", "-NoProfile", "-File", base / "modeling.ps1",
                    args.models.resolve(), "-JDK", jdk.parent], env=env, check=True)
    reads = set()
    for log in dest.glob("reads-*.txt"):
        for line in log.read_text(encoding="utf8").splitlines():
            parts = re.split(r"/work-[0-9a-f]{32}/", line.replace("\\", "/"))
            if len(parts) == 2:
                reads.add(parts[1])
    candidate = dest / "candidate"
    for path in (src / "runtime").rglob("*"):
        name = path.relative_to(src / "runtime")
        if path.is_file() and (name.as_posix() in reads or name.as_posix() == "ant/bin/ant.bat"):
            target = candidate / "runtime" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
    shutil.copy2(src / "modeling.ps1", candidate)
    print("Run the candidate without the probe and compare both outputs:", dest)


if __name__ == "__main__":
    main()
