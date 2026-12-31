#!/usr/bin/env python
"""wind_modeling：Windchill 拉模在线建模平台的客户端 CLI，面向 AI agent 与人。

本质是一个 REST 客户端：只用 Python 标准库，以游客身份调用平台现有接口
（任务全流程 + 只读查询）。平台侧不需要任何改动，也不依赖平台安装包。
提交时把给定的 .java 原样上传、不解析源码（由平台校验）；``scan`` 是独立的识别命令，
不在建模流程里。

    python wind_modeling.py whoami
    python wind_modeling.py workers
    python wind_modeling.py run ./src/ext/app/model --worker local-wc11 --out ./dist

输出与退出码是给 agent 分支用的：结果 JSON 到 stdout，进度到 stderr，
错误是 stderr 上的 JSON（带 ``hint``）。完整说明见上一级的 SKILL.md。
"""

from __future__ import annotations

import argparse
import getpass
import io
import json
import os
import re
import secrets
import hashlib
import shutil
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from collections import deque
from datetime import datetime, timezone
from http.client import HTTPException
from pathlib import Path
from typing import Any, Callable, Dict, Iterator, List, Optional, Sequence, Set, Tuple

__version__ = "0.1.0"

DEFAULT_URL = "https://wind-modeling.okcode.cn"
API_PREFIX = "/api/v1"
USER_AGENT = f"windchill-modeling-skill/{__version__}"
HTTP_TIMEOUT = 30.0
DOWNLOAD_TIMEOUT = 300.0

POLL_SECONDS = 2.0
QUEUE_POLL_SECONDS = 10.0
DEFAULT_WAIT_TIMEOUT = 300.0
DEFAULT_TAIL = 200
#: 服务端单页上限（``/jobs/{id}/logs`` 的 ``limit`` 上界）
LOG_PAGE = 5000

#: 上传时跳过的构建 / 依赖目录；扫描模型类时再跳过生成物与产物目录
SKIP_DIRS = frozenset({"target", "build", "node_modules"})
SCAN_SKIP_DIRS = SKIP_DIRS | {"src_gen", "codebase", "db", "out", "dist"}
_TMP_SUFFIXES = (".bak", ".orig", ".tmp")

SKILL_NAME = "windchill-modeling"
_SKILL_TARGETS = {
    "agents": ".agents/skills",
}

URL_ENV = "WM_URL"
CONFIG_ENV = "WM_CONFIG"
_HISTORY_LIMIT = 100

# =====================================================================
# 退出码与错误
# =====================================================================

EXIT_OK = 0
EXIT_FAILED = 1
EXIT_USAGE = 2
EXIT_TIMEOUT = 3
EXIT_FORBIDDEN = 4
EXIT_CANCELED = 5
EXIT_UNREACHABLE = 6
EXIT_INTERRUPTED = 130

#: 任务终态 → 退出码。其余状态（queued / dispatching / running / canceling）都还在进行
EXIT_BY_STATUS = {
    "succeeded": EXIT_OK,
    "failed": EXIT_FAILED,
    "lost": EXIT_FAILED,
    "canceled": EXIT_CANCELED,
}

#: 需要登录身份、或资源不属于当前访客范围的状态码：不是「命令写错了」，改命令也没用
_ACCESS_STATUSES = (401, 403, 404)
#: 请求本身有问题：改命令或改输入
_BAD_REQUEST_STATUSES = (400, 422)

_HINTS = {
    "worker_required": "必须用 --worker 指定建模机；wind_modeling workers 查看可用建模机",
    "worker_not_found": "建模机 id 不存在；用 wind_modeling workers 重新查看",
    "upload_rejected": "只接受 .java 文件，且受文件数与大小限制；wind_modeling whoami 可查看平台上限",
    "no_model_classes": "源码须同时含 package 与 class/interface/enum 声明；检查是否传错了文件",
    "encoding_mismatch": "所有源码须统一为 UTF-8 或统一为 GBK，不能混传",
    "job_not_found": "任务不存在，或属于登录用户（游客看不到）；wind_modeling jobs --all 查看当前访客范围",
    "job_state_error": "任务当前状态不允许该操作；wind_modeling get <id> 查看状态",
    "no_results": "任务还没有可下载的产物（未成功或文件不存在）",
    "rate_limited": "操作过于频繁，稍后再试",
}

_STATUS_HINTS = {
    401: "该操作需要登录身份；CLI 目前只支持游客模式，请在网页端操作",
    403: "无权访问：该资源属于登录用户，游客身份只能访问当前访客范围里的任务",
    404: "地址或资源不存在；确认平台地址指向 Hub 根路径（含反向代理子路径），而不是 /app、/docs 页面",
    429: "操作过于频繁，稍后再试",
}


class HubError(Exception):
    """带机器可读 ``code`` 与给 agent 的 ``hint`` 的错误。"""

    def __init__(
        self,
        code: str,
        detail: str,
        *,
        status: int = 0,
        hint: str = "",
        exit_code: int = EXIT_FAILED,
        data: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail
        self.status = status
        self.hint = hint
        self.exit_code = exit_code
        self.data = data

    def to_dict(self) -> Dict[str, Any]:
        error: Dict[str, Any] = {
            "code": self.code,
            "detail": self.detail,
            "status": self.status,
            "hint": self.hint,
        }
        if self.data:
            error["data"] = self.data
        return {"error": error}


def usage_error(
    detail: str,
    *,
    code: str = "usage_error",
    hint: str = "",
    data: Optional[Dict[str, Any]] = None,
) -> HubError:
    return HubError(code, detail, exit_code=EXIT_USAGE, hint=hint, data=data)


def unreachable(detail: str) -> HubError:
    return HubError(
        "unreachable",
        detail,
        exit_code=EXIT_UNREACHABLE,
        hint="向用户确认平台是否可访问、地址是否正确；wind_modeling config show 查看当前地址",
    )


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


# =====================================================================
# 配置与本机提交记录
# =====================================================================

def config_path() -> Path:
    explicit = (os.environ.get(CONFIG_ENV) or "").strip()
    if explicit:
        return Path(explicit).expanduser()
    return Path.home() / ".wind-modeling" / "config.json"


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def load_config() -> Dict[str, Any]:
    raw = _read_json(config_path())
    raw = raw if isinstance(raw, dict) else {}
    worker = str(raw.get("default_worker") or "").strip()
    return {
        "url": str(raw.get("url") or DEFAULT_URL).strip(),
        "default_worker": worker or None,
    }


def save_config(*, url: Optional[str] = None, default_worker: Optional[str] = None) -> Dict[str, Any]:
    """合并写入：没传的字段保持原值。"""
    path = config_path()
    raw = _read_json(path)
    raw = dict(raw) if isinstance(raw, dict) else {}
    if url is not None:
        raw["url"] = url
    if default_worker is not None:
        raw["default_worker"] = default_worker
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return load_config()


def resolve_url(override: Optional[str] = None) -> str:
    """命令行 ``--url`` > 环境变量 ``WM_URL`` > 配置文件 > 默认（公网服务）。"""
    for candidate in (override, os.environ.get(URL_ENV), load_config()["url"]):
        text = (candidate or "").strip()
        if text:
            return text.rstrip("/")
    return DEFAULT_URL


def _history_path() -> Path:
    return config_path().parent / "history.json"


def load_history() -> List[Dict[str, Any]]:
    """本机提交过的任务，最新的在前；文件缺失或损坏都当作没有记录。

    游客凭据按平台地址保存——靠这份记录区分本机提交的与别人的。
    """
    raw = _read_json(_history_path())
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict) and item.get("id")]


def known_job_ids() -> Set[str]:
    return {str(item["id"]) for item in load_history()}


def record_submission(entry: Dict[str, Any]) -> None:
    """记一条本机提交的任务（最新的在前）。写失败静默忽略——记录只是辅助，不能拖垮提交。"""
    items = [item for item in load_history() if item.get("id") != entry.get("id")]
    try:
        path = _history_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps([entry, *items][:_HISTORY_LIMIT], ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except OSError:
        pass


# =====================================================================
# 输出：结果 JSON 到 stdout，进度到 stderr，错误为 JSON 到 stderr
# =====================================================================

_CELL_WIDTH = 40


def setup_stdio() -> None:
    """Windows 管道默认 GBK：统一成 UTF-8，避免中文或特殊字符把输出搞崩。"""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):
            pass


def dumps(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2, default=str)


def emit(data: Any, *, pretty: bool = False) -> None:
    print(render(data) if pretty else dumps(data))
    sys.stdout.flush()


def emit_line(data: Dict[str, Any]) -> None:
    """``logs --follow`` 用：每条日志一行 JSON。"""
    print(json.dumps(data, ensure_ascii=False, default=str))
    sys.stdout.flush()


def emit_error(payload: Dict[str, Any]) -> None:
    print(dumps(payload), file=sys.stderr)
    sys.stderr.flush()


def note(message: str) -> None:
    """进度行：只进 stderr，不污染 stdout 的 JSON。"""
    print(message, file=sys.stderr)
    sys.stderr.flush()


def _scalar(value: Any) -> bool:
    return value is None or isinstance(value, (bool, int, float, str))


def _cell(value: Any) -> str:
    if value is None:
        return ""
    text = ", ".join(str(item) for item in value) if isinstance(value, (list, tuple)) else str(value)
    return text if len(text) <= _CELL_WIDTH else text[: _CELL_WIDTH - 1] + "…"


def table(rows: Sequence[Dict[str, Any]]) -> str:
    rows = [row for row in rows if isinstance(row, dict)]
    if not rows:
        return "（空）"
    columns = [
        key for key, value in rows[0].items() if _scalar(value) or isinstance(value, (list, tuple))
    ]
    cells = [[_cell(row.get(key)) for key in columns] for row in rows]
    widths = [max(len(key), *(len(line[index]) for line in cells)) for index, key in enumerate(columns)]
    lines = ["  ".join(key.ljust(widths[index]) for index, key in enumerate(columns)).rstrip()]
    lines += [
        "  ".join(text.ljust(widths[index]) for index, text in enumerate(line)).rstrip()
        for line in cells
    ]
    return "\n".join(lines)


def _status_text(job: Dict[str, Any]) -> str:
    text = str(job.get("status_label") or job.get("status") or "")
    step = job.get("step")
    if step and step not in ("pending", "done"):
        text += f" · {job.get('step_label') or step}"
    return text


def _estimate_text(seconds: Any) -> str:
    try:
        return f"，预计等待约 {max(1, round(int(seconds) / 60))} 分钟"
    except (TypeError, ValueError):
        return ""


def _job_lines(job: Dict[str, Any]) -> List[str]:
    rows = [("任务", str(job["id"])), ("状态", _status_text(job))]
    rows.append(("建模机", job.get("worker_label") or job.get("worker_id") or "—"))
    rows.append(("模型类", ", ".join(job.get("model_classes") or []) or "—"))
    if job.get("label"):
        rows.append(("标签", str(job["label"])))
    if job.get("duration_seconds") is not None:
        rows.append(("耗时", f"{float(job['duration_seconds']):.1f}s"))
    if job.get("error"):
        rows.append(("错误", str(job["error"])))
    if job.get("timed_out"):
        rows.append(("等待", "已超时，任务仍在进行"))
    queue = job.get("queue")
    if job.get("status") == "queued" and isinstance(queue, dict):
        rows.append(
            (
                "排队",
                f"第 {queue.get('position')} 位，前面还有 {queue.get('ahead')} 个任务"
                + _estimate_text(queue.get("estimated_wait_seconds")),
            )
        )
    download = job.get("download")
    if isinstance(download, dict):
        rows.append(("产物目录", f"{download['out_dir']}（{download['count']} 个文件）"))
    rows.append(("网页", str(job.get("url") or "")))
    return [f"{label}: {value}" for label, value in rows]


def _log_line(item: Dict[str, Any]) -> str:
    ts = str(item.get("ts") or "")
    return (
        f"[{ts[11:19] if len(ts) >= 19 else ts}] {str(item.get('level') or ''):<7} "
        f"{str(item.get('step') or ''):<8} {item.get('message', '')}"
    )


def render(data: Any) -> str:
    """``--pretty`` 的人读格式；认不出的结构退回 JSON。"""
    if isinstance(data, dict):
        if "items" in data and "id" in data and "count" in data:
            return "\n".join(_log_line(item) for item in data["items"]) or "（没有日志）"
        if "id" in data and "status" in data:
            return "\n".join(_job_lines(data))
        for key in ("workers", "versions", "model_classes"):
            if key in data:
                body = table(data[key])
                extra = {k: v for k, v in data.items() if _scalar(v)}
                return ("\n".join(f"{k}: {v}" for k, v in extra.items()) + "\n\n" + body).strip()
        if isinstance(data.get("items"), list):
            return table(data["items"])
    if isinstance(data, list):
        return table(data)
    return dumps(data)


# =====================================================================
# HTTP：标准库 urllib，不引入第三方 HTTP 依赖
# =====================================================================


class Response(object):
    def __init__(self, status: int, headers: Dict[str, str], body: bytes) -> None:
        self.status = status
        self.headers = headers
        self.body = body


def _guest_cookie(url: str) -> str:
    """每个服务地址独立保存访客凭据，跨 CLI 进程复用。"""
    parts = urllib.parse.urlsplit(url)
    origin = parts.scheme + "://" + parts.netloc
    key = hashlib.sha256(origin.encode()).hexdigest()
    directory = config_path().parent / "guests"
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = directory / key
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        for _ in range(10):
            value = path.read_text(encoding="ascii").strip()
            if re.fullmatch(r"[A-Za-z0-9_-]{43}", value):
                return value
            time.sleep(0.02)
        raise OSError("访客凭据损坏，请检查 " + str(path))
    value = secrets.token_urlsafe(32)
    with os.fdopen(fd, "w", encoding="ascii") as stream:
        stream.write(value)
    return value


def urllib_transport(
    method: str,
    url: str,
    headers: Dict[str, str],
    body: Optional[bytes],
    timeout: float = HTTP_TIMEOUT,
) -> Response:
    request = urllib.request.Request(url, data=body, method=method, headers=headers)
    request.add_unredirected_header("Cookie", "wm_guest=" + _guest_cookie(url))
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return Response(
                response.status,
                {key.lower(): value for key, value in response.headers.items()},
                response.read(),
            )
    except urllib.error.HTTPError as exc:
        return Response(
            exc.code,
            {key.lower(): value for key, value in (exc.headers.items() if exc.headers else [])},
            exc.read(),
        )


def normalize_base_url(raw: str) -> str:
    """补全协议头、去掉尾部斜杠；只允许 http / https。"""
    text = (raw or "").strip().rstrip("/")
    if text and "://" not in text:
        text = "http://" + text
    scheme, _, rest = text.partition("://")
    if scheme not in ("http", "https") or not rest:
        raise usage_error(
            f"平台地址无效: {raw!r}",
            hint="地址应形如 https://wind-modeling.okcode.cn 或 http://host:8080/modeling",
        )
    return f"{scheme}://{rest}"


def encode_multipart(
    fields: Dict[str, str], files: Sequence[Tuple[str, str, bytes]]
) -> Tuple[bytes, str]:
    """拼 ``multipart/form-data``，返回 ``(请求体, Content-Type)``。

    文件名按 UTF-8 原始字节写入 ``filename``：服务端（Starlette）按 charset 解码，不做百分号解码。
    """
    boundary = "----windmodeling" + secrets.token_hex(16)
    parts: List[bytes] = []
    for name, value in fields.items():
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n".encode()
            + value.encode("utf-8")
            + b"\r\n"
        )
    for name, filename, content in files:
        safe_name = filename.replace('"', "").replace("\r", "").replace("\n", "")
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"; filename=\"".encode()
            + safe_name.encode("utf-8")
            + b'"\r\nContent-Type: application/octet-stream\r\n\r\n'
            + content
            + b"\r\n"
        )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}; charset=utf-8"


def limits_from_info(info: Any) -> Dict[str, int]:
    """上传上限：取平台 ``/system/info`` 的值，缺项用平台默认值兜底。"""
    raw = info.get("limits") if isinstance(info, dict) else None
    raw = raw if isinstance(raw, dict) else {}

    def pick(key: str, fallback: int) -> int:
        try:
            return int(raw.get(key) or fallback)
        except (TypeError, ValueError):
            return fallback

    return {
        "max_upload_files": pick("max_upload_files", 50),
        "max_upload_bytes": pick("max_upload_bytes", 32 * 1024 * 1024),
        "max_job_bytes": pick("max_job_bytes", 64 * 1024 * 1024),
    }


def _exit_code_for(status: int) -> int:
    """HTTP 状态 → 退出码：请求本身有问题（参数、文件不符合平台规则）算「改命令 / 改输入」，不算任务失败。"""
    if status in _ACCESS_STATUSES:
        return EXIT_FORBIDDEN
    if status in _BAD_REQUEST_STATUSES:
        return EXIT_USAGE
    return EXIT_FAILED


class HubClient(object):
    def __init__(
        self,
        base_url: str,
        *,
        transport: Optional[Callable[..., Response]] = None,
    ) -> None:
        self.base_url = normalize_base_url(base_url)
        self._transport = transport or urllib_transport

    # ---- 基础 -------------------------------------------------------

    def job_url(self, job_id: str) -> str:
        """网页任务详情链接（前端是 hash 路由）。"""
        return f"{self.base_url}/app#/jobs/{job_id}"

    def request(
        self,
        method: str,
        path: str,
        *,
        params: Optional[Dict[str, Any]] = None,
        body: Optional[bytes] = None,
        content_type: str = "",
        timeout: float = HTTP_TIMEOUT,
    ) -> Response:
        url = self.base_url + API_PREFIX + path
        if params:
            query = urllib.parse.urlencode(
                {key: value for key, value in params.items() if value not in (None, "")}
            )
            if query:
                url += "?" + query
        headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
        if content_type:
            headers["Content-Type"] = content_type
        try:
            return self._transport(method, url, headers, body, timeout)
        except (urllib.error.URLError, OSError, HTTPException) as exc:
            raise unreachable(f"平台不可达: {self.base_url}（{exc}）") from exc

    def _error(self, response: Response) -> HubError:
        try:
            payload = json.loads(response.body.decode("utf-8")) if response.body else {}
        except ValueError:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        detail = payload.get("detail")
        if isinstance(detail, list):  # FastAPI 参数校验错误
            detail = "；".join(str(item.get("msg", item)) for item in detail if isinstance(item, dict))
        status = response.status
        code = str(payload.get("code") or f"http_{status}")
        return HubError(
            code,
            str(detail or f"请求失败（HTTP {status}）"),
            status=status,
            hint=_HINTS.get(code) or _STATUS_HINTS.get(status, ""),
            exit_code=_exit_code_for(status),
        )


    def _decode(self, response: Response) -> Any:
        if response.status >= 400:
            raise self._error(response)
        if not response.body:
            return None
        try:
            return json.loads(response.body.decode("utf-8"))
        except ValueError:
            raise HubError(
                "bad_response",
                f"平台返回了无法解析的内容（HTTP {response.status}）",
                status=response.status,
                hint="确认平台地址指向 Hub 根路径（含反向代理子路径），而不是 /app、/docs 页面",
            ) from None

    @staticmethod
    def _job_path(job_id: str, suffix: str = "") -> str:
        return f"/jobs/{urllib.parse.quote(job_id, safe='')}{suffix}"

    # ---- 平台信息 ---------------------------------------------------

    def info(self) -> Dict[str, Any]:
        return self._decode(self.request("GET", "/system/info"))

    def workers(self) -> List[Dict[str, Any]]:
        return self._decode(self.request("GET", "/workers"))

    def versions(self) -> List[Dict[str, Any]]:
        return self._decode(self.request("GET", "/workers/versions"))

    def stats(self) -> Dict[str, Any]:
        return self._decode(self.request("GET", "/system/stats"))

    # ---- 任务 -------------------------------------------------------

    def submit(
        self,
        files: Sequence[Tuple[str, bytes]],
        *,
        worker: str,
        version: str = "",
        label: str = "",
        submitted_by: str = "",
    ) -> Dict[str, Any]:
        fields = {
            "requested_version": version,
            "preferred_worker_id": worker,
            "label": label,
            "submitted_by": submitted_by,
        }
        body, content_type = encode_multipart(
            fields, [("files", name, content) for name, content in files]
        )
        return self._decode(self.request("POST", "/jobs", body=body, content_type=content_type))

    def job(self, job_id: str) -> Dict[str, Any]:
        return self._decode(self.request("GET", self._job_path(job_id)))

    def queue(self, job_id: str) -> Dict[str, Any]:
        return self._decode(self.request("GET", self._job_path(job_id, "/queue")))

    def list_jobs(
        self, *, statuses: Sequence[str] = (), limit: int = 50, offset: int = 0
    ) -> Dict[str, Any]:
        return self._decode(
            self.request(
                "GET",
                "/jobs",
                params={"status": ",".join(statuses), "limit": limit, "offset": offset},
            )
        )

    def logs(self, job_id: str, *, since_seq: int = 0, limit: int = 1000) -> Dict[str, Any]:
        return self._decode(
            self.request(
                "GET", self._job_path(job_id, "/logs"), params={"since_seq": since_seq, "limit": limit}
            )
        )

    def cancel(self, job_id: str) -> Dict[str, Any]:
        return self._decode(self.request("POST", self._job_path(job_id, "/cancel")))

    def retry(self, job_id: str) -> Dict[str, Any]:
        return self._decode(self.request("POST", self._job_path(job_id, "/retry")))

    def results(self, job_id: str) -> Dict[str, Any]:
        return self._decode(self.request("GET", self._job_path(job_id, "/results")))

    def download(self, job_id: str) -> bytes:
        response = self.request("GET", self._job_path(job_id, "/download"), timeout=DOWNLOAD_TIMEOUT)
        if response.status >= 400:
            raise self._error(response)
        return response.body


# =====================================================================
# 源码识别规则：只给独立的 scan 命令用。提交（submit / run）不解析源码，
# 文件原样上传，由平台校验。规则与平台服务端一致（平台用
# wind_modeling.services.class_parser；这里不能 import 平台包，所以照规则重写，
# tests 里有两者一致性的测试）
# =====================================================================

_PACKAGE_LINE_RE = re.compile(r"^package\s+([a-zA-Z0-9_.]+)\s*;")
_PACKAGE_RE = re.compile(r"^\s*package\s+([A-Za-z_][\w.]*)\s*;", re.MULTILINE)
_PUBLIC_TYPE_RE = re.compile(r"public\s+(?:class|interface|enum)\s+([a-zA-Z0-9_]+)")
_TYPE_RE = re.compile(r"\b(?:class|interface|enum|record)\s+[A-Za-z_]\w*")
#: 文件名回退为类名时的白名单：必须是合法 Java 标识符（与服务端同一道防线）
_IDENTIFIER_RE = re.compile(r"^[A-Za-z_$][A-Za-z0-9_$]*$")
#: 建模注解（``com.ptc.windchill.annotations.metadata``）：带这些注解的类才是模型类
_MODEL_ANNOTATION_RE = re.compile(r"@(?:[\w.]+\.)?GenAs(Persistable|BinaryLink|UnPersistable)\b")
_COMMENT_RE = re.compile(r"/\*.*?\*/|//[^\n]*", re.DOTALL)


def _strip_comments(text: str) -> str:
    """去掉 Java 注释：javadoc 里提到 ``@GenAsPersistable`` 不代表这个类是模型类。"""
    return _COMMENT_RE.sub(" ", text)


def parse_model_class(path: Path, encoding: str = "utf-8") -> Tuple[Optional[str], str, str]:
    """解析单个 ``.java``：返回 ``(FQCN, 跳过原因, 说明)``。

    可解析时后两项为空串；跳过时原因为 ``missing_package`` / ``missing_type``
    或读取、解析失败的错误文本，说明是给用户看的一句话。
    """
    try:
        source = path.read_text(encoding=encoding, errors="replace")
    except (OSError, ValueError) as exc:
        return None, str(exc), f"读取失败（{exc}）"
    if not _PACKAGE_RE.search(source):
        return None, "missing_package", "缺少 package 声明，无法确定模型类全路径，已跳过"
    if not _TYPE_RE.search(source):
        return None, "missing_type", "未找到 class/interface/enum 声明，已跳过"

    package = None
    for line in source.splitlines():
        line = line.strip()
        if not line or line.startswith("//") or line.startswith("/*"):
            continue
        match = _PACKAGE_LINE_RE.match(line)
        if match:
            package = match.group(1)
        break
    match = _PUBLIC_TYPE_RE.search(source)
    if match:
        class_name = match.group(1)
    else:
        class_name = path.stem
        if not _IDENTIFIER_RE.match(class_name):
            reason = f"文件名不能作为类名（含 shell/Java 非法字符）: {path.name}"
            return None, reason, f"解析失败（{reason}）"
    return (f"{package}.{class_name}" if package else class_name), "", ""


def _is_temp(path: Path) -> bool:
    return path.name.startswith((".", "~$")) or path.name.endswith(_TMP_SUFFIXES)


def _skip_dir(part: str) -> bool:
    return part.startswith(".") or part in SKIP_DIRS


def collect_sources(items: Sequence[str]) -> Dict[str, Path]:
    """把命令行路径整理成 ``{相对路径: 绝对路径}``（按相对路径排序）。

    目录递归取 ``*.java``，相对路径以该目录为根（保留包路径）；单文件用文件名。
    与服务端 ``sanitize_rel_path`` 同样跳过隐藏文件与编辑器临时文件。
    """
    files: Dict[str, Path] = {}
    rejected: List[str] = []

    def add(rel: str, found: Path) -> None:
        if rel in files and files[rel] != found:
            raise usage_error(
                f"相对路径重复: {rel}",
                hint=f"改传它们的共同父目录，以保留包路径（{files[rel]} 与 {found}）",
            )
        files[rel] = found

    for item in items:
        path = Path(item).expanduser()
        if path.is_dir():
            try:
                found_files = sorted(path.rglob("*.java"))
            except OSError as exc:
                raise usage_error(f"无法扫描目录 {item}: {exc}") from exc
            for found in found_files:
                rel = found.relative_to(path)
                if _is_temp(found) or any(_skip_dir(part) for part in rel.parts[:-1]):
                    continue
                if found.is_file():
                    add(rel.as_posix(), found)
        elif not path.exists():
            raise usage_error(f"路径不存在: {item}")
        elif path.suffix.lower() != ".java":
            rejected.append(f"{item}（只接受 .java）")
        else:
            add(path.name, path)

    if rejected:
        raise usage_error(
            "不支持的文件: " + "、".join(rejected),
            hint="平台只接受 .java 文件",
        )
    return dict(sorted(files.items()))


def scan_models(root: Path) -> Dict[str, Any]:
    """识别项目里的模型源码：带 ``@GenAs*`` 建模注解的手写 ``.java``。

    同时核对产物是否已在项目里（``codebase/``、``src_gen/``、``db/sql3/`` 相对 ``root``），
    并列出它引用到的其它模型类——这些通常要一起建模，否则建模机上编译不过。
    """
    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        raise usage_error(f"目录不存在: {root}")
    found: List[Dict[str, Any]] = []
    sources: Dict[str, str] = {}
    scanned = 0
    for dirpath, dirnames, filenames in os.walk(str(root)):
        dirnames[:] = sorted(
            name for name in dirnames if not _skip_dir(name) and name not in SCAN_SKIP_DIRS
        )
        for name in sorted(filenames):
            if not name.lower().endswith(".java"):
                continue
            path = Path(dirpath) / name
            if _is_temp(path):
                continue
            scanned += 1
            try:
                text = _strip_comments(path.read_bytes().decode("utf-8", errors="replace"))
            except OSError:
                continue
            kinds = sorted(set(_MODEL_ANNOTATION_RE.findall(text)))
            if not kinds:
                continue
            fqcn, _reason, _message = parse_model_class(path)
            rel = path.relative_to(root).as_posix()
            key = fqcn or path.stem
            found.append(
                {
                    "class": key,
                    "file": rel,
                    "annotations": [f"GenAs{kind}" for kind in kinds],
                }
            )
            sources[key] = text

    by_simple: Dict[str, List[str]] = {}
    for key in sources:
        by_simple.setdefault(key.rsplit(".", 1)[-1], []).append(key)
    for item in found:
        class_name = item["class"].rsplit(".", 1)[-1]
        text = sources[item["class"]]
        # 被源码提到的其它模型类（按简单类名整词匹配）：只是提示，足以看出成对建模的类
        mentioned = [
            name
            for name in by_simple
            if name != class_name and re.search(r"\b%s\b" % re.escape(name), text)
        ]
        item["related"] = sorted(fqcn for name in mentioned for fqcn in by_simple[name])
        class_name = item["class"]
        package_path, simple = (
            class_name.rsplit(".", 1) if "." in class_name else ("", class_name)
        )
        package_path = package_path.replace(".", "/")
        has_classinfo = (root / "codebase" / package_path / f"{simple}.ClassInfo.ser").is_file()
        item["has_classinfo"] = has_classinfo
        item["has_src_gen"] = (root / "src_gen" / package_path / f"_{simple}.java").is_file()
        item["has_sql"] = (root / "db" / "sql3" / package_path / f"create_{simple}_Table.sql").is_file()
        item["modeled"] = has_classinfo

    found.sort(key=lambda entry: entry["class"])
    return {
        "root": str(root),
        "scanned": scanned,
        "layout": {name: (root / name).is_dir() for name in ("src", "src_gen", "codebase", "db")},
        "count": len(found),
        "unmodeled": sum(1 for entry in found if not entry["modeled"]),
        "model_classes": found,
    }
# =====================================================================
# 任务：轮询、日志、下载
# =====================================================================

def _decorated(client: HubClient, job: Dict[str, Any], *, known: Optional[Set[str]] = None) -> Dict[str, Any]:
    """任务对象附上网页链接与「是否本机提交过」。"""
    known = known_job_ids() if known is None else known
    return {**job, "url": client.job_url(job["id"]), "local": job["id"] in known}


def _norm_level(value: Any) -> str:
    """日志级别归一：别名与服务端 ``core.logs`` 保持一致，收敛到四个标准级别。"""
    key = str(value or "").strip().lower()
    aliases = {
        "warn": "warning",
        "err": "error",
        "fail": "error",
        "failed": "error",
        "ok": "success",
        "done": "success",
        "succ": "success",
        "debug": "info",
    }
    return aliases.get(key, key)


def iter_logs(client: HubClient, job_id: str, *, since_seq: int = 0) -> Iterator[Dict[str, Any]]:
    """按 ``since_seq`` 分页取完。服务端只有「从某序号往后取」，没有「最后 N 行」。"""
    since = since_seq
    while True:
        items = client.logs(job_id, since_seq=since, limit=LOG_PAGE).get("items") or []
        if not items:
            return
        for item in items:
            yield item
        if len(items) < LOG_PAGE:
            return
        since = int(items[-1]["seq"])


def _queue_note(client: HubClient, job_id: str, last_position: Optional[int]) -> Optional[int]:
    try:
        view = client.queue(job_id)
    except HubError:
        return last_position
    position = view.get("position")
    if position is None or position == last_position:
        return last_position
    note(f"[wait] 排队中 · 前面还有 {view.get('ahead', '?')} 个任务" + _estimate_text(view.get("estimated_wait_seconds")))
    return position


def poll_until_terminal(
    client: HubClient,
    job_id: str,
    *,
    timeout: float = DEFAULT_WAIT_TIMEOUT,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = _sleep,
) -> Tuple[int, Dict[str, Any]]:
    """轮询到任务终态，返回 ``(退出码, 任务对象)``；超时返回 ``(3, 带 timed_out 的任务对象)``。

    ``clock`` / ``sleep`` 可注入，测试不必真等。
    """
    deadline = clock() + max(0.0, timeout)
    last_state: Tuple[Any, ...] = ()
    last_position: Optional[int] = None
    next_queue_check = 0.0
    while True:
        job = client.job(job_id)
        status = str(job.get("status") or "")
        now = clock()
        if status == "queued":
            if now >= next_queue_check:
                next_queue_check = now + QUEUE_POLL_SECONDS
                last_position = _queue_note(client, job_id, last_position)
        state = (status, job.get("step"))
        if state != last_state:
            last_state = state
            if status != "queued":
                note(f"[wait] {_status_text(job)}")
        if status in EXIT_BY_STATUS:
            if status != "succeeded":
                note(
                    f"[wait] 任务未成功: {job.get('error') or status}；"
                    f"wind_modeling logs {job_id} --level error 查看日志"
                )
            return EXIT_BY_STATUS[status], _decorated(client, job)
        if now >= deadline:
            return EXIT_TIMEOUT, {**_decorated(client, job), "timed_out": True}
        sleep(min(POLL_SECONDS, max(0.0, deadline - now)))


def default_out_dir(job_id: str) -> Path:
    return Path.cwd() / "dist" / f"modeling_{job_id}"


def _inside(root: Path, target: Path) -> bool:
    return root in target.parents


def extract_zip(data: bytes, out_dir: Path, *, overwrite: bool = False) -> Dict[str, Any]:
    """解压到 ``out_dir``，目录结构原样保留。**默认不覆盖**内容不同的已有文件。

    - 目标位置已有**内容相同**的文件：不算冲突，跳过不写（重复下载是幂等的）；
    - 已有**内容不同**的文件：默认一个文件都不写，抛用法错误（退出码 2）并列出冲突；
      ``overwrite=True`` 才替换。
    """
    out_dir = Path(out_dir).expanduser()
    root = out_dir.resolve()
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        plan: List[Tuple[Path, bytes]] = []
        conflicts: List[str] = []
        identical = 0
        for info in archive.infolist():
            if info.is_dir():
                continue
            target = (root / info.filename).resolve()
            if not _inside(root, target):
                raise usage_error(
                    f"压缩包内路径越界，已拒绝解压: {info.filename}",
                    code="unsafe_zip_entry",
                )
            content = archive.read(info)
            if target.exists():
                try:
                    same = target.is_file() and target.read_bytes() == content
                except OSError:
                    same = False
                if same:
                    identical += 1
                    continue
                if not overwrite:
                    conflicts.append(info.filename)
                    continue
            plan.append((target, content))
        if conflicts:
            raise usage_error(
                f"目标目录里已有 {len(conflicts)} 个内容不同的文件，未写入任何文件",
                code="overwrite_conflict",
                hint="确认替换请加 --overwrite；要先行比对就换个目录，或去掉 --out",
                data={"out_dir": str(out_dir), "conflicts": conflicts},
            )
        root.mkdir(parents=True, exist_ok=True)
        files: List[str] = []
        for target, content in plan:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
            files.append(target.relative_to(root).as_posix())
    return {
        "out_dir": str(out_dir),
        "count": len(files) + identical,
        "files": sorted(files),
        "identical": identical,
    }


def _download(client: HubClient, job_id: str, out: Optional[str], overwrite: bool) -> Dict[str, Any]:
    out_dir = Path(out).expanduser() if out else default_out_dir(job_id)
    return extract_zip(client.download(job_id), out_dir, overwrite=overwrite)


def _require_known(job_id: str, force: bool) -> None:
    """游客按客户端隔离：默认只允许改本机提交过的任务。"""
    if not force and job_id not in known_job_ids():
        raise usage_error(
            "该任务不是本机提交的（游客按客户端隔离）",
            code="not_local_job",
            hint="确认要操作别人的任务请加 --force；取消另需 --yes",
        )


# =====================================================================
# 命令
# =====================================================================

def _client(args: argparse.Namespace) -> HubClient:
    return HubClient(resolve_url(getattr(args, "url", None)))


def _pretty(args: argparse.Namespace) -> bool:
    return bool(getattr(args, "pretty", False))


def _worker_brief(worker: Dict[str, Any]) -> Dict[str, Any]:
    capabilities = worker.get("capabilities") or {}
    enabled = bool(worker.get("enabled"))
    status = str(worker.get("status") or "")
    return {
        "id": worker.get("id"),
        "label": worker.get("label") or worker.get("id"),
        "kind": worker.get("kind"),
        "status": status,
        "enabled": enabled,
        # 能接任务：已启用，且在线或忙碌（忙碌 = 提交后排队）
        "available": enabled and status in ("online", "busy"),
        "wc_versions": list(capabilities.get("wc_versions") or []),
        "current_job_id": worker.get("current_job_id"),
    }


def _read_all(files: Dict[str, Path]) -> List[Tuple[str, bytes]]:
    try:
        return [(rel, path.read_bytes()) for rel, path in files.items()]
    except OSError as exc:
        raise usage_error(f"读取源码失败: {exc}") from exc


def _default_label(files: Dict[str, Path]) -> str:
    """默认标签取前两个文件名（不带扩展名）。"""
    names = sorted({Path(rel).stem for rel in files})
    return ("、".join(names[:2]) + (f" 等 {len(names)} 个" if len(names) > 2 else ""))[:200]


def _worker_choices(workers: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [{"id": item.get("id"), "label": item.get("label"), "available": _worker_brief(item)["available"]} for item in workers]


def resolve_worker(client: HubClient, wanted: str) -> Dict[str, Any]:
    """把 ``--worker`` 解析成建模机：可以是 id、名称（label）或 yaml 里的 id（``source_key`` 冒号后一段）。

    只做名称 → id 的换算，**不会替用户挑机器**（产品规则：必须指定建模机）。
    """
    workers = client.workers()
    text = wanted.strip()
    lowered = text.lower()

    def aliases(item: Dict[str, Any]) -> List[str]:
        key = str(item.get("source_key") or "")
        return [str(item.get("id") or ""), str(item.get("label") or ""), key, key.partition(":")[2]]

    matched = [item for item in workers if item.get("id") == text]
    if not matched:
        matched = [item for item in workers if any(alias.lower() == lowered for alias in aliases(item) if alias)]
    if len(matched) != 1:
        raise usage_error(
            f"建模机不存在: {wanted}" if not matched else f"建模机名称不唯一: {wanted}",
            code="worker_not_found",
            hint="wind_modeling workers 查看可用建模机（--worker 可写 id 或名称）"
            + ("" if not matched else "；名称重复时请改用 id"),
            data={"workers": _worker_choices(workers)},
        )
    worker = _worker_brief(matched[0])
    if not worker["enabled"]:
        note(f"[submit] 注意：建模机 {worker['label']} 已停用，任务会一直排队")
    elif not worker["available"]:
        note(f"[submit] 建模机 {worker['label']} 当前 {worker['status']}：任务会排队等待这台机，不会改派")
    return worker


def _default_submitter() -> str:
    try:
        user = getpass.getuser()
    except (KeyError, OSError):
        user = "unknown"
    return f"cli@{user}"[:64]


def _submit(args: argparse.Namespace, client: HubClient) -> Tuple[Dict[str, Any], Dict[str, Path]]:
    """把命令行给的文件原样提交：不解析源码，由平台校验。"""
    files = collect_sources(args.paths)
    if not files:
        raise usage_error(
            "没有找到 .java 文件",
            hint="检查路径；目录会递归查找 .java，并跳过 target / build / node_modules",
        )

    worker = ((args.worker or "").strip() or (load_config()["default_worker"] or "")).strip()
    if not worker:
        raise usage_error(
            "必须指定建模机",
            code="worker_required",
            hint="用 --worker 指定；wind_modeling workers 查看可用建模机，或 config init --worker 设默认值",
        )
    worker_id = resolve_worker(client, worker)["id"]
    job = client.submit(
        _read_all(files),
        worker=worker_id,
        version=args.version,
        label=args.label if args.label is not None else _default_label(files),
        submitted_by=args.as_name or _default_submitter(),
    )
    record_submission(
        {
            "id": job["id"],
            "label": job.get("label"),
            "worker": worker_id,
            "files": list(files),
            "submitted_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    return job, files


def _finish(client: HubClient, job_id: str, args: argparse.Namespace, *, always: bool) -> int:
    """``wait`` / ``run`` 的收尾：等到终态，成功则按需下载，再输出。"""
    code, result = poll_until_terminal(client, job_id, timeout=args.timeout)
    if code == EXIT_OK and (always or args.out):
        try:
            result["download"] = _download(client, job_id, args.out, args.overwrite)
        except HubError as exc:
            exc.data = {**(exc.data or {}), "job_id": job_id, "status": result.get("status")}
            raise
    emit(result, pretty=_pretty(args))
    return code


def cmd_whoami(args: argparse.Namespace) -> int:
    client = _client(args)
    info = client.info()
    emit(
        {
            "url": client.base_url,
            "reachable": True,
            "role": "guest",
            "platform_version": info.get("version"),
            "limits": limits_from_info(info),
            "config_path": str(config_path()),
        },
        pretty=_pretty(args),
    )
    return EXIT_OK


def cmd_workers(args: argparse.Namespace) -> int:
    workers = [_worker_brief(item) for item in _client(args).workers()]
    emit({"workers": workers}, pretty=_pretty(args))
    return EXIT_OK


def cmd_versions(args: argparse.Namespace) -> int:
    emit({"versions": _client(args).versions()}, pretty=_pretty(args))
    return EXIT_OK


def cmd_status(args: argparse.Namespace) -> int:
    stats = _client(args).stats()
    emit(
        {
            "queue_depth": stats.get("queue_depth"),
            "active": stats.get("active"),
            "by_version": stats.get("by_version"),
            "workers": [_worker_brief(item) for item in stats.get("worker_list") or []],
        },
        pretty=_pretty(args),
    )
    return EXIT_OK


def cmd_scan(args: argparse.Namespace) -> int:
    scan = scan_models(Path(args.root))
    shown = scan["model_classes"]
    if args.unmodeled:
        shown = [item for item in shown if not item["modeled"]]
    emit({**scan, "shown": len(shown), "model_classes": shown}, pretty=_pretty(args))
    return EXIT_OK


def cmd_submit(args: argparse.Namespace) -> int:
    client = _client(args)
    job, files = _submit(args, client)
    note(f"[submit] 已提交 {job['id']} · {len(files)} 个文件 · 等待建模机")
    emit(_decorated(client, job), pretty=_pretty(args))
    return EXIT_OK


def cmd_run(args: argparse.Namespace) -> int:
    client = _client(args)
    job, files = _submit(args, client)
    note(
        f"[run] 已提交 {job['id']} · {len(files)} 个文件 · 最长等待 {int(args.timeout)} 秒"
    )
    return _finish(client, job["id"], args, always=True)


def cmd_wait(args: argparse.Namespace) -> int:
    return _finish(_client(args), args.job_id, args, always=False)


def cmd_jobs(args: argparse.Namespace) -> int:
    client = _client(args)
    known = known_job_ids()
    statuses = {text.strip() for text in args.status.split(",") if text.strip()}

    if args.all:
        data = client.list_jobs(statuses=sorted(statuses), limit=args.limit)
        items = [_decorated(client, job, known=known) for job in data.get("items") or []]
        emit({"scope": "guest_pool", "total": data.get("total"), "items": items}, pretty=_pretty(args))
        return EXIT_OK

    items: List[Dict[str, Any]] = []
    for entry in load_history()[: args.limit]:
        try:
            job = client.job(str(entry["id"]))
        except HubError as exc:
            if exc.exit_code != EXIT_FORBIDDEN:
                raise
            # 任务已不属于当前访客范围（或已被删除）：留个占位，不让整个列表失败
            items.append(
                {"id": entry["id"], "status": "inaccessible", "label": entry.get("label", ""), "local": True}
            )
            continue
        if statuses and job.get("status") not in statuses:
            continue
        items.append(_decorated(client, job, known=known))
    payload: Dict[str, Any] = {"scope": "local", "items": items}
    if not items and not statuses:
        payload["hint"] = "本机还没有提交记录；wind_modeling jobs --all 查看当前访客的全部任务"
    emit(payload, pretty=_pretty(args))
    return EXIT_OK


def cmd_get(args: argparse.Namespace) -> int:
    client = _client(args)
    job = client.job(args.job_id)
    result = _decorated(client, job)
    if job.get("status") == "queued":
        try:
            result["queue"] = client.queue(args.job_id)
        except HubError:
            pass
    emit(result, pretty=_pretty(args))
    return EXIT_OK


def _wanted(item: Dict[str, Any], level: str) -> bool:
    return not level or _norm_level(item.get("level")) == _norm_level(level)


def cmd_logs(args: argparse.Namespace) -> int:
    client = _client(args)
    pretty = _pretty(args)
    if args.follow:
        return _follow_logs(
            client, args.job_id, args.level, tail=args.tail, since_seq=args.since_seq, pretty=pretty
        )

    tail = 0 if args.since_seq else max(0, args.tail)
    keep: Any = deque(maxlen=tail or None)
    last_seq = args.since_seq
    for item in iter_logs(client, args.job_id, since_seq=args.since_seq):
        last_seq = max(last_seq, int(item.get("seq") or 0))
        if _wanted(item, args.level):
            keep.append(item)
    emit(
        {"id": args.job_id, "count": len(keep), "next_seq": last_seq, "items": list(keep)},
        pretty=pretty,
    )
    return EXIT_OK


def _follow_logs(
    client: HubClient, job_id: str, level: str, *, tail: int, since_seq: int, pretty: bool
) -> int:
    """先补尾部若干行，再按 ``since_seq`` 续拉到任务终态。

    终态前最后落下的日志也要输出：所以顺序是「先查状态，终态后再清一次尾」。
    """
    since = since_seq

    def pump() -> None:
        nonlocal since
        for item in iter_logs(client, job_id, since_seq=since):
            since = max(since, int(item.get("seq") or 0))
            if _wanted(item, level):
                _print_log(job_id, item, pretty)

    if not since:
        keep: Any = deque(maxlen=tail or None)
        for item in iter_logs(client, job_id):
            since = max(since, int(item.get("seq") or 0))
            if _wanted(item, level):
                keep.append(item)
        for item in keep:
            _print_log(job_id, item, pretty)
    while True:
        pump()
        job = client.job(job_id)
        status = str(job.get("status") or "")
        if status in EXIT_BY_STATUS:
            pump()
            if pretty:
                note(f"[logs] 任务{_status_text(job)}")
            else:
                emit_line({"id": job_id, "status": status, "seq": since, "follow_done": True})
            return EXIT_BY_STATUS[status]
        _sleep(POLL_SECONDS)


def _print_log(job_id: str, item: Dict[str, Any], pretty: bool) -> None:
    if pretty:
        sys.stdout.write(_log_line(item) + "\n")
        sys.stdout.flush()
    else:
        emit_line({"id": job_id, **item})


def cmd_cancel(args: argparse.Namespace) -> int:
    if not args.yes:
        raise usage_error("取消任务需要显式确认: 加 --yes", hint="先向用户确认后再执行")
    _require_known(args.job_id, args.force)
    client = _client(args)
    emit(_decorated(client, client.cancel(args.job_id)), pretty=_pretty(args))
    return EXIT_OK


def cmd_retry(args: argparse.Namespace) -> int:
    _require_known(args.job_id, args.force)
    client = _client(args)
    emit(_decorated(client, client.retry(args.job_id)), pretty=_pretty(args))
    return EXIT_OK


def cmd_results(args: argparse.Namespace) -> int:
    client = _client(args)
    emit(
        {**_decorated(client, {"id": args.job_id}), **client.results(args.job_id)},
        pretty=_pretty(args),
    )
    return EXIT_OK


def cmd_download(args: argparse.Namespace) -> int:
    client = _client(args)
    result = _decorated(client, client.job(args.job_id))
    result["download"] = _download(client, args.job_id, args.out, args.overwrite)
    emit(result, pretty=_pretty(args))
    return EXIT_OK


def cmd_config_init(args: argparse.Namespace) -> int:
    url = getattr(args, "url", None)
    config = save_config(
        url=normalize_base_url(url) if url else None,
        default_worker=(args.worker or "").strip() or None,
    )
    emit(
        {"config_path": str(config_path()), **config},
        pretty=_pretty(args),
    )
    return EXIT_OK


def cmd_config_show(args: argparse.Namespace) -> int:
    config = load_config()
    emit(
        {
            "config_path": str(config_path()),
            "url": resolve_url(getattr(args, "url", None)),
            **{key: value for key, value in config.items() if key != "url"},
            "history_count": len(load_history()),
        },
        pretty=_pretty(args),
    )
    return EXIT_OK


def cmd_skill_install(args: argparse.Namespace) -> int:
    source = Path(__file__).resolve().parents[1]
    if not (source / "SKILL.md").is_file():
        raise HubError(
            "skill_missing",
            f"脚本不在 skill 目录里（上一级找不到 SKILL.md）: {source}",
            hint="请从完整的 skill 目录运行，或重新拷贝 skills/windchill-modeling/",
        )
    base = Path.cwd() if args.project else Path.home()
    installed: List[Dict[str, Any]] = []
    for target in args.target or ["agents"]:
        dest = base / _SKILL_TARGETS[target] / SKILL_NAME
        existed = (dest / "SKILL.md").is_file()
        if dest.exists() and not existed:
            raise HubError(
                "skill_conflict",
                f"目标目录已存在且不是本 skill: {dest}",
                hint="请先手动处理该目录",
            )
        if existed:
            shutil.rmtree(dest)  # 整目录替换：源里删掉的文件不会残留在安装副本里
        shutil.copytree(source, dest, ignore=shutil.ignore_patterns("__pycache__"))
        installed.append({"target": target, "path": str(dest), "updated": existed})
    emit(
        {
            "skill": SKILL_NAME,
            "version": __version__,
            "installed": installed,
            "next": "重启或新开会话让 agent 发现 skill；之后说「用 windchill-modeling 拉模」即可",
        },
        pretty=_pretty(args),
    )
    return EXIT_OK


# =====================================================================
# 参数解析与入口
# =====================================================================

class JsonArgumentParser(argparse.ArgumentParser):
    """用法错误也走 JSON 错误体（退出码 2），agent 不必解析 argparse 的自由文本。"""

    def error(self, message: str) -> None:  # type: ignore[override]
        emit_error(usage_error(f"参数错误: {message}", hint="wind_modeling <命令> --help 查看用法").to_dict())
        self.exit(EXIT_USAGE)


def _sub(sub, name: str, handler, *, help: str) -> "JsonArgumentParser":
    parser = sub.add_parser(name, help=help)
    # 子命令上也可挂 --url / --pretty；SUPPRESS 保证没写时不覆盖全局解析结果
    parser.add_argument("--url", default=argparse.SUPPRESS, help="平台地址（本次调用覆盖配置）")
    parser.add_argument("--pretty", action="store_true", default=argparse.SUPPRESS, help="人读格式输出")
    parser.set_defaults(handler=handler)
    return parser


def _add_submit_args(parser: "JsonArgumentParser") -> None:
    parser.add_argument("paths", nargs="+", metavar="路径", help=".java 文件或目录（目录递归取 .java）")
    parser.add_argument("--worker", default=None, help="建模机 id（省略用 config 里的默认建模机）")
    parser.add_argument("--version", default="", help="Windchill 版本（省略由建模机决定）")
    parser.add_argument("--label", default=None, help="任务标签（默认取前两个文件名）")
    parser.add_argument("--as", dest="as_name", default="", help="提交人显示名（默认 cli@<系统用户名>）")


def _add_out_args(parser: "JsonArgumentParser") -> None:
    parser.add_argument("--out", default=None, help="产物目录（默认 ./dist/modeling_<任务id>/）")
    parser.add_argument("--overwrite", action="store_true", help="允许替换目标目录里内容不同的已有文件")


def build_parser() -> "JsonArgumentParser":
    parser = JsonArgumentParser(
        prog="wind_modeling",
        description="Windchill 拉模在线建模平台客户端：以游客身份经 REST 调用（默认输出 JSON）",
    )
    parser.add_argument("--version", action="version", version=f"wind_modeling {__version__}")
    parser.add_argument("--url", default=None, help="平台地址（覆盖 WM_URL 与配置文件）")
    parser.add_argument("--pretty", action="store_true", help="人读格式输出（默认 JSON）")
    parser.set_defaults(url=None, pretty=False)
    sub = parser.add_subparsers(dest="command", metavar="<命令>")

    _sub(sub, "whoami", cmd_whoami, help="连通性检查：平台地址、身份、版本、上传上限")
    _sub(sub, "workers", cmd_workers, help="建模机列表")
    _sub(sub, "versions", cmd_versions, help="当前可用 Windchill 版本")
    _sub(sub, "status", cmd_status, help="队列与建模机概览")

    scan = _sub(sub, "scan", cmd_scan, help="识别项目里的模型源码（带 @GenAs* 注解的类）及产物现状")
    scan.add_argument("root", nargs="?", default=".", help="项目目录（默认当前目录）")
    scan.add_argument("--unmodeled", action="store_true", help="只列出还没有 ClassInfo.ser 的模型类")

    _add_submit_args(_sub(sub, "submit", cmd_submit, help="上传 .java 并提交任务"))

    run = _sub(sub, "run", cmd_run, help="提交 + 等待 + 下载一条龙")
    _add_submit_args(run)
    _add_out_args(run)
    run.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_WAIT_TIMEOUT,
        help=f"最长等待秒数，超时退出码 3（默认 {int(DEFAULT_WAIT_TIMEOUT)}；0 = 只查一次）",
    )

    jobs = _sub(sub, "jobs", cmd_jobs, help="列出本机提交过的任务（--all：当前访客的全部任务）")
    jobs.add_argument("--all", action="store_true", help="列当前访客的全部任务（当前凭据可见）")
    jobs.add_argument("--status", default="", help="逗号分隔：queued,running,succeeded…")
    jobs.add_argument("--limit", type=int, default=20)

    get = _sub(sub, "get", cmd_get, help="任务详情（排队中附队列位置）")
    get.add_argument("job_id")

    logs = _sub(sub, "logs", cmd_logs, help="任务日志")
    logs.add_argument("job_id")
    logs.add_argument("--tail", type=int, default=DEFAULT_TAIL, help=f"最后 N 条（默认 {DEFAULT_TAIL}；0 = 全部）")
    logs.add_argument("--since-seq", dest="since_seq", type=int, default=0, help="从该序号之后取（给了则不再截尾）")
    logs.add_argument("--level", default="", help="只看某级别：info / success / warning / error")
    logs.add_argument("--follow", action="store_true", help="持续输出到任务结束")

    wait = _sub(sub, "wait", cmd_wait, help="阻塞到任务终态")
    wait.add_argument("job_id")
    wait.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_WAIT_TIMEOUT,
        help=f"最长等待秒数，超时退出码 3（默认 {int(DEFAULT_WAIT_TIMEOUT)}；0 = 只查一次）",
    )
    _add_out_args(wait)

    cancel = _sub(sub, "cancel", cmd_cancel, help="取消任务（仅限本机提交过的任务）")
    cancel.add_argument("job_id")
    cancel.add_argument("--yes", action="store_true", help="确认取消")
    cancel.add_argument("--force", action="store_true", help="允许操作非本机提交的任务")

    retry = _sub(sub, "retry", cmd_retry, help="重试任务（仅限本机提交过的任务）")
    retry.add_argument("job_id")
    retry.add_argument("--force", action="store_true", help="允许操作非本机提交的任务")

    results = _sub(sub, "results", cmd_results, help="产物清单")
    results.add_argument("job_id")

    download = _sub(sub, "download", cmd_download, help="下载产物 ZIP 并解压")
    download.add_argument("job_id")
    _add_out_args(download)

    config = sub.add_parser("config", help="本机配置（平台地址、默认建模机）")
    config_sub = config.add_subparsers(dest="action", metavar="<init|show>", required=True)
    init = _sub(config_sub, "init", cmd_config_init, help="写入配置（--url 平台地址）")
    init.add_argument("--worker", default=None, help="默认建模机 id")
    _sub(config_sub, "show", cmd_config_show, help="查看配置")

    skill = sub.add_parser("skill", help="把本 skill 安装到 agent 的 skills 目录")
    skill_sub = skill.add_subparsers(dest="action", metavar="<install>", required=True)
    install = _sub(skill_sub, "install", cmd_skill_install, help="拷贝整个 skill 目录")
    install.add_argument(
        "--target",
        action="append",
        choices=sorted(_SKILL_TARGETS),
        default=None,
        help="安装目标，可多次（默认 agents）",
    )
    install.add_argument("--project", action="store_true", help="装到当前目录的项目级 skills 目录")

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    setup_stdio()
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:  # --help / --version / 用法错误
        code = exc.code
        return code if isinstance(code, int) else EXIT_OK
    handler = getattr(args, "handler", None)
    if handler is None:
        parser.print_help()
        return EXIT_OK
    try:
        return handler(args)
    except HubError as exc:
        emit_error(exc.to_dict())
        return exc.exit_code
    except KeyboardInterrupt:
        emit_error(
            {
                "error": {
                    "code": "interrupted",
                    "detail": "已中断",
                    "status": 0,
                    "hint": "平台上的任务不受影响；wind_modeling jobs 查看本机提交的任务，wait <任务id> 继续等待",
                }
            }
        )
        return EXIT_INTERRUPTED


if __name__ == "__main__":
    sys.exit(main())
