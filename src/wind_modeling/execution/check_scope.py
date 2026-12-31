"""在 systemd 作用域内验证实际资源上限，再替换为建模进程。"""
import os
import sys
from pathlib import Path


def verify(group, cpu_percent, memory_mib, tasks):
    quota, period = (group / "cpu.max").read_text().split()
    if (quota == "max" or int(quota) * 100 > int(period) * cpu_percent
            or int((group / "memory.max").read_text()) > memory_mib * 1024**2
            or int((group / "pids.max").read_text()) > tasks):
        raise RuntimeError("cgroup 限制未生效")


def verify_v1(lines, root, cpu_percent, memory_mib, tasks):
    groups = {}
    for line in lines:
        _, controllers, path = line.split(":", 2)
        for controller in controllers.split(","):
            groups[controller] = root / controller / path.lstrip("/")
    cpu = groups["cpu"]
    quota = int((cpu / "cpu.cfs_quota_us").read_text())
    period = int((cpu / "cpu.cfs_period_us").read_text())
    memory = int((groups["memory"] / "memory.limit_in_bytes").read_text())
    pids = int((groups["pids"] / "pids.max").read_text())
    if not (0 < quota * 100 <= period * cpu_percent
            and 0 < memory <= memory_mib * 1024**2 and 0 < pids <= tasks):
        raise RuntimeError("cgroup v1 限制未生效")


if __name__ == "__main__":
    lines = Path("/proc/self/cgroup").read_text().splitlines()
    root = Path("/sys/fs/cgroup")
    limits = list(map(int, sys.argv[1:4]))
    if (root / "cgroup.controllers").exists():
        path = next(line[3:] for line in lines if line.startswith("0::"))
        verify(root / path.lstrip("/"), *limits)
    else:
        verify_v1(lines, root, *limits)
    os.execvp(sys.argv[4], sys.argv[4:])
