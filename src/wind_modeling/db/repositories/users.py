"""用户 / 邀请码 / Session 仓储。"""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..base import utcnow
from ..models import InviteCodeRow, SessionRow, UserRow
from ...core.ids import new_id

__all__ = ["UserRepository", "InviteRepository", "SessionRepository"]


class UserRepository:
    def get(self, session: Session, user_id: str) -> Optional[UserRow]:
        return session.get(UserRow, user_id)

    def get_by_username(self, session: Session, username: str) -> Optional[UserRow]:
        stmt = select(UserRow).where(UserRow.username == username.strip())
        return session.scalars(stmt).first()

    def get_by_email(self, session: Session, email: str) -> Optional[UserRow]:
        stmt = select(UserRow).where(UserRow.email == email.strip())
        return session.scalars(stmt).first()

    def list_all(self, session: Session, *, limit: int = 200) -> list[UserRow]:
        stmt = select(UserRow).order_by(UserRow.created_at.desc()).limit(max(1, int(limit)))
        return list(session.scalars(stmt))

    def count_active_admins(self, session: Session, *, exclude_user_id: Optional[str] = None) -> int:
        stmt = select(UserRow).where(UserRow.role == "admin", UserRow.disabled.is_(False))
        rows = list(session.scalars(stmt))
        if exclude_user_id:
            rows = [r for r in rows if r.id != exclude_user_id]
        return len(rows)

    def create(
        self,
        session: Session,
        *,
        username: str,
        password_hash: str,
        role: str = "user",
        user_id: Optional[str] = None,
        display_name: str = "",
        email: Optional[str] = None,
        invited_by_user_id: Optional[str] = None,
        invite_code: Optional[str] = None,
    ) -> UserRow:
        row = UserRow(
            id=user_id or new_id(),
            username=username.strip(),
            password_hash=password_hash,
            role=role,
            disabled=False,
            display_name=(display_name or "").strip()[:64],
            email=email,
            invited_by_user_id=invited_by_user_id or None,
            invite_code=(invite_code or None),
            created_at=utcnow(),
        )
        session.add(row)
        session.flush()
        return row

    def list_invited_by(
        self, session: Session, inviter_id: str, *, limit: int = 8
    ) -> list[UserRow]:
        stmt = (
            select(UserRow)
            .where(UserRow.invited_by_user_id == inviter_id)
            .order_by(UserRow.created_at.desc())
            .limit(max(1, int(limit)))
        )
        return list(session.scalars(stmt))


class InviteRepository:
    def get(self, session: Session, code: str) -> Optional[InviteCodeRow]:
        return session.get(InviteCodeRow, code)

    def create(
        self,
        session: Session,
        *,
        created_by_user_id: str,
        max_uses: int = 1,
        expires_at: Optional[datetime] = None,
        code: Optional[str] = None,
    ) -> InviteCodeRow:
        # ≥128bit 熵：旧 token_hex(4) 仅 32bit，可被在线爆破
        raw = code or ("WM-INV-" + secrets.token_urlsafe(16))
        row = InviteCodeRow(
            code=raw,
            created_by_user_id=created_by_user_id,
            max_uses=max(1, int(max_uses)),
            use_count=0,
            expires_at=expires_at,
            revoked=False,
            created_at=utcnow(),
        )
        session.add(row)
        session.flush()
        return row

    def list_for(
        self,
        session: Session,
        *,
        created_by_user_id: Optional[str] = None,
        limit: int = 50,
    ) -> list[InviteCodeRow]:
        stmt = select(InviteCodeRow).order_by(InviteCodeRow.created_at.desc())
        if created_by_user_id:
            stmt = stmt.where(InviteCodeRow.created_by_user_id == created_by_user_id)
        stmt = stmt.limit(max(1, int(limit)))
        return list(session.scalars(stmt))

    def consume(self, session: Session, code: str) -> bool:
        row = self.get(session, code)
        if row is None or row.revoked:
            return False
        if row.expires_at is not None and row.expires_at < utcnow():
            return False
        if row.use_count >= row.max_uses:
            return False
        row.use_count = int(row.use_count) + 1
        session.flush()
        return True

    def revoke(self, session: Session, code: str) -> bool:
        row = self.get(session, code)
        if row is None:
            return False
        row.revoked = True
        session.flush()
        return True


class SessionRepository:
    def create(
        self,
        session: Session,
        *,
        user_id: str,
        ttl_hours: int = 168,
        session_id: Optional[str] = None,
    ) -> SessionRow:
        now = utcnow()
        row = SessionRow(
            id=session_id or secrets.token_urlsafe(32),
            user_id=user_id,
            expires_at=now + timedelta(hours=max(1, int(ttl_hours))),
            created_at=now,
        )
        session.add(row)
        session.flush()
        return row

    def get(self, session: Session, session_id: str) -> Optional[SessionRow]:
        return session.get(SessionRow, session_id)

    def delete(self, session: Session, session_id: str) -> bool:
        row = self.get(session, session_id)
        if row is None:
            return False
        session.delete(row)
        session.flush()
        return True

    def delete_for_user(self, session: Session, user_id: str) -> int:
        rows = list(
            session.scalars(select(SessionRow).where(SessionRow.user_id == user_id))
        )
        for row in rows:
            session.delete(row)
        session.flush()
        return len(rows)
