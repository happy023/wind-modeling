"""包前缀清理：读配置、写配置、对在线空闲建模机执行清理。"""

from __future__ import annotations

import asyncio
import logging
import shutil
from pathlib import Path
from typing import Any, Optional

from ..core.ids import new_id
from ..core.package_prefixes import (
    DEFAULT_CLEANUP_PREFIXES,
    PackagePrefixError,
    normalize_package_prefixes,
    package_dir_rel_paths,
    prefixes_from_json,
    prefixes_to_json,
)
from ..core.worker import WorkerKind, WorkerStatus
from ..db import Database
from ..db.repositories import WorkerRepository
from ..db.repositories.site_settings import (
    DEFAULT_CLEANUP_SETTINGS,
    KEY_CLEANUP_PACKAGE_PREFIXES,
    SiteSettingsRepository,
)
from ..session import ModelingSession, cleanup_packages

__all__ = ["CleanupService"]

logger = logging.getLogger("wind_modeling.cleanup")


class CleanupService:
    def __init__(self, db: Database, *, registry, gateway=None) -> None:
        self._db = db
        self._registry = registry
        self._gateway = gateway
        self.settings = SiteSettingsRepository()
        self._workers = WorkerRepository()

    def get_prefixes(self) -> list[str]:
        with self._db.read_session() as session:
            raw = self.settings.get_many(session, [KEY_CLEANUP_PACKAGE_PREFIXES])
        if KEY_CLEANUP_PACKAGE_PREFIXES not in raw:
            return list(DEFAULT_CLEANUP_PREFIXES)
        try:
            return prefixes_from_json(raw[KEY_CLEANUP_PACKAGE_PREFIXES])
        except PackagePrefixError:
            logger.warning("包前缀配置损坏，回退默认名单")
            return list(DEFAULT_CLEANUP_PREFIXES)

    def set_prefixes(self, prefixes: list[str]) -> list[str]:
        normalized = normalize_package_prefixes(prefixes)
        with self._db.write_session() as session:
            self.settings.set_many(
                session, {KEY_CLEANUP_PACKAGE_PREFIXES: prefixes_to_json(normalized)}
            )
        return normalized

    def ensure_defaults(self) -> None:
        with self._db.write_session() as session:
            self.settings.ensure_defaults(session, DEFAULT_CLEANUP_SETTINGS)

    async def cleanup_online_workers(self, prefixes: Optional[list[str]] = None) -> dict:
        """对所有在线且空闲的建模机执行包前缀清理。"""
        try:
            targets = (
                normalize_package_prefixes(prefixes)
                if prefixes is not None
                else self.get_prefixes()
            )
        except PackagePrefixError as exc:
            return {"ok": False, "error": str(exc), "prefixes": [], "results": []}

        workers = self._registry.list_workers()
        results: list[dict[str, Any]] = []
        for item in workers:
            worker_id = str(item.get("id") or "")
            label = str(item.get("label") or worker_id)
            status = str(item.get("status") or "")
            kind = str(item.get("kind") or "")
            current_job = item.get("current_job_id")
            if not item.get("enabled", True):
                results.append(
                    {
                        "worker_id": worker_id,
                        "label": label,
                        "status": "skipped",
                        "error": "已停用",
                    }
                )
                continue
            if status != WorkerStatus.ONLINE.value or current_job:
                results.append(
                    {
                        "worker_id": worker_id,
                        "label": label,
                        "status": "skipped",
                        "error": "忙碌或离线，已跳过",
                    }
                )
                continue
            # 清理前原子占用节点（cleaning 状态）：与任务派发互斥，
            # 杜绝「快照空闲 → 清理执行中被派单」的并发（Windchill 不支持并发）
            with self._db.write_session() as session:
                occupied = self._workers.try_start_cleaning(session, worker_id)
            if not occupied:
                results.append(
                    {
                        "worker_id": worker_id,
                        "label": label,
                        "status": "skipped",
                        "error": "忙碌或离线，已跳过",
                    }
                )
                continue
            try:
                if kind == WorkerKind.AGENT.value:
                    outcome = await self._cleanup_agent(worker_id, label, targets)
                elif kind == WorkerKind.LOCAL.value:
                    outcome = await asyncio.to_thread(
                        self._cleanup_local, worker_id, label, targets
                    )
                else:
                    outcome = await asyncio.to_thread(
                        self._cleanup_ssh, worker_id, label, targets
                    )
            finally:
                with self._db.write_session() as session:
                    self._workers.finish_cleaning(session, worker_id)
            results.append(outcome)

        ok = all(row["status"] in ("ok", "skipped") for row in results)
        return {"ok": ok, "prefixes": targets, "results": results}

    def _cleanup_ssh(self, worker_id: str, label: str, prefixes: list[str]) -> dict:
        try:
            session = self._build_ssh_session(worker_id, prefixes)
            result = cleanup_packages(session)
        except Exception as exc:
            return {
                "worker_id": worker_id,
                "label": label,
                "status": "error",
                "error": str(exc),
            }
        if result.get("ok"):
            return {"worker_id": worker_id, "label": label, "status": "ok", "error": None}
        return {
            "worker_id": worker_id,
            "label": label,
            "status": "error",
            "error": str(result.get("error") or "清理失败"),
        }

    def _cleanup_local(self, worker_id: str, label: str, prefixes: list[str]) -> dict:
        try:
            server = self._registry.resolve_server(worker_id)
            if server is None:
                raise LookupError(f"找不到建模机 {worker_id} 的本机工具包配置")
            wt_home = Path(str(getattr(server, "wt_home", "") or "")).expanduser()
            if not wt_home.is_dir():
                raise LookupError(f"本机 WT_HOME 不存在: {wt_home}")
            removed = 0
            for rel in package_dir_rel_paths(prefixes):
                target = wt_home / Path(*rel.split("/"))
                if not target.exists():
                    continue
                if not target.is_dir():
                    continue
                # 安全：必须仍落在 wt_home 下
                target.resolve().relative_to(wt_home.resolve())
                shutil.rmtree(target)
                removed += 1
            logger.info("本机工具包清理 %s：删除 %s 个前缀目录", label, removed)
        except Exception as exc:
            return {
                "worker_id": worker_id,
                "label": label,
                "status": "error",
                "error": str(exc),
            }
        return {"worker_id": worker_id, "label": label, "status": "ok", "error": None}

    def _build_ssh_session(self, worker_id: str, prefixes: list[str]) -> ModelingSession:
        server = self._registry.resolve_server(worker_id)
        if server is None:
            raise LookupError(f"找不到建模机 {worker_id} 的 SSH 凭据")
        if getattr(server, "kind", "ssh") == WorkerKind.LOCAL.value:
            raise LookupError(f"建模机 {worker_id} 为本机工具包，请走本地清理")
        session = server.to_session(
            model_classes=[],
            local_root=".",
            local_base=".",
        )
        session.cleanup_prefixes = list(prefixes)
        return session

    async def _cleanup_agent(self, worker_id: str, label: str, prefixes: list[str]) -> dict:
        gateway = self._gateway
        if gateway is None:
            return {
                "worker_id": worker_id,
                "label": label,
                "status": "error",
                "error": "Agent 网关未就绪",
            }
        request_id = new_id()
        try:
            result = await gateway.request_cleanup(
                worker_id, prefixes=prefixes, request_id=request_id, timeout=120
            )
        except Exception as exc:
            return {
                "worker_id": worker_id,
                "label": label,
                "status": "error",
                "error": str(exc),
            }
        if result.get("skipped"):
            return {
                "worker_id": worker_id,
                "label": label,
                "status": "skipped",
                "error": str(result.get("error") or "已跳过"),
            }
        if result.get("ok"):
            return {"worker_id": worker_id, "label": label, "status": "ok", "error": None}
        return {
            "worker_id": worker_id,
            "label": label,
            "status": "error",
            "error": str(result.get("error") or "清理失败"),
        }
