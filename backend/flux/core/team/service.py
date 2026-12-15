"""团队模式服务：子 Agent 池配置 + 对话内派活与结果汇总。"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from flux.enums import TaskStatus
from flux.errors import BadRequestError, NotFoundError, ValidationError
from flux.models.team import TeamJob, TeamSettings

logger = logging.getLogger(__name__)

#: 一次 spawn 最多派多少子任务（防止模型给出爆炸式拆分）
MAX_SUBTASKS = 8
#: 结果汇总轮询间隔 / 最长等待
_POLL_SECONDS = 2.0
_MAX_WAIT_SECONDS = 1800.0


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _member_view(member: dict[str, Any]) -> dict[str, Any]:
    return {
        "agent_id": member.get("agent_id") or "",
        "model": member.get("model") or "",
        "key_id": member.get("key_id") or "",
        "label": member.get("label") or "",
        "enabled": bool(member.get("enabled", True)),
    }


class TeamService:
    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    # --- 配置 ---

    async def settings(self) -> TeamSettings:
        async with self._session_factory() as session:
            row = await session.scalar(select(TeamSettings).where(TeamSettings.singleton == 1))
            if row is None:
                row = TeamSettings(id=uuid.uuid4(), singleton=1, members=[], max_parallel=4)
                session.add(row)
                await session.commit()
                await session.refresh(row)
            return row

    async def update_settings(self, *, members: Any, max_parallel: Any) -> TeamSettings:
        if not isinstance(members, list):
            raise ValidationError("members 必须是数组", details={"param": "members"})
        clean: list[dict[str, Any]] = []
        for index, raw in enumerate(members):
            if not isinstance(raw, dict):
                raise ValidationError(
                    f"第 {index + 1} 个成员格式无效", details={"param": "members"}
                )
            agent_id = str(raw.get("agent_id") or "").strip()
            if not agent_id:
                raise ValidationError("子 Agent 必须选择 Agent", details={"param": "agent_id"})
            try:
                uuid.UUID(agent_id)
            except ValueError as exc:
                raise ValidationError(
                    "agent_id 不是合法 UUID", details={"agent_id": agent_id}
                ) from exc
            clean.append(_member_view(raw))
        try:
            parallel = int(max_parallel)
        except (TypeError, ValueError) as exc:
            raise ValidationError(
                "max_parallel 必须是整数", details={"param": "max_parallel"}
            ) from exc
        parallel = max(1, min(8, parallel))
        async with self._session_factory() as session:
            row = await session.scalar(select(TeamSettings).where(TeamSettings.singleton == 1))
            if row is None:
                row = TeamSettings(id=uuid.uuid4(), singleton=1)
                session.add(row)
            row.members = clean
            row.max_parallel = parallel
            await session.commit()
            await session.refresh(row)
            return row

    def enabled_members(self, settings: TeamSettings) -> list[dict[str, Any]]:
        return [m for m in (settings.members or []) if m.get("enabled", True)]

    # --- 派活 ---

    async def spawn(
        self,
        *,
        container: Any,
        parent_task: Any,
        subtasks: list[dict[str, Any]],
    ) -> TeamJob:
        settings = await self.settings()
        members = self.enabled_members(settings)
        if not members:
            raise BadRequestError(
                "团队模式还没有配置子 Agent；请先在设置里添加团队成员",
                details={"reason": "no_team_members"},
            )
        if not subtasks:
            raise ValidationError("subtasks 不能为空", details={"param": "subtasks"})
        if len(subtasks) > MAX_SUBTASKS:
            raise ValidationError(
                f"一次最多派 {MAX_SUBTASKS} 个子任务", details={"param": "subtasks"}
            )

        job_id = uuid.uuid4()
        snapshot: list[dict[str, Any]] = []
        semaphore = asyncio.Semaphore(max(1, settings.max_parallel))
        started: list[asyncio.Task[None]] = []

        async def start_one(index: int, spec: dict[str, Any]) -> None:
            member = members[index % len(members)]
            title = str(spec.get("title") or f"子任务 {index + 1}").strip()
            instruction = str(spec.get("instruction") or "").strip()
            if not instruction:
                raise ValidationError(
                    f"子任务「{title}」缺少 instruction", details={"param": "subtasks"}
                )
            task_id = uuid.uuid4()
            task = await container.task_repo.create(
                task_id=task_id,
                description=f"{title}\n\n{instruction}",
                priority=100,
                project_id=parent_task.project_id,
                agent_id=uuid.UUID(str(member["agent_id"])),
                model=(member.get("model") or None),
                api_key_id=(uuid.UUID(str(member["key_id"])) if member.get("key_id") else None),
            )
            snapshot.append(
                {
                    "task_id": str(task_id),
                    "agent_id": member["agent_id"],
                    "model": member.get("model") or "",
                    "label": member.get("label") or "",
                    "title": title,
                }
            )
            async with semaphore:
                with contextlib.suppress(Exception):
                    await container.task_run_service.start(task)

        for i, spec in enumerate(subtasks):
            started.append(asyncio.create_task(start_one(i, spec)))
        await asyncio.gather(*started)

        async with self._session_factory() as session:
            job = TeamJob(
                id=job_id,
                parent_task_id=parent_task.id,
                status="running",
                members=sorted(snapshot, key=lambda item: item["title"]),
            )
            session.add(job)
            await session.commit()

        asyncio.create_task(self._monitor(container, job_id))
        return job

    # --- 汇总 ---

    async def job(self, job_id: uuid.UUID) -> TeamJob:
        async with self._session_factory() as session:
            row = await session.get(TeamJob, job_id)
            if row is None:
                raise NotFoundError(f"团队任务 {job_id} 不存在", details={"job_id": str(job_id)})
            return row

    async def list_jobs(self, parent_task_id: uuid.UUID) -> list[TeamJob]:
        async with self._session_factory() as session:
            rows = await session.scalars(
                select(TeamJob)
                .where(TeamJob.parent_task_id == parent_task_id)
                .order_by(TeamJob.created_at.desc())
                .limit(20)
            )
            return list(rows)

    async def _finish(self, job_id: uuid.UUID, status: str, summary: str) -> None:
        async with self._session_factory() as session:
            job = await session.get(TeamJob, job_id)
            if job is None:
                return
            job.status = status
            job.summary = summary
            job.finished_at = _utcnow()
            await session.commit()

    async def _monitor(self, container: Any, job_id: uuid.UUID) -> None:
        """等所有子任务终态 → 汇总成一条团队报告写回父对话 → 让主 Agent 续写。"""
        try:
            job = await self.job(job_id)
            parent_id = job.parent_task_id
            child_ids = [uuid.UUID(str(m["task_id"])) for m in (job.members or [])]
            deadline = _utcnow().timestamp() + _MAX_WAIT_SECONDS
            while True:
                tasks = []
                for child_id in child_ids:
                    task = await container.task_repo.get(child_id)
                    if task is not None:
                        tasks.append(task)
                terminal = {
                    TaskStatus.COMPLETED,
                    TaskStatus.FAILED,
                    TaskStatus.CANCELLED,
                }
                if len(tasks) == len(child_ids) and all(task.status in terminal for task in tasks):
                    break
                if _utcnow().timestamp() > deadline:
                    await self._finish(job_id, "failed", "等待子 Agent 超时")
                    return
                await asyncio.sleep(_POLL_SECONDS)

            lines = ["## 团队协作结果", ""]
            failures = 0
            for member in job.members or []:
                child_id = uuid.UUID(str(member["task_id"]))
                task = await container.task_repo.get(child_id)
                label = member.get("label") or member.get("title") or "子 Agent"
                if task is None:
                    lines.append(f"- **{label}**：子任务记录丢失")
                    failures += 1
                    continue
                messages, _ = await container.task_repo.list_messages(child_id, limit=50)
                answer = ""
                for message in reversed(messages):
                    if (
                        message.role == "assistant"
                        and message.kind == "text"
                        and message.content.strip()
                    ):
                        answer = message.content.strip()
                        break
                if task.status == TaskStatus.COMPLETED and answer:
                    lines.append(f"- **{label}**（{member.get('model') or '默认模型'}）：")
                    for line in answer.splitlines()[:20]:
                        lines.append(f"  {line}")
                else:
                    failures += 1
                    reason = answer or "未产出结果"
                    lines.append(f"- **{label}**：失败 — {reason[:300]}")
            summary = "\n".join(lines)
            status = "completed" if failures == 0 else "failed"

            # 团队报告落回父对话（用户在同一个对话里看到每个子 Agent 的产出）
            from flux.core.task_engine.repository import MessageDraft
            from flux.enums import TaskMessageRole

            await container.task_repo.add_messages(
                parent_id,
                [
                    MessageDraft(
                        role=TaskMessageRole.ASSISTANT.value,
                        kind="text",
                        content=summary,
                    )
                ],
            )
            await self._finish(job_id, status, summary)

            # 让主 Agent 基于团队结果续写最终答复（父任务仍在跑时不打断它）
            parent = await container.task_repo.get(parent_id)
            if parent is not None and parent.status != TaskStatus.RUNNING:
                with contextlib.suppress(Exception):
                    await container.task_run_service.start(parent, followup=summary)
        except Exception:  # noqa: BLE001 - 后台汇总失败不能拖垮进程
            logger.exception("团队任务汇总失败 job=%s", job_id)
            with contextlib.suppress(Exception):
                await self._finish(job_id, "failed", "团队结果汇总失败")


__all__ = ["MAX_SUBTASKS", "TeamService"]
