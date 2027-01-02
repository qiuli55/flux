"""``automations`` / ``automation_runs`` 的读写入口（R6）。"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from flux.errors import NotFoundError
from flux.models.automation import Automation, AutomationRun


def _as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


class AutomationRepository:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def create(self, **fields: Any) -> Automation:
        async with self._session_factory() as session:
            row = Automation(**fields)
            session.add(row)
            await session.commit()
            await session.refresh(row)
            return row

    async def get(
        self, automation_id: str | uuid.UUID, *, include_deleted: bool = False
    ) -> Automation:
        key = _uuid(automation_id)
        async with self._session_factory() as session:
            row = await session.get(Automation, key)
            if row is None or (row.deleted_at is not None and not include_deleted):
                raise NotFoundError(
                    f"自动化 {automation_id} 不存在", details={"automation_id": str(automation_id)}
                )
            return row

    async def list(self, *, include_deleted: bool = False) -> list[Automation]:
        statement = select(Automation).order_by(Automation.created_at.desc(), Automation.id.desc())
        if not include_deleted:
            statement = statement.where(Automation.deleted_at.is_(None))
        async with self._session_factory() as session:
            return list(await session.scalars(statement))

    async def update(self, automation_id: str | uuid.UUID, **fields: Any) -> Automation:
        key = _uuid(automation_id)
        async with self._session_factory() as session:
            row = await session.get(Automation, key)
            if row is None or row.deleted_at is not None:
                raise NotFoundError(
                    f"自动化 {automation_id} 不存在", details={"automation_id": str(automation_id)}
                )
            for name, value in fields.items():
                setattr(row, name, value)
            await session.commit()
            await session.refresh(row)
            return row

    async def soft_delete(self, automation_id: str | uuid.UUID) -> Automation:
        key = _uuid(automation_id)
        now = datetime.now(timezone.utc)
        async with self._session_factory() as session:
            row = await session.get(Automation, key)
            if row is None or row.deleted_at is not None:
                raise NotFoundError(
                    f"自动化 {automation_id} 不存在", details={"automation_id": str(automation_id)}
                )
            row.deleted_at = now
            row.enabled = False
            row.next_run_at = None
            await session.commit()
            await session.refresh(row)
            return row

    async def due(self, now: datetime) -> list[Automation]:
        statement = (
            select(Automation)
            .where(
                Automation.deleted_at.is_(None),
                Automation.enabled.is_(True),
                Automation.trigger == "scheduled",
                Automation.next_run_at.is_not(None),
            )
            .order_by(Automation.next_run_at)
        )
        async with self._session_factory() as session:
            rows = list(await session.scalars(statement))
        due: list[Automation] = []
        for row in rows:
            next_run = _as_utc(row.next_run_at)
            if next_run is not None and next_run <= now:
                due.append(row)
        return due

    async def overdue(self, now: datetime) -> list[Automation]:
        """启动对账：``next_run_at`` 已经过期（严格小于当前时间）的自动化。"""
        return await self.due(now)

    async def create_run(
        self,
        *,
        automation_id: uuid.UUID,
        status: str,
        task_id: uuid.UUID | None = None,
        reason: str | None = None,
        trigger: str = "manual",
        started_at: datetime | None = None,
        finished_at: datetime | None = None,
    ) -> AutomationRun:
        async with self._session_factory() as session:
            row = AutomationRun(
                automation_id=automation_id,
                status=status,
                task_id=task_id,
                reason=reason,
                trigger=trigger,
                started_at=started_at or datetime.now(timezone.utc),
                finished_at=finished_at,
            )
            session.add(row)
            await session.commit()
            await session.refresh(row)
            return row

    async def update_run(self, run_id: str | uuid.UUID, **fields: Any) -> AutomationRun:
        key = _uuid(run_id)
        async with self._session_factory() as session:
            row = await session.get(AutomationRun, key)
            if row is None:
                raise NotFoundError(f"运行记录 {run_id} 不存在", details={"run_id": str(run_id)})
            for name, value in fields.items():
                setattr(row, name, value)
            await session.commit()
            await session.refresh(row)
            return row

    async def list_runs(
        self, automation_id: str | uuid.UUID, *, limit: int = 100
    ) -> list[AutomationRun]:
        key = _uuid(automation_id)
        statement = (
            select(AutomationRun)
            .where(AutomationRun.automation_id == key)
            .order_by(AutomationRun.created_at.desc(), AutomationRun.id.desc())
            .limit(max(1, min(limit, 500)))
        )
        async with self._session_factory() as session:
            return list(await session.scalars(statement))

    async def latest_run(self, automation_id: str | uuid.UUID) -> AutomationRun | None:
        rows = await self.list_runs(automation_id, limit=1)
        return rows[0] if rows else None

    async def latest_runs(self, automation_ids: list[uuid.UUID]) -> dict[str, AutomationRun]:
        if not automation_ids:
            return {}
        statement = (
            select(AutomationRun)
            .where(AutomationRun.automation_id.in_(automation_ids))
            .order_by(AutomationRun.created_at.desc(), AutomationRun.id.desc())
        )
        async with self._session_factory() as session:
            rows = list(await session.scalars(statement))
        latest: dict[str, AutomationRun] = {}
        for row in rows:
            latest.setdefault(str(row.automation_id), row)
        return latest

    async def list_running(self) -> list[AutomationRun]:
        """列出所有仍停在 ``running`` 的执行历史（启动对账用）。

        进程重启后上一轮的后台任务已经不在了，这些记录不会有终态事件来收尾；
        启动时统一把它们收口为失败，避免下一条 `_start` 永远因「上一轮仍在运行」跳过。
        """
        statement = select(AutomationRun).where(AutomationRun.status == "running")
        async with self._session_factory() as session:
            return list(await session.scalars(statement))

    async def running_run(self, automation_id: str | uuid.UUID) -> AutomationRun | None:
        key = _uuid(automation_id)
        statement = (
            select(AutomationRun)
            .where(
                AutomationRun.automation_id == key,
                AutomationRun.status == "running",
            )
            .order_by(AutomationRun.created_at.desc())
            .limit(1)
        )
        async with self._session_factory() as session:
            return await session.scalar(statement)

    async def run_for_task(self, task_id: str | uuid.UUID) -> AutomationRun | None:
        key = _uuid(task_id)
        statement = (
            select(AutomationRun)
            .where(AutomationRun.task_id == key)
            .order_by(AutomationRun.created_at.desc())
            .limit(1)
        )
        async with self._session_factory() as session:
            return await session.scalar(statement)


def _uuid(value: str | uuid.UUID) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, TypeError) as exc:
        raise NotFoundError(f"标识非法：{value}", details={"id": str(value)}) from exc
