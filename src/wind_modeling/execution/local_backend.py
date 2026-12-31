"""本机离线建模。每次执行使用独立临时目录，兼容已展开的旧包。"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import sys
import subprocess
import threading
import time
import tempfile
from pathlib import Path
from typing import Callable, Optional

from ..guard_settings import Security
from ..core.job import JobStep
from ..core.worker import WorkerKind
from ..services.class_parser import scan_java_files
from .backend import ExecutionCallbacks, ExecutionTask

__all__ = ["LocalExecutionBackend", "toolkit_is_ready"]

_WINDOWS = os.name == "nt"


def scope_command(cmd, policy, timeout):
    legacy = policy.legacy_system_scope
    timer = (["timeout", "--foreground", "-k", "5", str(timeout)] if legacy
             else ["-p", f"RuntimeMaxSec={timeout}s"])
    return [
        "systemd-run", *([] if legacy else ["--user"]), "--scope", "--quiet",
        "-p", f"CPUQuota={policy.cpu_percent}%",
        "-p", f"MemoryMax={policy.memory_mib}M",
        "-p", f"TasksMax={policy.tasks_max}",
        *timer,
        sys.executable, "-I", str(Path(__file__).with_name("check_scope.py").resolve()),
        str(policy.cpu_percent), str(policy.memory_mib), str(policy.tasks_max), *cmd,
    ]


def over_budget(root, mib):
    size = 0
    try:
        for folder, _, files in os.walk(root):
            for name in files:
                try:
                    size += (Path(folder) / name).lstat().st_size
                except FileNotFoundError:  # 构建过程中会移动文件
                    continue
                if size > mib * 1024**2:
                    return True
    except OSError:
        return True
    return False


def _terminate_tree(proc: subprocess.Popen) -> None:
    """杀整棵进程树。

    Windows 的 terminate 只杀 powershell.exe，其 java/ant 子进程会成为
    孤儿继续写 dist；必须 taskkill /T 连树一起杀。Linux 用进程组信号。
    """
    if proc.poll() is not None:
        return
    try:
        if _WINDOWS:
            subprocess.run(
                ["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=15,
            )
        else:
            import signal

            os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except (OSError, subprocess.TimeoutExpired):
        with contextlib.suppress(Exception):
            proc.terminate()


def _portable_runtime(root: Path) -> str | None:
    """返回便携运行时的形态：展开目录 runtime/ 或旧归档 runtime.zip。"""
    if (root / "runtime").is_dir():
        return "dir"
    if (root / "runtime.zip").is_file():
        return "zip"
    return None


def toolkit_is_ready(toolkit_root: str | Path, java_home: str = "") -> tuple[bool, str]:
    """本机工具包是否可执行（路径齐全）。按宿主平台检查入口。"""
    root = Path(toolkit_root)
    if not root.is_dir():
        return False, f"工具包目录不存在: {root}"
    runtime_kind = _portable_runtime(root)
    if runtime_kind:
        script = root / ("modeling.ps1" if _WINDOWS else "modeling.sh")
        if not script.is_file():
            return False, f"缺少入口 {script}"
        home = java_home or os.environ.get("JAVA_HOME")
        javac = shutil.which("javac")
        if not home and javac:
            home = str(Path(javac).resolve().parent.parent)
        if not home or not all((Path(home) / "bin" / (name + (".exe" if _WINDOWS else ""))).is_file()
                               for name in ("java", "javac")):
            return False, "请安装完整 JDK 并配置 java_home 或 JAVA_HOME"
        release = Path(home) / "release"
        if release.is_file():
            version = re.search(r'JAVA_VERSION="([^"]+)"', release.read_text(errors="replace"))
            if version:
                major = version[1].removeprefix("1.").split(".")[0]
                expected = {"10.2": ("7", "8"), "11": ("8",), "12": ("11",)}
                allowed = expected.get(root.name.removeprefix("windchill-model-toolkit-"))
                if allowed and major not in allowed:
                    return False, f"需要 JDK {' 或 '.join(allowed)}，当前为 {version[1]}"
        if not _WINDOWS:
            required = ("bash", "unzip", "bwrap") if runtime_kind == "zip" else ("bash", "bwrap")
            for binary in required:
                if not shutil.which(binary):
                    return False, f"缺少 {binary}"
        return True, ""
    script = root / ("modeling.ps1" if _WINDOWS else "windchill/ant/bin/ant")
    if not script.is_file():
        return False, f"缺少建模入口: {script}"
    tools = root / "windchill" / "bin" / "tools.xml"
    if not tools.is_file():
        return False, f"缺少 Windchill 运行时: {tools}"
    javac = root / "jdk1.8" / "bin" / ("javac.exe" if _WINDOWS else "javac")
    if not javac.is_file():
        return False, f"缺少捆绑 JDK: {javac}"
    return True, ""


def _handwritten_java(upload_dir: Path) -> list[Path]:
    files = []
    for path in scan_java_files(upload_dir, recursive=True):
        if path.name.startswith("_"):
            continue
        files.append(path)
    return files


def _ps_single_quoted(value: Path | str) -> str:
    """PowerShell 单引号字面量（路径内 ``'`` 写成 ``''``）。"""
    return "'" + str(value).replace("'", "''") + "'"


def _copy_tree(src: Path, dest: Path) -> int:
    """把 src 下文件拷到 dest，保留相对路径；返回文件数。"""
    count = 0
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    for path in src.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(src)
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
        count += 1
    return count


def _validate_dist(dist: Path) -> Optional[str]:
    if not dist.is_dir():
        return f"产物目录不存在: {dist}"
    texts = [p.name for p in dist.rglob("*") if p.is_file()]
    if not any(name.endswith("ClassInfo.ser") for name in texts):
        return "产物中缺少 ClassInfo.ser"
    if not any(name.startswith("create_") and name.endswith(".sql") for name in texts):
        return "产物中缺少 create_*_Table.sql"
    return None


class _JobHandle:
    def __init__(self) -> None:
        self.cancel = threading.Event()
        self.proc: Optional[subprocess.Popen] = None
        self.java_home = ""
        self.legacy_root: Optional[Path] = None


class LocalExecutionBackend:
    kind = WorkerKind.LOCAL.value

    def __init__(
        self,
        *,
        callbacks: ExecutionCallbacks,
        resolve_server: Callable[[str], object],
        policy: Optional[Security] = None,
        log: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._policy = policy or Security()
        self._callbacks = callbacks
        self._resolve_server = resolve_server
        self._log = log or (lambda message: None)
        self._lock = threading.RLock()
        self._running: dict[str, _JobHandle] = {}

    def set_policy(self, policy: Security) -> None:
        self._policy = policy

    def supports(self, worker_kind: str, worker_id: str) -> bool:
        return worker_kind == WorkerKind.LOCAL.value

    async def submit(self, task: ExecutionTask) -> None:
        handle = _JobHandle()
        with self._lock:
            self._running[task.job_id] = handle
        thread = threading.Thread(
            target=self._execute,
            args=(task, handle),
            name=f"wm-local-{task.job_id[-8:]}",
            daemon=True,
        )
        thread.start()

    async def cancel(self, job_id: str) -> None:
        with self._lock:
            handle = self._running.get(job_id)
        if handle is None:
            return
        handle.cancel.set()
        with self._lock:
            proc = handle.proc
        # 主动杀树：静默进程（无输出可触发循环检查）也能立即停止
        if proc is not None and proc.poll() is None:
            _terminate_tree(proc)

    def is_running(self, job_id: str) -> bool:
        with self._lock:
            return job_id in self._running

    def _execute(self, task: ExecutionTask, handle: _JobHandle) -> None:
        try:
            with tempfile.TemporaryDirectory(prefix="wm-") as directory:
                self._run_job(task, handle, Path(directory))
        except OSError as exc:
            if self.is_running(task.job_id):
                self._forget(task.job_id)
                self._fail(task, f"无法创建工作目录: {exc}", JobStep.PREPARE)
            else:
                self._log(f"任务 {task.job_id} 临时目录清理失败: {exc}")

    def _run_job(self, task: ExecutionTask, handle: _JobHandle, work: Path) -> None:
        step = JobStep.PREPARE
        try:
            server = self._resolve_server(task.worker_id)
            if server is None:
                self._fail(task, "找不到本机工具包配置（modeling.servers.yaml）", step)
                return
            toolkit_root = Path(str(getattr(server, "toolkit_root", "") or "")).expanduser()
            if not toolkit_root.parts:
                self._fail(task, "yaml 未配置 toolkit_root", step)
                return

            self._callbacks.on_step(task.job_id, JobStep.PREPARE)
            self._emit(task, "info", f"校验本机工具包: {toolkit_root}", JobStep.PREPARE)
            handle.java_home = getattr(server, "java_home", "")
            ok, reason = toolkit_is_ready(toolkit_root, handle.java_home)
            if not ok:
                self._fail(task, reason, JobStep.PREPARE)
                return
            if handle.cancel.is_set():
                self._fail(task, "任务已取消", JobStep.PREPARE)
                return

            step = JobStep.UPLOAD
            self._callbacks.on_step(task.job_id, JobStep.UPLOAD)
            upload_dir = Path(task.upload_dir)
            java_files = _handwritten_java(upload_dir)
            if not java_files:
                self._fail(task, f"上传目录没有手写 *.java: {upload_dir}", JobStep.UPLOAD)
                return
            self._emit(
                task,
                "info",
                f"待建模 {len(java_files)} 个类: "
                + ", ".join(p.name for p in java_files[:8])
                + ("…" if len(java_files) > 8 else ""),
                JobStep.UPLOAD,
            )

            step = JobStep.GENERATE
            self._callbacks.on_step(task.job_id, JobStep.GENERATE)
            self._emit(task, "info", "运行离线建模 …", JobStep.GENERATE)
            runtime_kind = _portable_runtime(toolkit_root)
            portable = runtime_kind is not None
            if portable:
                script = "modeling.ps1" if _WINDOWS else "modeling.sh"
                content = (toolkit_root / script).read_bytes()
                (work / script).write_bytes(content.replace(b"\r\n", b"\n"))
                if runtime_kind == "dir":
                    shutil.copytree(toolkit_root / "runtime", work / "runtime")
                else:
                    shutil.copyfile(toolkit_root / "runtime.zip", work / "runtime.zip")
                encoding = (task.extra or {}).get("encoding") or "utf-8"
                if encoding.lower() in ("utf-8", "utf8"):
                    encoding = "utf-8-sig"
                inputs = []
                for i, source in enumerate(java_files):
                    target = work / "inputs" / str(i) / source.name
                    target.parent.mkdir(parents=True)
                    target.write_bytes(source.read_bytes().decode(encoding).encode("utf-8"))
                    inputs.append(target)
                java_files = inputs
            elif _WINDOWS:
                for name in ("windchill", "jdk1.8"):
                    shutil.copytree(toolkit_root / name, work / name)
                shutil.copyfile(toolkit_root / "modeling.ps1", work / "modeling.ps1")
            else:
                handle.legacy_root = toolkit_root.resolve()
            error = self._run_modeling(work, java_files, task, handle)
            if error:
                self._fail(task, error, JobStep.GENERATE)
                return
            if handle.cancel.is_set():
                self._fail(task, "任务已取消", JobStep.GENERATE)
                return

            step = JobStep.COLLECT
            self._callbacks.on_step(task.job_id, JobStep.COLLECT)
            dist = work / ("output" if portable else "dist")
            bad = _validate_dist(dist)
            if bad:
                self._fail(task, bad, JobStep.COLLECT)
                return
            result_dir = Path(task.result_dir)
            count = _copy_tree(dist, result_dir)
            self._emit(task, "success", f"已收集 {count} 个产物 → {result_dir}", JobStep.COLLECT)
            self._callbacks.on_log(task.job_id, "success", "建模流程全部完成", JobStep.COLLECT.value)
            self._callbacks.on_finished(task.job_id, ok=True, error=None, step=JobStep.DONE.value)
        except Exception as exc:  # 兜底：绝不让线程静默死掉
            self._callbacks.on_log(task.job_id, "error", f"执行异常: {exc}", step.value)
            self._callbacks.on_finished(task.job_id, ok=False, error=str(exc), step=step.value)
        finally:
            self._forget(task.job_id)

    def _run_modeling(
        self,
        toolkit_root: Path,
        java_files: list[Path],
        task: ExecutionTask,
        handle: _JobHandle,
    ) -> Optional[str]:
        if _WINDOWS:
            script = toolkit_root / "modeling.ps1"
            # powershell -File 对 [string[]] 位置参数只会绑第一个，多文件会报
            # PositionalParameterNotFound；改用 -Command 显式传 -ModelJava @(...).
            files_literal = ", ".join(_ps_single_quoted(path) for path in java_files)
            command = f"& {_ps_single_quoted(script)} -ModelJava @({files_literal})"
            if handle.java_home and _portable_runtime(toolkit_root) is not None:
                command += f" -JDK {_ps_single_quoted(handle.java_home)}"
            cmd = [
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                command,
            ]
        elif handle.legacy_root is None:
            cmd = ["bash", "modeling.sh"]
            if handle.java_home:
                cmd.extend(["--jdk", handle.java_home])
            cmd.extend(map(str, java_files))
        else:
            encoding = str((task.extra or {}).get("encoding") or "utf-8")
            cmd = [
                sys.executable,
                str(Path(__file__).with_name("linux_toolkit.py")),
                str(handle.legacy_root),
                "--encoding",
                encoding,
                *(str(p.resolve()) for p in java_files),
            ]
        policy = self._policy
        timeout = (task.extra or {}).get("timeout", policy.guest.timeout)
        env = None
        if not _WINDOWS:
            env = {key: os.environ[key] for key in (
                "PATH", "HOME", "JAVA_HOME", "LANG", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"
            ) if key in os.environ}
            env["WM_HEAP_MIB"] = str(policy.heap_mib)
            if policy.systemd_scope:
                cmd = scope_command(cmd, policy, timeout)
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(toolkit_root),
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                start_new_session=not _WINDOWS,  # Linux 进程组：取消时 killpg 整组
            )
        except OSError as exc:
            return f"无法启动离线建模: {exc}"
        with self._lock:
            handle.proc = proc
        # 启动竞态：Popen 之前到达的取消在这里补杀
        if handle.cancel.is_set():
            _terminate_tree(proc)
        assert proc.stdout is not None
        stop = threading.Event()
        failures = []

        def monitor():
            deadline = time.monotonic() + timeout
            while not stop.wait(max(0, min(policy.poll_seconds, deadline - time.monotonic()))):
                if time.monotonic() >= deadline:
                    failures.append("建模执行超时")
                elif over_budget(toolkit_root, policy.work_mib):
                    failures.append("建模工作目录超限")
                if failures:
                    _terminate_tree(proc)
                    return

        watchdog = threading.Thread(target=monitor, daemon=True)
        watchdog.start()
        try:
            lines = (iter(lambda: proc.stdout.readline(policy.line_chars), "")
                     if hasattr(proc.stdout, "readline") else proc.stdout)
            for index, line in enumerate(lines):
                text = line.rstrip("\r\n")
                if index == policy.log_lines:
                    self._emit(task, "warning", "达到日志上限，后续输出省略", JobStep.GENERATE)
                elif text and index < policy.log_lines:
                    self._emit(task, "info", text, JobStep.GENERATE)
                if handle.cancel.is_set():
                    _terminate_tree(proc)
                    break
            code = proc.wait()
        finally:
            stop.set()
            watchdog.join()
            if proc.poll() is None:
                _terminate_tree(proc)
        if failures:
            return failures[0]
        if over_budget(toolkit_root, policy.work_mib):
            return "建模工作目录超限"
        with self._lock:
            handle.proc = None
        if handle.cancel.is_set():
            return "任务已取消"
        if code != 0:
            return f"离线建模失败（退出码 {code}）"
        return None

    def _emit(self, task: ExecutionTask, level: str, message: str, step: JobStep) -> None:
        self._callbacks.on_log(task.job_id, level, message, step.value)

    def _fail(self, task: ExecutionTask, error: str, step: JobStep) -> None:
        self._callbacks.on_log(task.job_id, "error", error, step.value)
        self._callbacks.on_finished(task.job_id, ok=False, error=error, step=step.value)

    def _forget(self, job_id: str) -> None:
        with self._lock:
            self._running.pop(job_id, None)
