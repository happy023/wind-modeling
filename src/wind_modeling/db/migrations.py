"""轻量迁移链。

为什么不用 Alembic：本项目表结构单一、由 ORM 模型定义、迁移次数预期很少，
引入 Alembic 会带来一份运行期依赖 + 一套环境样板文件，却不增加能力。
这里的做法是「显式版本号 + 幂等步骤」，同样满足：
- 新库自动建表（``Base.metadata.create_all``）；
- 老库按版本号顺序升级；
- DDL 全部走 SQLAlchemy，方言无关（SQLite / PostgreSQL / MySQL 都能跑）。

表结构仍由 ORM 模型定义，将来若改用 Alembic，``metadata`` 直接复用即可。

``schema_version`` 表用 ``CREATE TABLE IF NOT EXISTS``——三种数据库都支持该语法。
"""

from __future__ import annotations

from typing import Callable

from sqlalchemy import text
from sqlalchemy.orm import Session

from .base import Base
from .session import Database

__all__ = ["CURRENT_VERSION", "current_version", "upgrade"]

_CURRENT_SCHEMA_VERSION = 11


def CURRENT_VERSION() -> int:  # noqa: N802 - 保持与常量语义一致的可读名字
    """当前代码期望的 schema 版本。"""
    return _CURRENT_SCHEMA_VERSION


def _ensure_version_table(db: Database) -> None:
    with db.engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS schema_version ("
                "  version INTEGER NOT NULL"
                ")"
            )
        )


def current_version(db: Database) -> int:
    """读取库里的 schema 版本；无版本记录视为 0（空库）。"""
    _ensure_version_table(db)
    with db.read_session() as session:
        row = session.execute(text("SELECT version FROM schema_version")).first()
        return int(row[0]) if row else 0


def _set_version(db: Database, version: int) -> None:
    with db.write_session() as session:
        session.execute(text("DELETE FROM schema_version"))
        session.execute(
            text("INSERT INTO schema_version (version) VALUES (:version)"),
            {"version": int(version)},
        )


def _v1_initial(db: Database) -> None:
    """初始表结构：workers / jobs / job_files / job_logs / job_events / pairing_codes。"""
    db.create_all()


def _column_exists(db: Database, table: str, column: str) -> bool:
    from sqlalchemy import inspect

    inspector = inspect(db.engine)
    return column in {col["name"] for col in inspector.get_columns(table)}


def _index_exists(db: Database, table: str, name: str) -> bool:
    from sqlalchemy import inspect

    inspector = inspect(db.engine)
    return name in {ix["name"] for ix in inspector.get_indexes(table)}


def _add_column(db: Database, table: str, column: str, ddl: str) -> None:
    """幂等加列：先查存在性，真实错误（磁盘满/锁/权限）上抛阻止版本推进。

    旧实现 ``except Exception: pass`` 会把一切失败当「列已存在」，
    schema 缺列被版本推进永久固化且重跑无法自愈。
    """
    if _column_exists(db, table, column):
        return
    with db.engine.begin() as conn:
        conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))


def _v2_worker_auth_key(db: Database) -> None:
    """workers.auth_key：Agent 节点的对接密钥（ALTER TABLE ADD COLUMN 三库通用）。"""
    _add_column(db, "workers", "auth_key", "VARCHAR(128) DEFAULT ''")


def _v3_job_preferred_worker(db: Database) -> None:
    """jobs.preferred_worker_id：提交时指定建模机（现必须指定；历史可空）。"""
    _add_column(db, "jobs", "preferred_worker_id", "VARCHAR(26) DEFAULT NULL")


def _v4_auth_and_job_owner(db: Database) -> None:
    """users / invite_codes / sessions + jobs.owner_user_id（空 = 游客池）。"""
    db.create_all()
    _add_column(db, "jobs", "owner_user_id", "VARCHAR(26) DEFAULT NULL")


def _v5_user_profile(db: Database) -> None:
    """users.display_name / users.email（email 有值唯一）。"""
    _add_column(db, "users", "display_name", "VARCHAR(64) DEFAULT ''")
    _add_column(db, "users", "email", "VARCHAR(255) DEFAULT NULL")
    if not _index_exists(db, "users", "ux_users_email"):
        with db.engine.begin() as conn:
            conn.execute(text("CREATE UNIQUE INDEX ux_users_email ON users (email)"))


def _v6_site_settings(db: Database) -> None:
    """site_settings：站点公开联系邮箱 / Gitee 等键值。"""
    db.create_all()
    from .repositories.site_settings import DEFAULT_CONTACT, SiteSettingsRepository

    with db.write_session() as session:
        SiteSettingsRepository().ensure_defaults(session, DEFAULT_CONTACT)


def _v7_user_invite_lineage(db: Database) -> None:
    """users.invited_by_user_id / users.invite_code：注册时记录邀请关系。"""
    _add_column(db, "users", "invited_by_user_id", "VARCHAR(26) DEFAULT NULL")
    _add_column(db, "users", "invite_code", "VARCHAR(64) DEFAULT NULL")
    if not _index_exists(db, "users", "ix_users_invited_by"):
        with db.engine.begin() as conn:
            conn.execute(text("CREATE INDEX ix_users_invited_by ON users (invited_by_user_id)"))


def _v8_job_encoding_cleanup(db: Database) -> None:
    """jobs.source_encoding / jobs.cleanup_warning：源码编码与远程清理警告。"""
    _add_column(db, "jobs", "source_encoding", "VARCHAR(16) DEFAULT 'utf-8'")
    _add_column(db, "jobs", "cleanup_warning", "TEXT")


def _v9_cleanup_prefix_defaults(db: Database) -> None:
    """写入默认包前缀清理名单（键已存在则不覆盖）。"""
    from .repositories.site_settings import DEFAULT_CLEANUP_SETTINGS, SiteSettingsRepository

    with db.write_session() as session:
        SiteSettingsRepository().ensure_defaults(session, DEFAULT_CLEANUP_SETTINGS)


def _v10_admissions(db: Database) -> None:
    from .models import AdmissionRow

    _add_column(db, "jobs", "retention_done", "INTEGER NOT NULL DEFAULT 0")
    _add_column(db, "jobs", "retention_role", "VARCHAR(16) DEFAULT NULL")

    db.create_all()
    with db.write_session() as session:
        if session.get(AdmissionRow, "guard") is None:
            session.add(AdmissionRow(id="guard", job="", owner="", address=""))


def _v11_worker_jdk_version(db: Database) -> None:
    """workers.jdk_version：建模机 JDK 版本（local 自动探测，其余可在 yaml 声明）。"""
    _add_column(db, "workers", "jdk_version", "VARCHAR(64) NOT NULL DEFAULT ''")


#: 版本化步骤：``(目标版本, 执行函数)``，按序执行，可重复调用
_STEPS: list[tuple[int, Callable[[Database], None]]] = [
    (1, _v1_initial),
    (2, _v2_worker_auth_key),
    (3, _v3_job_preferred_worker),
    (4, _v4_auth_and_job_owner),
    (5, _v5_user_profile),
    (6, _v6_site_settings),
    (7, _v7_user_invite_lineage),
    (8, _v8_job_encoding_cleanup),
    (9, _v9_cleanup_prefix_defaults),
    (10, _v10_admissions),
    (11, _v11_worker_jdk_version),
]


def upgrade(db: Database) -> int:
    """把库升到当前版本，返回升级后的版本号。"""
    version = current_version(db)
    target = CURRENT_VERSION()
    if version >= target:
        return version
    for step_version, step in _STEPS:
        if version < step_version <= target:
            step(db)
            _set_version(db, step_version)
            version = step_version
    return version


def _table_names(db: Database) -> list[str]:
    with db.read_session() as session:
        return sorted(Base.metadata.tables)