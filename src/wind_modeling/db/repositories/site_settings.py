"""站点键值配置仓储。"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import SiteSettingRow

from ...core.package_prefixes import DEFAULT_CLEANUP_PREFIXES, prefixes_to_json

__all__ = [
    "SiteSettingsRepository",
    "KEY_CONTACT_EMAIL",
    "KEY_GITEE_URL",
    "KEY_CLEANUP_PACKAGE_PREFIXES",
    "DEFAULT_CONTACT",
    "DEFAULT_CLEANUP_SETTINGS",
]

KEY_CONTACT_EMAIL = "contact_email"
KEY_GITEE_URL = "gitee_url"
KEY_CLEANUP_PACKAGE_PREFIXES = "cleanup_package_prefixes"

DEFAULT_CONTACT = {
    KEY_CONTACT_EMAIL: "pyk130380@126.com",
    KEY_GITEE_URL: "https://gitee.com/happy0232/wind-modeling",
}

DEFAULT_CLEANUP_SETTINGS = {
    KEY_CLEANUP_PACKAGE_PREFIXES: prefixes_to_json(DEFAULT_CLEANUP_PREFIXES),
}


class SiteSettingsRepository:
    def get_many(self, session: Session, keys: list[str]) -> dict[str, str]:
        if not keys:
            return {}
        stmt = select(SiteSettingRow).where(SiteSettingRow.key.in_(keys))
        return {row.key: row.value or "" for row in session.scalars(stmt)}

    def set_many(self, session: Session, values: dict[str, str]) -> None:
        for key, value in values.items():
            row = session.get(SiteSettingRow, key)
            text = (value or "").strip()
            if row is None:
                session.add(SiteSettingRow(key=key, value=text))
            else:
                row.value = text

    def ensure_defaults(self, session: Session, defaults: dict[str, str]) -> None:
        """仅写入缺失键，不覆盖已有值。"""
        existing = self.get_many(session, list(defaults))
        missing = {k: v for k, v in defaults.items() if k not in existing}
        if missing:
            self.set_many(session, missing)
