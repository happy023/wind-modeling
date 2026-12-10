"""本机离线工具包执行后端：Hub 调 ``modeling.ps1``，把 ``dist\\`` 拷入任务结果目录。

与 SSH / Agent 共用调度与下载契约；不走 ``ModelingRunner`` 四步 SSH 流水线。
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import sys
import subprocess
import threading
from pathlib import Path
from typing import Callable, Optional

from ..core.job import JobStep
from ..core.worker import WorkerKind
from ..services.class_parser import scan_java_files
from .backend import ExecutionCallbacks, ExecutionTask

__all__ = ["LocalExecutionBackend", "toolkit_is_ready"]

_WINDOWS = os.name == "nt"
_LOCK_NAME = ".wm-busy.lock"


def _pid_alive(pid: int) -> bool:
    """跨平台判活。注意：Windows 上 os.kill(pid, 0) 会真杀进程，禁用。"""
    if pid <= 0:
        return False
    if _WINDOWS:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        kernel32.CloseHandle(handle)
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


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


def toolkit_is_ready(toolkit_root: str | Path) -> tuple[bool, str]:
    """本机工具包是否可执行（路径齐全）。按宿主平台检查入口。"""
    root = Path(toolkit_root)
    if not root.is_dir():
        return False, f"工具包目录不存在: {root}"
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
        return "dist 中缺少 ClassInfo.ser"
    if not any(name.startswith("create_") and name.endswith(".sql") for name in texts):
        return "dist 中缺少 create_*_Table.sql"
    return None


class _JobHandle:
    def __init__(self) -> None:
        self.cancel = threading.Event()
        self.proc: Optional[subprocess.Popen] = None
        self.lock_file = None


class LocalExecutionBackend:
    kind = WorkerKind.LOCAL.value

    def __init__(
        self,
        *,
        callbacks: ExecutionCallbacks,
        resolve_server: Callable[[str], object],
        log: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._callbacks = callbacks
        self._resolve_server = resolve_server
        self._log = log or (lambda message: None)
        self._lock = threading.RLock()
        self._running: dict[str, _JobHandle] = {}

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
            ok, reason = toolkit_is_ready(toolkit_root)
            if not ok:
                self._fail(task, reason, JobStep.PREPARE)
                return
            if not self._acquire_lock(toolkit_root, handle):
                self._fail(task, f"工具包忙碌中（已被其它任务占用）: {toolkit_root}", JobStep.PREPARE)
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
            error = self._run_modeling(toolkit_root, java_files, task, handle)
            if error:
                self._fail(task, error, JobStep.GENERATE)
                return
            if handle.cancel.is_set():
                self._fail(task, "任务已取消", JobStep.GENERATE)
                return

            step = JobStep.COLLECT
            self._callbacks.on_step(task.job_id, JobStep.COLLECT)
            dist = toolkit_root / "dist"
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
            self._release_lock(handle)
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
            cmd = [
                "powershell.exe",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-Command",
                command,
            ]
        else:
            encoding = str((task.extra or {}).get("encoding") or "utf-8")
            cmd = [
                sys.executable,
                str(Path(__file__).with_name("linux_toolkit.py")),
                "--encoding",
                encoding,
                *map(str, java_files),
            ]
        try:
            proc = subprocess.Popen(
                cmd,
                cwd=str(toolkit_root),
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
        for line in proc.stdout:
            text = line.rstrip("\r\n")
            if text:
                self._emit(task, "info", text, JobStep.GENERATE)
            if handle.cancel.is_set():
                _terminate_tree(proc)
                break
        code = proc.wait()
        with self._lock:
            handle.proc = None
        if handle.cancel.is_set():
            return "任务已取消"
        if code != 0:
            return f"离线建模失败（退出码 {code}）"
        return None

    def _acquire_lock(self, toolkit_root: Path, handle: _JobHandle) -> bool:
        lock_path = toolkit_root / _LOCK_NAME
        for attempt in (1, 2):
            try:
                # exclusive create：已存在则失败
                handle.lock_file = open(lock_path, "x", encoding="utf-8")
                handle.lock_file.write(f"pid={os.getpid()}\n")
                handle.lock_file.flush()
                return True
            except FileExistsError:
                # 崩溃残留锁（kill -9/OOM/断电时 finally 不执行）：
                # 锁内 pid 已死则接管，避免工具包永久「忙碌」
                if attempt == 1 and self._lock_is_stale(lock_path):
                    continue
                return False
            except OSError:
                return False
        return False

    @staticmethod
    def _lock_is_stale(lock_path: Path) -> bool:
        try:
            text = lock_path.read_text(encoding="utf-8")
        except OSError:
            return False
        match = re.search(r"pid=(\d+)", text)
        if not match:
            return True  # 无 pid 信息的锁视为陈旧
        pid = int(match.group(1))
        if pid == os.getpid() or _pid_alive(pid):
            return False
        with contextlib.suppress(OSError):
            lock_path.unlink()
        return True

    def _release_lock(self, handle: _JobHandle) -> None:
        lock_file = handle.lock_file
        handle.lock_file = None
        if lock_file is None:
            return
        path = Path(lock_file.name)
        try:
            lock_file.close()
        except OSError:
            pass
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass

    def _emit(self, task: ExecutionTask, level: str, message: str, step: JobStep) -> None:
        self._callbacks.on_log(task.job_id, level, message, step.value)

    def _fail(self, task: ExecutionTask, error: str, step: JobStep) -> None:
        self._callbacks.on_log(task.job_id, "error", error, step.value)
        self._callbacks.on_finished(task.job_id, ok=False, error=error, step=step.value)

    def _forget(self, job_id: str) -> None:
        with self._lock:
            self._running.pop(job_id, None)
