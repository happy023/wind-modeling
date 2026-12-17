"""建模流水线的四个步骤：准备目录 → 上传模型 → 生成代码 → 收集结果。

四个步骤签名一致（``model_classes`` / ``ssh_config`` / ``modeling_config``），
便于按需单跑、也便于平台侧逐步驱动以拿到**步骤级进度与取消点**：

    from wind_modeling.engine.steps import prepare, upload, generate, collect

不做「一次性跑完」的编排——那在 :mod:`wind_modeling.engine.pipeline`；
平台编排（排队、取消、日志注入）在 ``wind_modeling.execution.runner``。
"""

from __future__ import annotations

from typing import List, Optional, Tuple

import os

import paramiko

from .executor import SmartWindchillExecutor
from .logs import log
from ..core.package_prefixes import PackagePrefixError, package_dir_rel_paths
from .platform import (
    ant_tools_path,
    cd_wt_home_cmd,
    detect_platform,
    ensure_sftp_dir,
    is_windows,
    is_sftp_dir,
    join_remote,
    make_dir_cmds,
    norm_remote,
    normalize_platform,
    pwd_cmd,
    remote_path_module,
    remove_dir_cmds,
    remove_file_cmds,
    tofu_connect,
)

__all__ = [
    "prepare_directories",
    "upload_models",
    "generate_code",
    "collect_files",
    "cleanup_remote",
    "cleanup_package_dirs",
    "WindchillSFTPUploader",
    "WindchillSFTPDownloader",
]

StepResult = Tuple[bool, Optional[str]]


def _require_args(
    model_classes: Optional[List[str]],
    ssh_config: Optional[dict],
    modeling_config: Optional[dict],
) -> Tuple[List[str], dict, dict]:
    """步骤必须显式注入配置（不再回退全局密码文件）。"""
    if not ssh_config or not modeling_config:
        raise ValueError(
            "缺少 ssh_config / modeling_config：请通过 ModelingSession 或 wind-modeling CLI 注入"
        )
    if not model_classes:
        raise ValueError("缺少 model_classes")
    return list(model_classes), ssh_config, modeling_config


# ==================================================================== #
# 步骤 1：准备目录
# ==================================================================== #
def prepare_directories(
    model_classes: Optional[List[str]] = None,
    ssh_config: Optional[dict] = None,
    modeling_config: Optional[dict] = None,
) -> StepResult:
    """准备远程目录结构（``src`` / ``src_gen`` / ``codebase`` / ``db/sql3``）。"""
    classes, ssh, mc = _require_args(model_classes, ssh_config, modeling_config)

    with SmartWindchillExecutor(
        hostname=ssh["hostname"],
        username=ssh["username"],
        password=ssh["password"],
        wt_home=mc["wt_home"],
        port=ssh["port"],
        timeout=ssh["timeout"],
        platform=normalize_platform(ssh.get("platform")),
        known_hosts=str(ssh.get("known_hosts") or ""),
    ) as executor:
        # 用连接后（可能已自动探测）的平台生成命令
        platform = executor.platform

        # 执行快速命令
        success, result = executor.execute_command(pwd_cmd(platform))
        log(f"当前目录: {'成功' if success else '失败'}", "success" if success else "error")
        log(result)

        success, status = executor.execute_command(cd_wt_home_cmd(mc["wt_home"], platform))
        if success:
            log("已进入 WT_HOME:", "success")
            log(status)
        else:
            log(f"进入 WT_HOME 失败: {status}", "error")

        # 只删本次类相关文件；目录保留（同包其它文件不受影响）
        rel_dirs: list[str] = []
        for model_class in classes:
            package_path, _class_name = model_class.replace(".", "/").rsplit("/", 1)
            rel_dirs.extend(
                [
                    f"src/{package_path}",
                    f"src_gen/{package_path}",
                    f"codebase/{package_path}",
                    f"db/sql3/{package_path}",
                ]
            )
        rel_files = prepare_file_rel_paths(classes)
        commands = remove_file_cmds(mc["wt_home"], rel_files, platform) + make_dir_cmds(
            mc["wt_home"], rel_dirs, platform
        )
        command_list = list(dict.fromkeys(commands))
        log(f"准备远程目录（删除 {len(rel_files)} 个类文件，确保 {len(rel_dirs)} 个目录存在）…")
        for i, (cmd_success, cmd_output) in enumerate(executor.execute_commands(command_list)):
            if not cmd_success:
                return False, f"准备目录失败: {command_list[i]}"
        return True, None


# ==================================================================== #
# 步骤 2：上传模型
# ==================================================================== #
class WindchillSFTPUploader:
    """SFTP 上传器：按 ``wt_home/<类包路径>/<文件名>`` 保持目录结构。"""

    def __init__(
        self,
        hostname: str,
        username: str,
        password: str,
        wt_home: str,
        local_root: str,
        port: int = 22,
        platform: Optional[str] = None,
        known_hosts: str = "",
    ):
        self.hostname = hostname
        self.port = port
        self.username = username
        self.password = password
        self.wt_home = str(wt_home)
        self.local_root = os.path.expanduser(local_root)
        self.platform = normalize_platform(platform)
        self.known_hosts = known_hosts
        self.ssh = None
        self.sftp = None

    def connect(self) -> bool:
        """建立 SFTP 连接。"""
        try:
            self.ssh = paramiko.SSHClient()
            tofu_connect(
                self.ssh,
                hostname=self.hostname,
                port=self.port,
                username=self.username,
                password=self.password,
                known_hosts_path=self.known_hosts or None,
                timeout=10,
                banner_timeout=15,
                auth_timeout=15,
            )
            # 未显式指定平台时自动探测，并按平台规范化远程 wt_home
            if self.platform is None:
                self.platform = detect_platform(self.ssh)
            log(f"远程服务器平台: {self.platform}")
            self.wt_home = norm_remote(self.wt_home, self.platform)
            self.sftp = self.ssh.open_sftp()
            return True
        except Exception as e:
            log(f"连接失败: {str(e)}", "error")
            return False

    def _get_remote_path(self, local_path: str, class_path: str) -> str:
        """本地相对路径 + 类包路径 → 远程绝对路径。

        示例（local_root=/tmp/up, class_path=src/ext/app/model, 本地=Foo.java）::

            /ptc/Windchill/src/ext/app/model/Foo.java
        """
        rel_path = os.path.relpath(local_path, self.local_root)
        return join_remote(self.wt_home, class_path, rel_path, platform=self.platform)

    def upload(self, local_path: str, class_path: str, recursive: bool = False) -> StepResult:
        """上传文件或目录。"""
        if not self.sftp:
            return False, "SFTP连接未建立"
        try:
            if not os.path.isabs(local_path):
                local_path = os.path.join(self.local_root, local_path)
            local_path = os.path.normpath(local_path)
            log(f"本地路径: {local_path}")
            if os.path.isdir(local_path):
                return self._upload_dir(local_path, class_path, recursive)
            return self._upload_file(local_path, class_path)
        except Exception as e:
            return False, f"上传失败: {str(e)}"

    def _upload_file(self, local_file: str, class_path: str) -> StepResult:
        remote_file = self._get_remote_path(local_file, class_path)
        ensure_sftp_dir(self.sftp, remote_file, self.platform)
        self.sftp.put(local_file, remote_file)
        return True, remote_file

    def _upload_dir(self, local_dir: str, class_path: str, recursive: bool) -> StepResult:
        remote_dir = self._get_remote_path(local_dir, class_path)
        try:
            self.sftp.stat(remote_dir)
        except IOError:
            self.sftp.mkdir(remote_dir)

        uploaded_files = []
        for item in os.listdir(local_dir):
            local_path = os.path.join(local_dir, item)
            if os.path.isdir(local_path):
                if recursive:
                    success, path = self._upload_dir(local_path, class_path, recursive)
                    uploaded_files.append((success, path))
            else:
                success, path = self._upload_file(local_path, class_path)
                uploaded_files.append((success, path))

        success_count = sum(1 for s, _ in uploaded_files if s)
        return True, f"{remote_dir} (上传了 {success_count}/{len(uploaded_files)} 个文件)"

    def close(self) -> None:
        if self.sftp:
            self.sftp.close()
        if self.ssh:
            self.ssh.close()

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


def upload_models(
    model_classes: Optional[List[str]] = None,
    ssh_config: Optional[dict] = None,
    modeling_config: Optional[dict] = None,
) -> StepResult:
    """上传模型源码到远程 Windchill。"""
    classes, ssh, mc = _require_args(model_classes, ssh_config, modeling_config)

    with WindchillSFTPUploader(
        hostname=ssh["hostname"],
        username=ssh["username"],
        password=ssh["password"],
        wt_home=mc["wt_home"],
        local_root=mc["local_root"],
        port=ssh["port"],
        platform=normalize_platform(ssh.get("platform")),
        known_hosts=str(ssh.get("known_hosts") or ""),
    ) as uploader:
        log(f"已连接到 {ssh['hostname']}", "success")

        for model_class in classes:
            class_path, class_name = model_class.rsplit(".", 1)
            local_file = f"{class_name}.java"
            log(f"正在上传: {local_file}")
            success, result = uploader.upload(
                local_file, "src/" + class_path.replace(".", "/"), recursive=True
            )
            if not success:
                return False, f"上传失败: {result}"
            log(f"上传成功 -> 远程位置: {result}", "success")

        return True, None


# ==================================================================== #
# 步骤 3：生成代码与 SQL（ant class + sql_script）
# ==================================================================== #
def generate_code(
    model_classes: Optional[List[str]] = None,
    ssh_config: Optional[dict] = None,
    modeling_config: Optional[dict] = None,
) -> StepResult:
    """执行 ``ant -f bin/tools.xml class`` 与 ``... sql_script`` 生成代码/SQL。"""
    classes, ssh, mc = _require_args(model_classes, ssh_config, modeling_config)

    with SmartWindchillExecutor(
        hostname=ssh["hostname"],
        username=ssh["username"],
        password=ssh["password"],
        wt_home=mc["wt_home"],
        port=ssh["port"],
        timeout=ssh["timeout"],
        platform=normalize_platform(ssh.get("platform")),
        known_hosts=str(ssh.get("known_hosts") or ""),
    ) as executor:
        # 用连接后（可能已自动探测）的平台生成命令
        platform = executor.platform
        # Windows：cd 已由 execute_windchill 管道内的 cd /d 处理，这里跳过
        if not is_windows(platform):
            success, status = executor.execute_command(cd_wt_home_cmd(mc["wt_home"], platform))
            if not success:
                log(f"进入Windchill目录失败: {status}", "error")
                return False, "进入Windchill目录失败"

        tools = ant_tools_path(platform)
        encoding = str(mc.get("encoding") or "utf-8").strip().lower() or "utf-8"
        if encoding not in ("utf-8", "gbk"):
            encoding = "utf-8"
        # tools.xml javac 属性是 class.encoding（默认 UTF-8）；-Dencoding 无效
        ant_enc = "GBK" if encoding == "gbk" else "UTF-8"
        # Windows：ant 用 Windchill 自带 ant（windchill shell 环境已配好 JDK）
        ant_prefix = (
            f'"{norm_remote(mc["wt_home"], platform)}\\ant\\bin\\ant.bat"'
            if is_windows(platform)
            else "ant"
        )
        commands = []
        for model_class in classes:
            class_path = model_class.replace(".", "/")
            package_path, class_name = class_path.rsplit("/", 1)
            # ant -f bin/tools.xml class -Dclass.includes=ext/app/.../*.java
            commands.append(
                f"{ant_prefix} -f {tools} class -Dclass.includes={package_path}/*.java "
                f"-Dclass.encoding={ant_enc}"
            )
        for model_class in classes:
            package_path, class_name = model_class.rsplit(".", 1)
            # ant -f bin/tools.xml sql_script -Dgen.input=ext.app...*
            commands.append(
                f"{ant_prefix} -f {tools} sql_script -Dgen.input={package_path}.* "
                f"-Dclass.encoding={ant_enc}"
            )
        commands = list(dict.fromkeys(commands))  # 去重

        if is_windows(platform):
            # Windows：全部 ant 任务一次管道执行（windchill.exe shell 只启动一次）
            success, status = executor.execute_windchill(commands)
            if not success:
                return False, f"生成失败: {status}"
            # 正向确认：每条 ant 命令都应产出 BUILD SUCCESSFUL（防超时截断假成功）
            if status.count("BUILD SUCCESSFUL") < len(commands):
                return False, f"生成失败（未确认全部 BUILD SUCCESSFUL，可能超时截断）: {status}"
            return True, None

        for i, (cmd_success, cmd_output) in enumerate(executor.execute_commands(commands)):
            if not cmd_success:
                return False, f"生成失败: {commands[i]}\n{cmd_output}"
            if "BUILD SUCCESSFUL" not in cmd_output:
                return False, f"生成失败（未确认 BUILD SUCCESSFUL，可能超时截断）: {commands[i]}\n{cmd_output}"
        return True, None


# ==================================================================== #
# 步骤 4：收集生成结果
# ==================================================================== #
class WindchillSFTPDownloader:
    """SFTP 下载器：按相对 WT_HOME 的路径回存到本地 ``local_base``。"""

    def __init__(
        self,
        hostname: str,
        username: str,
        password: str,
        wt_home: str,
        local_base: str,
        port: int = 22,
        platform: Optional[str] = None,
        known_hosts: str = "",
    ):
        self.hostname = hostname
        self.port = port
        self.username = username
        self.password = password
        self.platform = normalize_platform(platform)
        self.known_hosts = known_hosts
        self.remote_mod = remote_path_module(self.platform)  # 探测后按实际平台重建
        self.wt_home = str(wt_home).strip()
        self.local_base = os.path.normpath(os.path.expanduser(local_base))
        self.ssh = None
        self.sftp = None

        log(f"下载目录: {self.local_base}")

    def connect(self) -> bool:
        """建立 SFTP 连接。"""
        try:
            self.ssh = paramiko.SSHClient()
            tofu_connect(
                self.ssh,
                hostname=self.hostname,
                port=self.port,
                username=self.username,
                password=self.password,
                known_hosts_path=self.known_hosts or None,
                timeout=10,
                banner_timeout=15,
                auth_timeout=15,
            )
            # 未显式指定平台时自动探测，并按平台重建远程路径模块与 wt_home
            if self.platform is None:
                self.platform = detect_platform(self.ssh)
            log(f"远程服务器平台: {self.platform}")
            self.remote_mod = remote_path_module(self.platform)
            self.wt_home = norm_remote(self.wt_home, self.platform)
            self.sftp = self.ssh.open_sftp()
            return True
        except Exception as e:
            log(f"连接失败: {str(e)}", "error")
            return False

    def _ensure_local_dir(self, remote_path: str) -> str:
        """按相对 WT_HOME 的路径算出本地落盘路径并建目录。"""
        rel_path = self.remote_mod.relpath(remote_path, self.wt_home)
        rel_parts = [p for p in str(rel_path).replace("\\", "/").split("/") if p]
        local_path = os.path.join(self.local_base, *rel_parts)
        os.makedirs(os.path.dirname(local_path), exist_ok=True)
        return local_path

    def _is_dir(self, path: str) -> bool:
        """兼容 Windows sftp-server 缺失模式位的情况。"""
        return is_sftp_dir(self.sftp, path)

    def download_file(self, remote_path: str) -> StepResult:
        local_path = ""
        try:
            if self._is_dir(remote_path):
                return False, f"路径是目录不是文件: {remote_path}"
            local_path = self._ensure_local_dir(remote_path)
            self.sftp.get(remote_path, local_path)
            return True, local_path
        except Exception as e:
            if os.path.exists(local_path):
                os.remove(local_path)
                log(f"删除生成出错的临时文件 {local_path}", "warning")
            return False, f"下载失败: {str(e)}"

    def download_directory(self, remote_dir: str, recursive: bool = True) -> List[StepResult]:
        results: List[StepResult] = []
        try:
            for entry in self.sftp.listdir_attr(remote_dir):
                remote_path = join_remote(remote_dir, entry.filename, platform=self.platform)
                if self._is_dir(remote_path):
                    if recursive:
                        results.extend(self.download_directory(remote_path, recursive))
                else:
                    results.append(self.download_file(remote_path))
            return results
        except Exception as e:
            return [(False, f"目录下载失败: {str(e)}")]

    def download_from_relative(self, rel_path: str) -> StepResult:
        """按相对 WT_HOME 的路径下载文件或目录（如 ``db/sql3/...``）。"""
        remote_path = join_remote(self.wt_home, rel_path.lstrip("/\\"), platform=self.platform)
        if self._is_dir(remote_path):
            return self.download_directory(remote_path)
        return self.download_file(remote_path)

    def close(self) -> None:
        if getattr(self, "sftp", None):
            self.sftp.close()
        if getattr(self, "ssh", None):
            self.ssh.close()

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


#: 每个模型类需要回收的生成物清单（缺失的按 warning 跳过，不算失败）
RESULT_TEMPLATES = (
    "src/{package_path}/{class_name}.java",
    "src_gen/{package_path}/_{class_name}.java",
    "codebase/{package_path}/{class_name}.ClassInfo.ser",
    "codebase/{package_path}/{class_name}.class",
    "codebase/{package_path}/_{class_name}.class",
    "db/sql3/{package_path}/create_{class_name}_Table.sql",
    "db/sql3/{package_path}/create_{class_name}_Index.sql",
    "db/sql3/{package_path}/drop_{class_name}_Index.sql",
    "db/sql3/{package_path}/drop_{class_name}_Table.sql",
    "db/sql3/{package_path}/Make_pkg_model_Table.sql",
    "db/sql3/{package_path}/Make_pkg_model_Index.sql",
    "db/sql3/{package_path}/Drop_pkg_model_Table.sql",
    "db/sql3/{package_path}/Drop_pkg_model_Index.sql",
)

#: 关键产物：ClassInfo.ser 每个模型类都要有。
#: 建表 SQL 只对 Persistable 生成，UnPersistable / ObjectMappable 没有 ——
#: 整次任务至少收到一份 create_*_Table.sql（见 collect_files），与 _validate_dist 对齐。
REQUIRED_TEMPLATES = (
    "codebase/{package_path}/{class_name}.ClassInfo.ser",
)
_SQL_TABLE_TEMPLATE = "db/sql3/{package_path}/create_{class_name}_Table.sql"


def prepare_file_rel_paths(model_classes: List[str]) -> list[str]:
    """本次建模要清理的远程相对路径（仅文件，不含目录）。"""
    paths: list[str] = []
    for model_class in model_classes:
        package_path, class_name = model_class.replace(".", "/").rsplit("/", 1)
        for template in RESULT_TEMPLATES:
            paths.append(template.format(package_path=package_path, class_name=class_name))
    return list(dict.fromkeys(paths))


def cleanup_remote(
    model_classes: Optional[List[str]] = None,
    ssh_config: Optional[dict] = None,
    modeling_config: Optional[dict] = None,
) -> StepResult:
    """任务结束后清理远程本次类文件（成功 / 失败 / 取消均应调用；幂等）。

    范围与 prepare 删除清单一致（含上传的 ``src/.../*.java``）。清理失败返回
    ``(False, 原因)``，调用方应记警告而不覆盖原任务结果。
    """
    classes, ssh, mc = _require_args(model_classes, ssh_config, modeling_config)
    rel_files = prepare_file_rel_paths(classes)
    if not rel_files:
        return True, None

    with SmartWindchillExecutor(
        hostname=ssh["hostname"],
        username=ssh["username"],
        password=ssh["password"],
        wt_home=mc["wt_home"],
        port=ssh["port"],
        timeout=ssh["timeout"],
        platform=normalize_platform(ssh.get("platform")),
        known_hosts=str(ssh.get("known_hosts") or ""),
    ) as executor:
        platform = executor.platform
        commands = remove_file_cmds(mc["wt_home"], rel_files, platform)
        command_list = list(dict.fromkeys(commands))
        log(f"清理远程本次类文件（{len(rel_files)} 个路径）…")
        for i, (cmd_success, cmd_output) in enumerate(executor.execute_commands(command_list)):
            if not cmd_success:
                detail = cmd_output or command_list[i]
                return False, f"远程清理失败: {detail}"
        return True, None


def cleanup_package_dirs(
    model_classes: Optional[List[str]] = None,
    ssh_config: Optional[dict] = None,
    modeling_config: Optional[dict] = None,
) -> StepResult:
    """按配置的包路径前缀删除四棵子树下的目录（运维 / 任务收尾）。

    ``modeling_config["cleanup_prefixes"]`` 为空则跳过。前缀非法时返回失败文案。
    ``model_classes`` 保留仅为与其它步骤签名对齐，本函数不使用。
    """
    _ = model_classes
    if not ssh_config or not modeling_config:
        raise ValueError(
            "缺少 ssh_config / modeling_config：请通过 ModelingSession 或 wind-modeling CLI 注入"
        )
    ssh, mc = ssh_config, modeling_config
    raw_prefixes = mc.get("cleanup_prefixes") or ()
    if not raw_prefixes:
        return True, None
    try:
        rel_dirs = package_dir_rel_paths([str(item) for item in raw_prefixes])
    except PackagePrefixError as exc:
        return False, f"包前缀非法: {exc}"
    if not rel_dirs:
        return True, None

    with SmartWindchillExecutor(
        hostname=ssh["hostname"],
        username=ssh["username"],
        password=ssh["password"],
        wt_home=mc["wt_home"],
        port=ssh["port"],
        timeout=ssh["timeout"],
        platform=normalize_platform(ssh.get("platform")),
        known_hosts=str(ssh.get("known_hosts") or ""),
    ) as executor:
        platform = executor.platform
        commands = remove_dir_cmds(mc["wt_home"], rel_dirs, platform)
        command_list = list(dict.fromkeys(commands))
        log(f"按包前缀清理远程目录（{len(rel_dirs)} 个路径）…")
        for i, (cmd_success, cmd_output) in enumerate(executor.execute_commands(command_list)):
            if not cmd_success:
                detail = cmd_output or command_list[i]
                return False, f"包前缀清理失败: {detail}"
        return True, None


def collect_files(
    model_classes: Optional[List[str]] = None,
    ssh_config: Optional[dict] = None,
    modeling_config: Optional[dict] = None,
) -> StepResult:
    """下载生成物到本地 ``local_base``（缺失文件按 warning 记录，不中断）。"""
    classes, ssh, mc = _require_args(model_classes, ssh_config, modeling_config)

    with WindchillSFTPDownloader(
        hostname=ssh["hostname"],
        username=ssh["username"],
        password=ssh["password"],
        wt_home=mc["wt_home"],
        local_base=mc["local_base"],
        port=ssh["port"],
        platform=normalize_platform(ssh.get("platform")),
        known_hosts=str(ssh.get("known_hosts") or ""),
    ) as downloader:
        missing_required: list[str] = []
        got_sql = False
        for model_class in classes:
            package_path, class_name = model_class.replace(".", "/").rsplit("/", 1)
            for template in RESULT_TEMPLATES:
                remote_file = template.format(package_path=package_path, class_name=class_name)
                success, result = downloader.download_from_relative(remote_file)
                if success:
                    log(f"下载 {remote_file}: 成功 - {result}", "success")
                    if template == _SQL_TABLE_TEMPLATE:
                        got_sql = True
                else:
                    log(f"下载 {remote_file}: 失败 - {result}", "warning")
                    if template in REQUIRED_TEMPLATES:
                        missing_required.append(remote_file)
        if missing_required:
            return False, "关键产物下载失败: " + ", ".join(missing_required[:5])
        if not got_sql:
            return False, "关键产物下载失败: 缺少 create_*_Table.sql"
        return True, None


