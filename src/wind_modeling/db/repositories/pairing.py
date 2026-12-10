"""注册码仓储（Agent 配对）。

注册码是**一次性**的：``consume`` 用条件更新原子完成「校验 + 计数 + 绑定」，
避免并发重放。
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional, Sequence

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ..base import utcnow
from ..models import PairingCodeRow
from ...core.worker import version_matches

__all__ = ["PairingCodeRow", "PairingRepository"]


class PairingRepository:
    def create(
        self,
        session: Session,
        *,
        code: str,
        label: str = "",
        allowed_versions: Sequence[str] = (),
        max_uses: int = 1,
        expires_in_seconds: float = 86400.0,
    ) -> PairingCodeRow:
        now = utcnow()
        from datetime import timedelta

        row = PairingCodeRow(
            code=code,
            label=label or "",
            allowed_versions=list(allowed_versions or []),
            max_uses=max(1, int(max_uses)),
            uses=0,
            expires_at=now + timedelta(seconds=max(60.0, float(expires_in_seconds))),
            revoked=False,
            worker_id=None,
            created_at=now,
        )
        session.add(row)
        session.flush()
        return row

    def consume(
        self,
        session: Session,
        *,
        code: str,
        worker_id: str,
        requested_versions: Optional[Sequence[str]] = None,
        now: Optional[datetime] = None,
    ) -> PairingCodeRow:
        """校验并核销注册码；不合法抛 :class:`PairingError`。

        校验项：存在 / 未吊销 / 未过期 / 未用尽 / 声明版本在授权范围内。
        """
        from ...core.errors import PairingError

        moment = now or utcnow()
        row = session.get(PairingCodeRow, code)
        if row is None:
            raise PairingError("注册码无效")
        if row.revoked:
            raise PairingError("注册码已被吊销")
        expires_at = row.expires_at
        if expires_at is not None and expires_at < moment:
            raise PairingError("注册码已过期")
        if row.uses >= row.max_uses:
            raise PairingError("注册码已被使用")

        allowed = list(row.allowed_versions or [])
        if allowed:
            offered = [str(v) for v in (requested_versions or [])] or ["*"]
            # 逐版本校验（all 语义）：声明的每个具体版本都必须在授权范围内，
            # 不得夹带未授权版本蒙混过关。"*" 表示「接受注册码授权范围」
            # （gateway 会强制把节点能力定为授权范围，不构成越权）。
            from ...core.worker import normalize_version_request

            for want in offered:
                if normalize_version_request(want) is None:
                    continue
                if not any(version_matches(item, want) for item in allowed):
                    raise PairingError(
                        f"该注册码仅授权版本 {', '.join(allowed)}，节点声明的是 "
                        f"{', '.join(offered)}"
                    )

        stmt = (
            update(PairingCodeRow)
            .where(
                PairingCodeRow.code == code,
                PairingCodeRow.revoked.is_(False),
                PairingCodeRow.uses < PairingCodeRow.max_uses,
                PairingCodeRow.expires_at >= moment,
            )
            .values(uses=PairingCodeRow.uses + 1, worker_id=worker_id)
        )
        if not session.execute(stmt).rowcount:
            raise PairingError("注册码已被并发使用，请重新生成")
        session.refresh(row)
        return row

    def revoke(self, session: Session, code: str) -> bool:
        row = session.get(PairingCodeRow, code)
        if row is None:
            return False
        row.revoked = True
        session.flush()
        return True

    def list(self, session: Session, *, limit: int = 50) -> list[PairingCodeRow]:
        stmt = (
            select(PairingCodeRow)
            .order_by(PairingCodeRow.created_at.desc())
            .limit(max(1, int(limit)))
        )
        return list(session.scalars(stmt))