"""Agent ↔ Hub 通信协议。

为什么不是「把 SSH 字节流原样透传给网页」：那种隧道式做法断线即丢日志、
无法取消、无法重试、无法在节点掉线后转移任务。本协议是**结构化作业协议**：

- 每条消息都带 ``job_id``，日志天然归属任务，前端可按任务订阅；
- 作业按 ``job_id`` 幂等，重连重发不会产生脏任务；
- 取消、超时、失联转移都是协议级能力；
- 传输层可插拔（今天是 WebSocket + 二进制帧，将来换 HTTP 签名 URL 也不用动业务）。

帧格式
------
- **文本帧**：UTF-8 JSON，``{"t": "<类型>", "v": 1, ...}``；
- **二进制帧**：裸文件内容，前后由 ``blob.begin`` / ``blob.end`` 声明元信息。
  模型源码与生成物都是小文件（KB 级），直接走 WS 足够；大文件留待未来换传输层。

安全
----
- 首次连接用一次性**注册码**换发长期 ``worker_key``（只存 Agent 本地）；
- 每个任务附带 ``sig = HMAC-SHA256(worker_key, "job_id|exp")``，
  Agent 校验后才执行——防止第三方向 Agent 的连接注入假任务；
- 版本能力以注册码授权范围为准，**不接受 Agent 自称任意版本**。
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from typing import Any, Dict, Optional

__all__ = [
    "PROTOCOL_VERSION",
    "MSG",
    "new_worker_key",
    "new_pairing_code",
    "sign_job",
    "verify_job",
    "verify_job_payload",
    "sign_cancel",
    "verify_cancel",
    "sign_cleanup",
    "verify_cleanup",
    "make_frame",
    "parse_frame",
]

PROTOCOL_VERSION = 1

#: 二进制分片大小（WS 单帧别太大，避免中间设备丢包）
BLOB_CHUNK_SIZE = 64 * 1024

#: 任务签名有效期（秒）——过期后 Agent 拒绝执行，防止重放
JOB_SIGN_TTL_SECONDS = 3600


class MSG:
    """消息类型常量（字符串枚举的轻量替代，避免 import 成本）。"""

    # Agent → Hub
    HELLO = "hello"
    HEARTBEAT = "heartbeat"
    LOG = "log"
    JOB_ACCEPTED = "job.accepted"
    JOB_RESULT = "job.result"
    BLOB_BEGIN = "blob.begin"
    BLOB_END = "blob.end"
    PING = "ping"

    # Hub → Agent
    WELCOME = "welcome"
    JOB_ASSIGN = "job.assign"
    JOB_CANCEL = "job.cancel"
    BLOB_GET = "blob.get"
    CLEANUP_ASSIGN = "cleanup.assign"
    ERROR = "error"

    # Agent → Hub（运维清理）
    CLEANUP_RESULT = "cleanup.result"

    ALL = (
        HELLO, HEARTBEAT, LOG, JOB_ACCEPTED, JOB_RESULT, BLOB_BEGIN, BLOB_END, PING,
        WELCOME, JOB_ASSIGN, JOB_CANCEL, BLOB_GET, CLEANUP_ASSIGN, CLEANUP_RESULT, ERROR,
    )


# ── 密钥与签名 ───────────────────────────────────────────────────
def new_worker_key() -> str:
    """生成 Agent 长期密钥（256bit，hex）。"""
    return secrets.token_hex(32)


def new_pairing_code() -> str:
    """生成人类可抄的一次性注册码（4 组 4 位，去掉易混字符）。"""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # 无 I/O/0/1
    groups = ["".join(secrets.choice(alphabet) for _ in range(4)) for _ in range(4)]
    return "WM-" + "-".join(groups)


def _canonical_json(payload: Dict[str, Any]) -> str:
    """业务载荷的规范化序列化（签名双方必须逐字节一致）。"""
    import json

    return json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def _hmac_hex(worker_key: str, payload: str) -> str:
    return hmac.new(worker_key.encode(), payload.encode(), hashlib.sha256).hexdigest()


def sign_job(
    worker_key: str,
    job_id: str,
    *,
    expires_at: Optional[int] = None,
    payload: Optional[Dict[str, Any]] = None,
) -> dict:
    """给派发任务签名（Hub 侧）。

    - ``sig``：旧版载荷 ``job_id|expires``（兼容未升级的旧 Agent）；
    - ``payload_sig``：**全部业务字段**的规范化 JSON + job_id + expires。
      新 Agent 强制校验它，防止 MITM 保留合法 sig 篡改任务内容
      （model_classes / files / cleanup_prefixes 等）。
    """
    expires = int(expires_at or (time.time() + JOB_SIGN_TTL_SECONDS))
    out = {"sig": _hmac_hex(worker_key, f"{job_id}|{expires}"), "expires_at": expires}
    if payload is not None:
        out["payload_sig"] = _hmac_hex(
            worker_key, f"{_canonical_json(payload)}|{job_id}|{expires}"
        )
    return out


def verify_job_payload(
    worker_key: str,
    job_id: str,
    payload: Dict[str, Any],
    payload_sig: str,
    expires_at: int,
) -> bool:
    """Agent 侧校验任务**内容**签名（防篡改）。"""
    if not worker_key or not payload_sig:
        return False
    if int(expires_at) < int(time.time()):
        return False
    expected = _hmac_hex(
        worker_key, f"{_canonical_json(payload)}|{job_id}|{int(expires_at)}"
    )
    return hmac.compare_digest(expected, str(payload_sig))


def sign_cancel(worker_key: str, job_id: str, *, expires_at: Optional[int] = None) -> dict:
    """给取消指令签名（Hub 侧）。"""
    expires = int(expires_at or (time.time() + JOB_SIGN_TTL_SECONDS))
    return {
        "sig": _hmac_hex(worker_key, f"cancel|{job_id}|{expires}"),
        "expires_at": expires,
    }


def verify_cancel(worker_key: str, job_id: str, sig: str, expires_at: int) -> bool:
    """Agent 侧校验取消签名。"""
    if not worker_key or not sig:
        return False
    if int(expires_at or 0) < int(time.time()):
        return False
    expected = _hmac_hex(worker_key, f"cancel|{job_id}|{int(expires_at)}")
    return hmac.compare_digest(expected, str(sig))


def sign_cleanup(
    worker_key: str, request_id: str, *, expires_at: Optional[int] = None
) -> dict:
    """给运维清理指令签名（Hub 侧）。"""
    expires = int(expires_at or (time.time() + JOB_SIGN_TTL_SECONDS))
    payload = f"cleanup|{request_id}|{expires}"
    digest = hmac.new(worker_key.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return {"sig": digest, "expires_at": expires}


def verify_cleanup(worker_key: str, request_id: str, sig: str, expires_at: int) -> bool:
    """校验运维清理签名（Agent 侧）。"""
    if int(expires_at or 0) < int(time.time()):
        return False
    expected = sign_cleanup(worker_key, request_id, expires_at=int(expires_at))
    return hmac.compare_digest(expected["sig"], str(sig or ""))


def verify_job(worker_key: str, job_id: str, sig: str, expires_at: int) -> bool:
    """Agent 侧校验任务签名（防注入 / 防重放）。"""
    if not worker_key or not sig:
        return False
    if int(expires_at) < int(time.time()):
        return False
    expected = hmac.new(
        worker_key.encode(), f"{job_id}|{int(expires_at)}".encode(), hashlib.sha256
    ).hexdigest()
    return hmac.compare_digest(expected, str(sig))


# ── 帧构造与解析 ─────────────────────────────────────────────────
def make_frame(message_type: str, /, **payload: Any) -> Dict[str, Any]:
    """构造帧。参数是**仅位置**的，这样 ``kind=``、``type=`` 之类的业务字段
    可以安全地出现在 payload 里（协议里 ``blob`` 帧就有 ``kind`` 字段）。"""
    return {"t": message_type, "v": PROTOCOL_VERSION, **payload}


def parse_frame(raw: str) -> Dict[str, Any]:
    """解析文本帧；非法帧抛 ``ValueError``（调用方负责回 error）。"""
    import json

    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("帧必须是 JSON 对象")
    kind = str(data.get("t") or "")
    if kind not in MSG.ALL:
        raise ValueError(f"未知消息类型: {kind!r}")
    version = int(data.get("v") or PROTOCOL_VERSION)
    if version != PROTOCOL_VERSION:
        raise ValueError(f"协议版本不兼容: {version} != {PROTOCOL_VERSION}")
    return data