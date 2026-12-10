"""Windchill 交互式 SSH 执行器（prepare / generate 共用）。

Windows OpenSSH 默认 cmd.exe：命令必须以 ``\r\n`` 结束，且必须先排空登录横幅，
否则会把初始提示符误判成"命令已完成"，随后一直等到超时。

只负责「把命令送进远程 shell 并拿到输出」；目录准备 / 上传 / 生成 / 收集的
业务语义在 :mod:`wind_modeling.engine.steps`，日志在 :mod:`wind_modeling.engine.logs`。
"""

from __future__ import annotations

import codecs
import contextlib
import re
import threading
import time
from typing import List, Optional, Tuple

import paramiko

from .logs import log
from .platform import (
    decode_bytes,
    detect_platform,
    is_windows,
    normalize_platform,
    prompt_pattern,
    set_wt_home_cmd,
    tofu_connect,
    windchill_pipe_cmd,
    windchill_shell_cmds,
)

__all__ = ["SmartWindchillExecutor", "FAIL_MARKERS"]

# cmd/PowerShell 下命令不存在或执行失败的标记
FAIL_MARKERS = (
    "BUILD FAILED",
    "不是内部或外部命令",
    "not recognized",
    "command not found",
    "No such file or directory",
    "系统找不到指定的路径",
    "系统找不到指定的文件",
)
class SmartWindchillExecutor:
    def __init__(
        self,
        hostname: str,
        username: str,
        password: str,
        wt_home: str,
        port: int = 22,
        timeout: int = 30,
        platform: Optional[str] = None,
        known_hosts: str = "",
    ):
        self.hostname = hostname
        self.port = port
        self.username = username
        self.password = password
        self.wt_home = wt_home
        self.timeout = timeout
        self.known_hosts = known_hosts
        self.platform = normalize_platform(platform)
        self.client = None
        self.shell = None
        self.prompt_pattern = prompt_pattern()
        self.command_end_markers = [
            self.prompt_pattern,
            re.compile(r"Command completed"),
        ]
        # 流式解码：首批字节探测 utf-8/gbk，选定后用增量解码器保留跨块状态
        # （逐块独立解码会把跨 4096 边界的多字节字符撕成乱码）
        self._probe_buf = b""
        self._decoder: Optional[codecs.IncrementalDecoder] = None

    def _eol(self) -> str:
        return "\r\n" if is_windows(self.platform) else "\n"

    def connect(self) -> bool:
        try:
            self.client = paramiko.SSHClient()
            # 空密码合法（部分环境允许空口令或走密钥）；空串改传 None，避免 paramiko 优先走失败的空口令认证
            password = (self.password or "").strip() or None
            tofu_connect(
                self.client,
                hostname=self.hostname,
                port=self.port,
                username=self.username,
                password=password,
                known_hosts_path=self.known_hosts or None,
                timeout=min(self.timeout, 30),
                banner_timeout=15,
                auth_timeout=15,
            )

            if self.platform is None:
                self.platform = detect_platform(self.client)
            log(f"远程服务器平台: {self.platform}")

            if is_windows(self.platform):
                # Windows：windchill shell 是「新实例」交互程序，SSH 下不可交互；
                # 目录等普通命令直接走 exec 通道，ant 类命令走管道喂 windchill.exe shell。
                log("Windows 模式：非交互 exec 通道执行（windchill 命令走管道）")
                self.shell = None
                return True

            self.shell = self.client.invoke_shell()
            self.shell.settimeout(1)
            self._drain_until_prompt(timeout=20)

            self._send_and_wait(set_wt_home_cmd(self.wt_home, self.platform), timeout=20)
            entered = False
            for cmd in windchill_shell_cmds(self.wt_home, self.platform):
                log(f"尝试进入 Windchill shell: {cmd}")
                response, _ = self._send_and_wait(cmd, timeout=20)
                if "wt>>" in response:
                    entered = True
                    self.prompt_pattern = re.compile(r"wt\>\>\s*$")
                    self.command_end_markers = [self.prompt_pattern]
                    log("已进入 Windchill shell", "success")
                    break
            if not entered:
                log("未能进入 Windchill shell（未检测到 wt>> 提示符），请检查 windchill 命令是否可用", "error")

            return True
        except Exception as e:
            self._last_connect_error = str(e)
            log(f"连接失败: {e}", "error")
            self.close()
            return False

    def _recv_once(self) -> str:
        if not (self.shell and self.shell.recv_ready()):
            return ""
        data = self.shell.recv(4096)
        if not data:
            return ""
        if self._decoder is None:
            self._probe_buf += data
            try:
                self._probe_buf.decode("utf-8")
                codec = "utf-8"
            except UnicodeDecodeError as exc:
                if exc.reason == "unexpected end of data" and len(self._probe_buf) < 8192:
                    return ""  # 尾部不完整多字节序列，等更多字节再定编码
                codec = "gbk"
            self._decoder = codecs.getincrementaldecoder(codec)(errors="replace")
            out = self._decoder.decode(self._probe_buf, final=False)
            self._probe_buf = b""
            return out
        return self._decoder.decode(data, final=False)

    def _drain_until_prompt(self, timeout: int = 20) -> str:
        if not self.shell:
            raise RuntimeError("SSH连接未建立")
        end_time = time.time() + timeout
        output = ""
        while time.time() < end_time:
            data = self._recv_once()
            if data:
                output += data
                if self.prompt_pattern.search(output):
                    return output
            else:
                time.sleep(0.1)
        return output

    def _send_and_wait(self, command: str, timeout: Optional[int] = None) -> Tuple[str, bool]:
        """送命令并等提示符。返回 ``(输出, 是否确认完成)``。

        超时不再静默当成功：completed=False 由调用方判失败。
        提示符命中后做短暂静默确认——recv 按 4096 任意切块，块尾的
        ``>``/``$``/``#``（泛型签名/内部类名）会造成假命中；若随后还有
        数据到达则继续等待真正的提示符。
        """
        if not self.shell:
            raise RuntimeError("SSH连接未建立")

        timeout = timeout or self.timeout
        end_time = time.time() + timeout
        self.shell.send(command + self._eol())

        output = ""
        completed = False
        while time.time() < end_time:
            data = self._recv_once()
            if data:
                output += data
                if any(marker.search(output) for marker in self.command_end_markers):
                    extra = ""
                    idle_end = time.time() + 0.3
                    while time.time() < idle_end:
                        more = self._recv_once()
                        if more:
                            extra += more
                            idle_end = time.time() + 0.3
                        else:
                            time.sleep(0.05)
                    output += extra
                    if not extra:
                        completed = True
                        break
                    # 静默期又来数据：块边界假命中，继续等真提示符
            else:
                time.sleep(0.1)
        return output, completed

    def _exec_collect(self, command: str, timeout: float, label: str = "") -> Tuple[bool, str]:
        """Windows exec 通道执行：并发读 stdout/stderr，finally 必关通道。

        先读尽 stdout 再读 stderr 会在 stderr 窗口填满时互相阻塞；
        超时/异常不关通道会泄漏远端进程（僵尸 ant/windchill）。
        """
        _stdin, stdout, stderr = self.client.exec_command(command, timeout=timeout)
        channel = stdout.channel
        err_chunks: List[bytes] = []

        def _read_err() -> None:
            try:
                while True:
                    data = stderr.read(4096)
                    if not data:
                        break
                    err_chunks.append(data)
            except Exception:
                pass

        reader = threading.Thread(target=_read_err, daemon=True)
        reader.start()
        try:
            out = decode_bytes(stdout.read() or b"")
            reader.join(timeout=max(1.0, float(timeout)))
            err = decode_bytes(b"".join(err_chunks))
            msg = f"{out}\n{err}".strip()
            failed = any(k in msg for k in FAIL_MARKERS)
            log(
                f"{'执行失败' if failed else '执行成功'}: {label or command}",
                "error" if failed else "success",
            )
            if msg:
                log(msg)
            return (not failed), msg
        finally:
            with contextlib.suppress(Exception):
                channel.close()

    def execute_command(self, command: str, timeout: Optional[int] = None) -> Tuple[bool, str]:
        try:
            if is_windows(self.platform) and self.client:
                # Windows：普通 cmd 命令（目录操作等），exec 通道逐条执行
                timeout = timeout or self.timeout
                return self._exec_collect(command, timeout)

            raw_output, completed = self._send_and_wait(command, timeout)
            if not completed:
                msg = f"命令超时（{timeout or self.timeout}s），可能仍在远端运行: {command}"
                log(msg, "error")
                return False, msg
            cleaned = []
            for line in raw_output.replace("\r\n", "\n").split("\n"):
                if line.strip() not in (command.strip(), "") and not self.prompt_pattern.search(line):
                    cleaned.append(line)
            msg = "\n".join(cleaned).strip()

            failed = any(k in msg for k in FAIL_MARKERS)
            log(f"{'执行失败' if failed else '执行成功'}: {command}",
                "error" if failed else "success")
            if msg:
                log(msg)
            return (not failed), msg
        except Exception as e:
            error = f"执行出错: {e}，命令 {command}"
            log(error, "error")
            return False, error

    def execute_windchill(self, commands: List[str], timeout: Optional[int] = None) -> Tuple[bool, str]:
        """批量在 Windchill 环境中执行命令。

        - Windows：一次启动 windchill.exe shell（管道喂命令），全部命令一次跑完；
        - Linux：逐个走交互 shell。
        """
        if not commands:
            return True, ""
        if not is_windows(self.platform):
            results = self.execute_commands(commands)
            failed = [r for r in results if not r[0]]
            return (not failed), "\n".join(r[1] for r in results)

        if not self.client:
            return False, "SSH 连接未建立"
        total = max(timeout or 0, self.timeout * max(1, len(commands)))
        pipe = windchill_pipe_cmd(self.wt_home, commands, self.platform)
        if not pipe:
            return False, "无法生成 windchill 管道命令"
        log(f"批量执行 {len(commands)} 条 Windchill 命令（管道，超时 {total}s）")
        try:
            return self._exec_collect(pipe, total, label="Windchill 批量命令")
        except Exception as e:
            error = f"执行出错: {e}"
            log(error, "error")
            return False, error

    def execute_commands(self, commands: List[str]) -> List[Tuple[bool, str]]:
        return [self.execute_command(cmd) for cmd in commands]

    def close(self):
        try:
            if self.shell:
                self.shell.close()
            if self.client:
                self.client.close()
        except Exception:
            pass
        finally:
            self.shell = None
            self.client = None

    def __enter__(self):
        if not self.connect():
            detail = getattr(self, "_last_connect_error", "") or "未知原因"
            raise RuntimeError(f"SSH/Windchill 连接失败: {detail}")
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()
