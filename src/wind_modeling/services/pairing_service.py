"""注册码服务：把「谁能接入我的 Windchill」的授权显式化。

流程::

    管理员在「建模机」页生成注册码（可限定版本、可用次数、有效期）
        → 用户在自己的建模机上把它填进 worker 配置
        → Agent 首次握手时被核销，换发长期密钥（只回传一次）
        → 之后用密钥认领，管理员可随时「停用节点」断掉它

明文存储是**有意为之**：注册码是短时一次性凭据，运维需要能复制出来给同事，
平台本身不暴露也不外网（限流/WAF 列入后期规划）。
"""

from __future__ import annotations

from typing import Optional, Sequence

from ..core.errors import PairingError
from ..db import Database
from ..db.base import utcnow
from ..db.repositories import PairingRepository
from ..execution.protocol import new_pairing_code

__all__ = ["PairingService"]

#: 注册码分组显示（便于口头核对）：WM-XXXX-XXXX-XXXX-XXXX
DEFAULT_TTL_SECONDS = 24 * 3600
DEFAULT_MAX_USES = 1


class PairingService:
    def __init__(self, db: Database) -> None:
        self._db = db
        self.pairing = PairingRepository()

    def create(
        self,
        *,
        label: str = "",
        allowed_versions: Sequence[str] = (),
        max_uses: int = DEFAULT_MAX_USES,
        ttl_seconds: float = DEFAULT_TTL_SECONDS,
    ) -> dict:
        code = new_pairing_code()
        with self._db.write_session() as session:
            row = self.pairing.create(
                session,
                code=code,
                label=label,
                allowed_versions=list(allowed_versions or ()),
                max_uses=max_uses,
                expires_in_seconds=ttl_seconds,
            )
            payload = _to_dict(row)
        payload["code"] = code  # 明文仅在创建时返回一次
        return payload

    def list(self, *, limit: int = 50) -> list[dict]:
        with self._db.read_session() as session:
            return [_to_dict(row) for row in self.pairing.list(session, limit=limit)]

    def revoke(self, code: str) -> bool:
        with self._db.write_session() as session:
            return self.pairing.revoke(session, code)

    def get(self, code: str) -> Optional[dict]:
        from ..db.models import PairingCodeRow

        with self._db.read_session() as session:
            row = session.get(PairingCodeRow, code)
            return _to_dict(row) if row else None


def _to_dict(row) -> dict:
    expires_at = row.expires_at
    expired = bool(expires_at and expires_at < utcnow())
    used_up = row.uses >= row.max_uses
    if row.revoked:
        state = "revoked"
    elif expired:
        state = "expired"
    elif used_up:
        state = "used"
    else:
        state = "active"
    return {
        "code": row.code,
        "label": row.label,
        "allowed_versions": list(row.allowed_versions or []),
        "max_uses": row.max_uses,
        "uses": row.uses,
        "state": state,
        "revoked": bool(row.revoked),
        "worker_id": row.worker_id,
        "expires_at": expires_at.isoformat() if expires_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }