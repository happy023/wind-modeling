"""用户鉴权：密码、Session、邀请注册、bootstrap admin。"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
from dataclasses import dataclass
from datetime import timedelta
from typing import Optional

from ..db import Database
from ..db.base import utcnow
from ..db.models import UserRow
from ..db.repositories.users import InviteRepository, SessionRepository, UserRepository
from ..settings import Settings

__all__ = [
    "Actor",
    "AuthService",
    "AuthError",
    "GUEST_PRIORITY",
    "USER_PRIORITY",
    "SESSION_COOKIE",
    "hash_password",
    "verify_password",
]

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

logger = logging.getLogger("wind_modeling.auth")

SESSION_COOKIE = "wm_session"
GUEST_PRIORITY = 0
USER_PRIORITY = 10

_PBKDF2_ITERS = 120_000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("ascii"), _PBKDF2_ITERS
    ).hex()
    return f"pbkdf2_sha256${_PBKDF2_ITERS}${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, iters_s, salt, digest = stored.split("$", 3)
    except ValueError:
        return False
    if algo != "pbkdf2_sha256":
        return False
    try:
        iters = int(iters_s)
    except ValueError:
        return False
    check = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("ascii"), iters
    ).hex()
    return hmac.compare_digest(check, digest)


@dataclass(frozen=True, slots=True)
class Actor:
    role: str  # guest | user | admin
    user_id: Optional[str] = None
    username: Optional[str] = None
    guest_owner: Optional[str] = None

    @property
    def is_admin(self) -> bool:
        return self.role == "admin"

    @property
    def is_authenticated(self) -> bool:
        return self.role in ("user", "admin") and bool(self.user_id)

    def can_see_job(self, owner_user_id: Optional[str]) -> bool:
        if self.is_admin:
            return True
        if self.role == "guest":
            return bool(self.guest_owner) and owner_user_id == self.guest_owner
        return owner_user_id == self.user_id

    def to_dict(self) -> dict:
        return {
            "role": self.role,
            "user_id": self.user_id,
            "username": self.username,
            "authenticated": self.is_authenticated,
        }


GUEST = Actor(role="guest")


class AuthService:
    def __init__(self, db: Database, settings: Settings) -> None:
        self._db = db
        self._settings = settings
        self.users = UserRepository()
        self.invites = InviteRepository()
        self.sessions = SessionRepository()

    def bootstrap_admins(self) -> list[str]:
        """按 ``WIND_MODELING_BOOTSTRAP_ADMIN`` 种子 admin；已存在则跳过。"""
        raw = (self._settings.bootstrap_admin or "").strip()
        if not raw:
            return []
        created: list[str] = []
        for chunk in raw.split(","):
            chunk = chunk.strip()
            if not chunk or ":" not in chunk:
                continue
            username, password = chunk.split(":", 1)
            username = username.strip()
            password = password.strip()
            if not username or not password:
                continue
            with self._db.write_session() as session:
                if self.users.get_by_username(session, username) is not None:
                    continue
                self.users.create(
                    session,
                    username=username,
                    password_hash=hash_password(password),
                    role="admin",
                )
                created.append(username)
                logger.info("已种子 admin 用户: %s", username)
        return created

    def resolve_session(self, session_id: Optional[str]) -> Actor:
        if not session_id:
            return GUEST
        with self._db.read_session() as session:
            row = self.sessions.get(session, session_id)
            if row is None:
                return GUEST
            if row.expires_at < utcnow():
                return GUEST
            user = self.users.get(session, row.user_id)
            if user is None or user.disabled:
                return GUEST
            role = user.role if user.role in ("user", "admin") else "user"
            return Actor(role=role, user_id=user.id, username=user.username)

    def login(self, username: str, password: str) -> tuple[Actor, str]:
        with self._db.write_session() as session:
            user = self.users.get_by_username(session, username)
            if user is None or user.disabled or not verify_password(password, user.password_hash):
                raise AuthError("用户名或密码错误")
            sess = self.sessions.create(
                session,
                user_id=user.id,
                ttl_hours=self._settings.session_ttl_hours,
            )
            role = user.role if user.role in ("user", "admin") else "user"
            actor = Actor(role=role, user_id=user.id, username=user.username)
            return actor, sess.id

    def logout(self, session_id: Optional[str]) -> None:
        if not session_id:
            return
        with self._db.write_session() as session:
            self.sessions.delete(session, session_id)

    def create_invite(
        self,
        actor: Actor,
        *,
        max_uses: int = 1,
        ttl_hours: Optional[int] = None,
    ) -> dict:
        if not actor.is_authenticated:
            raise AuthError("需要登录", code="unauthorized", status=401)
        # 默认 7 天有效期：邀请码不再永久有效，收窄在线爆破窗口
        if ttl_hours is not None and ttl_hours > 0:
            expires_at = utcnow() + timedelta(hours=int(ttl_hours))
        else:
            expires_at = utcnow() + timedelta(hours=168)
        with self._db.write_session() as session:
            row = self.invites.create(
                session,
                created_by_user_id=actor.user_id or "",
                max_uses=max_uses,
                expires_at=expires_at,
            )
            return _invite_dict(row)

    def list_invites(self, actor: Actor, *, limit: int = 50) -> list[dict]:
        if not actor.is_authenticated:
            raise AuthError("需要登录", code="unauthorized", status=401)
        with self._db.read_session() as session:
            created_by = None if actor.is_admin else actor.user_id
            rows = self.invites.list_for(
                session, created_by_user_id=created_by, limit=limit
            )
            return [_invite_dict(row) for row in rows]

    def revoke_invite(self, actor: Actor, code: str) -> bool:
        if not actor.is_authenticated:
            raise AuthError("需要登录", code="unauthorized", status=401)
        with self._db.write_session() as session:
            row = self.invites.get(session, code)
            if row is None:
                return False
            if not actor.is_admin and row.created_by_user_id != actor.user_id:
                raise AuthError("无权吊销此邀请码", code="forbidden", status=403)
            return self.invites.revoke(session, code)

    def register(self, *, code: str, username: str, password: str) -> Actor:
        username = (username or "").strip()
        if not username:
            raise AuthError("用户名不能为空", code="bad_request", status=400)
        # 与改密/重置同一标准：拒空串/纯空格，并设最小长度
        if password is None or not password.strip():
            raise AuthError("密码不能为空", code="bad_request", status=400)
        if len(password) < 8:
            raise AuthError("密码至少 8 位", code="bad_request", status=400)
        with self._db.write_session() as session:
            if self.users.get_by_username(session, username) is not None:
                raise AuthError("用户名已存在", code="username_taken", status=409)
            invite = self.invites.get(session, code.strip())
            if invite is None:
                raise AuthError("邀请码无效或已用尽", code="invalid_invite", status=400)
            invited_by = invite.created_by_user_id or None
            invite_code = invite.code
            if not self.invites.consume(session, code.strip()):
                raise AuthError("邀请码无效或已用尽", code="invalid_invite", status=400)
            user = self.users.create(
                session,
                username=username,
                password_hash=hash_password(password),
                role="user",
                invited_by_user_id=invited_by,
                invite_code=invite_code,
            )
            return Actor(role="user", user_id=user.id, username=user.username)

    def me_profile(self, actor: Actor) -> dict:
        base = actor.to_dict()
        if not actor.is_authenticated or not actor.user_id:
            return base
        with self._db.read_session() as session:
            user = self.users.get(session, actor.user_id)
            if user is None:
                return base
            base.update(_profile_fields(user))
            return base

    def update_me(
        self,
        actor: Actor,
        *,
        display_name: Optional[str] = None,
        email: Optional[str] = None,
        email_provided: bool = False,
    ) -> dict:
        if not actor.is_authenticated or not actor.user_id:
            raise AuthError("需要登录", code="unauthorized", status=401)
        with self._db.write_session() as session:
            user = self.users.get(session, actor.user_id)
            if user is None:
                raise AuthError("用户不存在", code="not_found", status=404)
            if display_name is not None:
                user.display_name = (display_name or "").strip()[:64]
            if email_provided:
                user.email = self._normalize_email(session, email, exclude_user_id=user.id)
            session.flush()
            return {**actor.to_dict(), **_profile_fields(user)}

    def change_password(
        self, actor: Actor, *, old_password: str, new_password: str
    ) -> tuple[Actor, str]:
        if not actor.is_authenticated or not actor.user_id:
            raise AuthError("需要登录", code="unauthorized", status=401)
        if not new_password:
            raise AuthError("新密码不能为空", code="bad_request", status=400)
        with self._db.write_session() as session:
            user = self.users.get(session, actor.user_id)
            if user is None:
                raise AuthError("用户不存在", code="not_found", status=404)
            if not verify_password(old_password or "", user.password_hash):
                raise AuthError("原密码错误", code="invalid_credentials", status=400)
            user.password_hash = hash_password(new_password)
            self.sessions.delete_for_user(session, user.id)
            sess = self.sessions.create(
                session,
                user_id=user.id,
                ttl_hours=self._settings.session_ttl_hours,
            )
            role = user.role if user.role in ("user", "admin") else "user"
            return Actor(role=role, user_id=user.id, username=user.username), sess.id

    def list_users(self, actor: Actor, *, limit: int = 200) -> list[dict]:
        if not actor.is_admin:
            raise AuthError("需要管理员权限", code="forbidden", status=403)
        with self._db.read_session() as session:
            rows = self.users.list_all(session, limit=limit)
            by_id = {row.id: row.username for row in rows}
            # 发出的邀请码：一次拉全表再按创建者归组（用户量小）
            all_invites = self.invites.list_for(session, created_by_user_id=None, limit=5000)
            issued_counts: dict[str, int] = {}
            for inv in all_invites:
                issued_counts[inv.created_by_user_id] = (
                    issued_counts.get(inv.created_by_user_id, 0) + 1
                )
            result = []
            for row in rows:
                payload = _user_admin_dict(row)
                inviter_id = row.invited_by_user_id
                if inviter_id and inviter_id not in by_id:
                    # 邀请人可能不在本页 limit 内
                    inviter = self.users.get(session, inviter_id)
                    by_id[inviter_id] = inviter.username if inviter else ""
                payload["invited_by"] = by_id.get(inviter_id) if inviter_id else None
                payload["invite_code"] = row.invite_code or None
                payload["invites_issued"] = issued_counts.get(row.id, 0)
                invited = self.users.list_invited_by(session, row.id, limit=8)
                payload["invited_users"] = [u.username for u in invited]
                result.append(payload)
            return result

    def admin_update_user(
        self,
        actor: Actor,
        user_id: str,
        *,
        disabled: Optional[bool] = None,
        role: Optional[str] = None,
        display_name: Optional[str] = None,
        email: Optional[str] = None,
        email_provided: bool = False,
    ) -> dict:
        if not actor.is_admin:
            raise AuthError("需要管理员权限", code="forbidden", status=403)
        with self._db.write_session() as session:
            user = self.users.get(session, user_id)
            if user is None:
                raise AuthError("用户不存在", code="not_found", status=404)

            new_role = role if role is not None else user.role
            if new_role not in ("user", "admin"):
                raise AuthError("非法角色", code="bad_request", status=400)
            new_disabled = bool(disabled) if disabled is not None else bool(user.disabled)

            # 不能禁用自己；改自己角色若会清掉最后 admin → last_admin
            if user.id == actor.user_id:
                if disabled is not None and new_disabled:
                    raise AuthError(
                        "不能禁用自己",
                        code="cannot_modify_self",
                        status=400,
                    )
                if role is not None and new_role != user.role:
                    # 允许非最后 admin 自降级；最后一人走 last_admin
                    pass

            self._guard_last_admin(
                session,
                user,
                new_role=new_role,
                new_disabled=new_disabled,
            )

            if display_name is not None:
                user.display_name = (display_name or "").strip()[:64]
            if email_provided:
                user.email = self._normalize_email(session, email, exclude_user_id=user.id)
            if role is not None:
                user.role = new_role
            if disabled is not None:
                user.disabled = new_disabled
                if new_disabled:
                    self.sessions.delete_for_user(session, user.id)
            session.flush()
            return _user_admin_dict(user)

    def reset_password(self, actor: Actor, user_id: str, *, new_password: str) -> dict:
        if not actor.is_admin:
            raise AuthError("需要管理员权限", code="forbidden", status=403)
        if not new_password:
            raise AuthError("新密码不能为空", code="bad_request", status=400)
        with self._db.write_session() as session:
            user = self.users.get(session, user_id)
            if user is None:
                raise AuthError("用户不存在", code="not_found", status=404)
            user.password_hash = hash_password(new_password)
            self.sessions.delete_for_user(session, user.id)
            session.flush()
            return {"ok": True, "user_id": user.id}

    def _normalize_email(
        self,
        session,
        email: Optional[str],
        *,
        exclude_user_id: Optional[str] = None,
    ) -> Optional[str]:
        raw = (email or "").strip().lower()
        if not raw:
            return None
        if not _EMAIL_RE.match(raw):
            raise AuthError("邮箱格式无效", code="bad_request", status=400)
        if len(raw) > 255:
            raise AuthError("邮箱过长", code="bad_request", status=400)
        other = self.users.get_by_email(session, raw)
        if other is not None and other.id != exclude_user_id:
            raise AuthError("邮箱已被占用", code="email_taken", status=409)
        return raw

    def _guard_last_admin(
        self,
        session,
        user: UserRow,
        *,
        new_role: str,
        new_disabled: bool,
    ) -> None:
        was_active_admin = user.role == "admin" and not user.disabled
        will_be_active_admin = new_role == "admin" and not new_disabled
        if was_active_admin and not will_be_active_admin:
            remaining = self.users.count_active_admins(session, exclude_user_id=user.id)
            if remaining < 1:
                raise AuthError(
                    "不能禁用或降级最后一个管理员",
                    code="last_admin",
                    status=400,
                )


class AuthError(Exception):
    def __init__(self, message: str, *, code: str = "auth_error", status: int = 401) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status = status


def _profile_fields(user: UserRow) -> dict:
    return {
        "display_name": user.display_name or "",
        "email": user.email,
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


def _user_admin_dict(user: UserRow) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "display_name": user.display_name or "",
        "email": user.email,
        "role": user.role if user.role in ("user", "admin") else "user",
        "disabled": bool(user.disabled),
        "created_at": user.created_at.isoformat() if user.created_at else None,
        "invited_by_user_id": user.invited_by_user_id,
        "invite_code": user.invite_code,
    }


def _invite_dict(row) -> dict:
    return {
        "code": row.code,
        "created_by_user_id": row.created_by_user_id,
        "max_uses": row.max_uses,
        "use_count": row.use_count,
        "expires_at": row.expires_at.isoformat() if row.expires_at else None,
        "revoked": bool(row.revoked),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        # 相对 origin：不要带前导 /，否则 pathname=/ 时会拼成 host//#/...
        "register_path": f"#/register?code={row.code}",
    }
