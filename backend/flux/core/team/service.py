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

from flux.core.agent_runtime.runtimes.base import DEFAULT_RUNTIME
from flux.core.commerce.turns import TurnRequest
from flux.core.team import lifecycle
from flux.enums import ModelSource, TaskStatus
from flux.errors import BadRequestError, ConflictError, NotFoundError, ValidationError
from flux.models.team import TeamJob, TeamMessage, TeamSettings

logger = logging.getLogger(__name__)

#: 一次 spawn 最多派多少子任务（防止模型给出爆炸式拆分）
MAX_SUBTASKS = 15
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
        # 全后端共享的并发名额：同一份单例团队设置约束所有 Job（含并发创建的多个 Job）。

    # --- 配置 ---

    async def settings(self) -> TeamSettings:
        async with self._session_factory() as session:
            row = await session.scalar(select(TeamSettings).where(TeamSettings.singleton == 1))
            if row is None:
                row = TeamSettings(id=uuid.uuid4(), singleton=1, members=[], max_parallel=5)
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
        parallel = max(1, min(15, parallel))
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

    def _members_for_parent(
        self, settings: TeamSettings, parent_task: Any
    ) -> list[dict[str, Any]]:
        members = self.enabled_members(settings)
        if settings.members or members:
            return members
        if parent_task.agent_id or str(parent_task.model_source or "") == ModelSource.FLUX.value:
            return [
                dict(
                    agent_id=str(parent_task.agent_id or ""),
                    model=parent_task.model or "",
                    key_id=str(parent_task.api_key_id or ""),
                    label="",
                )
            ]
        return []

    async def _inherit_builtin_selection(
        self, container: Any, parent_task: Any, task: Any
    ) -> Any:
        """Restore the Flux selection after the legacy repository create defaults to native."""
        if str(parent_task.model_source or "") != ModelSource.FLUX.value:
            return task
        return await container.task_repo.switch_selection(
            task.id,
            expected_selection_revision=task.selection_revision,
            model_source=ModelSource.FLUX.value,
            model=parent_task.model,
            api_key_id=None,
            offer_id=parent_task.offer_id,
            price_version=parent_task.price_version,
        )

    # --- 派活 ---

    async def spawn(
        self,
        *,
        container: Any,
        parent_task: Any,
        subtasks: list[dict[str, Any]],
        verify: bool = False,
    ) -> TeamJob:
        settings = await self.settings()
        parent_task = await container.task_repo.get(parent_task.id)
        if parent_task.team_job_id or not parent_task.team_mode:
            raise BadRequestError("仅开启团队模式的主对话可派发")
        members = self._members_for_parent(settings, parent_task)
        inherit_builtin = (
            not settings.members
            and str(parent_task.model_source or "") == ModelSource.FLUX.value
        )
        identities = {
            (str(x.get("title", "")).strip(), str(x.get("instruction", "")).strip())
            for x in subtasks
        }
        if len(identities) != len(subtasks) or any(not body for _, body in identities):
            raise ValidationError("请去除重复子任务并明确各自职责")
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

        assignments = lifecycle.assignments(subtasks)
        job_id = uuid.uuid4()
        snapshot: list[dict[str, Any]] = []

        for index, spec in enumerate(subtasks):
            member = members[index % len(members)]
            title = str(spec.get("title") or f"子任务 {index + 1}").strip()
            instruction = str(spec.get("instruction") or "").strip()
            if not instruction:
                raise ValidationError(
                    f"子任务「{title}」缺少 instruction", details={"param": "subtasks"}
                )
            task_id = uuid.uuid4()
            # Swarm 式 brief：每个 worker 有名字、独立上下文、共享目标与同伴名单，
            # 不互相粘贴完整历史；协作信息由主 Agent 通过消息板同步。
            siblings = (
                "、".join(
                    str(s.get("title") or f"子任务 {i + 1}").strip()
                    for i, s in enumerate(subtasks)
                    if i != index
                )
                or "无"
            )
            shared_goal = (parent_task.description or "").strip().splitlines()[0:1]
            brief = (
                f"你是团队协同中的 worker「{title}」。\n"
                f"共享目标：{shared_goal[0] if shared_goal else '见子任务说明'}\n"
                f"其他 worker：{siblings}\n"
                "只聚焦你的子任务；最终回复会被主 Agent 汇总，"
                "需要协作信息时等待主 Agent 通过团队消息板同步。\n\n"
                f"子任务说明：\n{instruction}"
            )
            if assignments[index]:
                brief += (
                    "\n负责修改的文件范围："
                    + "、".join(assignments[index])
                    + "。范围外的修改请先汇报主 Agent。"
                )
            child = await container.task_repo.create(
                task_id=task_id,
                description=f"{title}\n\n{brief}",
                priority=100,
                project_id=parent_task.project_id,
                team_job_id=job_id,
                permission_mode=parent_task.permission_mode,
                decision_mode=parent_task.decision_mode,
                workspace_root=parent_task.workspace_root,
                agent_id=uuid.UUID(str(member["agent_id"])) if member.get("agent_id") else None,
                model=(member.get("model") or None),
                api_key_id=(uuid.UUID(str(member["key_id"])) if member.get("key_id") else None),
            )
            if inherit_builtin:
                child = await self._inherit_builtin_selection(container, parent_task, child)
            snapshot.append(
                {
                    "task_id": str(task_id),
                    "write_paths": assignments[index],
                    "agent_id": member["agent_id"],
                    "model": member.get("model") or "",
                    "label": member.get("label") or "",
                    "title": title,
                }
            )

        async with self._session_factory() as session:
            job = TeamJob(
                id=job_id,
                parent_task_id=parent_task.id,
                status="running",
                members=sorted(snapshot, key=lambda item: item["title"]),
                verify=bool(verify),
            )
            session.add(job)
            await session.commit()

        # 调度与汇总都在后台：spawn 立刻返回，主 Agent 可以继续对话。
        asyncio.create_task(self._run_members(container, job_id, max(1, settings.max_parallel)))
        asyncio.create_task(self._monitor(container, job_id))
        return job

    async def _ensure_paid_allowed(
        self,
        container: Any,
        task: Any,
        *,
        client_message_id: str | None = None,
        content: str = "",
        record_message: bool = False,
    ) -> None:
        """Prepare an independently authorized turn for a built-in-model team worker."""
        commerce = getattr(container, "commerce", None)
        if commerce is None:
            return
        if str(getattr(task, "model_source", "") or "") != "flux":
            return
        message_id = client_message_id or f"team:{task.id}"
        settings = container.settings
        owner = str(getattr(settings, "assistant_cloud_owner_id", "") or "").strip()
        secret = str(getattr(settings, "cloud_secret_key", "") or "").strip()
        account_scope = owner or (
            "key:" + uuid.uuid5(uuid.NAMESPACE_OID, secret).hex[:16] if secret else "local"
        )
        device_scope = str(getattr(commerce, "device_id", "") or "") or "local"
        existing = await container.task_repo.find_turn(
            account_scope=account_scope,
            device_id=device_scope,
            client_message_id=message_id,
        )
        if existing is not None:
            if existing.task_id != task.id or not container.commerce_grants.read(existing):
                raise ConflictError("团队子任务缺少有效的发送授权", code="grant_denied")
            return

        if not getattr(task, "team_job_id", None):
            commerce.ensure_paid_start_allowed(origin="team", grant_id=None)
            return

        agent = container.agents.get(str(task.agent_id)) if task.agent_id else None
        runtime = str(getattr(getattr(agent, "spec", None), "runtime", "") or DEFAULT_RUNTIME)
        if getattr(settings, "commerce_personal_gateway", False):
            from flux.core.commerce.personal import personal_permit

            grant_id = await personal_permit(
                settings,
                model=str(task.model or ""),
                price_version=str(task.price_version or ""),
                client_message_id=message_id,
            )
        else:
            grant = await commerce.grant_service().issue(
                client_message_id=message_id,
                offer_id=str(task.offer_id or ""),
                price_version=str(task.price_version or ""),
                selection_revision=task.selection_revision,
                max_charge_mu=str(settings.commerce_max_charge_mu),
                runtime=runtime,
                permission_mode=str(task.permission_mode or "normal"),
                task_id=str(task.id),
                client_request_id=message_id,
            )
            grant_id = grant.grant_id
        sealed = container.commerce_grants.seal(grant_id)
        if not sealed:
            raise ConflictError("无法保护团队子任务授权", code="grant_denied")
        await container.turn_repo.accept(
            TurnRequest(
                account_scope=account_scope,
                device_id=device_scope,
                client_message_id=message_id,
                task_id=task.id,
                content=content,
                permission_mode=str(task.permission_mode or "normal"),
                decision_mode=str(task.decision_mode or "auto"),
                thinking_level=str(task.thinking_level or "none"),
                runtime=runtime,
                wire_api=str(commerce.wire_api_for(runtime) or ""),
                model_source=ModelSource.FLUX,
                model=str(task.model or ""),
                offer_id=task.offer_id,
                price_version=task.price_version,
                selection_revision=task.selection_revision,
                grant_ref=sealed,
                start=True,
                record_message=record_message,
            )
        )

    async def _run_members(self, container: Any, job_id: uuid.UUID, parallel: int) -> None:
        """Swarm 调度：并发名额从 worker 启动一直持有到任务终态（完成/失败/取消）。

        之前的实现只在 `start()` 返回前持有信号量，max_parallel 形同虚设；
        现在下一批要等前面的 worker 真正结束才会启动。启动失败会把子任务标记为
        失败（看板上可见），而不是让汇总一直空等。
        """
        job = await self.job(job_id)
        if job is None:
            return

        async def run_one(member: dict[str, Any]) -> None:
            child_id = uuid.UUID(str(member["task_id"]))
            while True:
                action = await lifecycle.acquire(container, job, child_id)
                if action == "skip":
                    return
                if action == "start":
                    break
                await asyncio.sleep(min(_POLL_SECONDS, 0.3))
            child = await container.task_repo.get(child_id)
            if child.status != "pending":
                return
            try:
                await self._ensure_paid_allowed(container, child)
                await container.task_run_service.start(child)
            except Exception:
                logger.exception("worker 启动失败 job=%s child=%s", job_id, child_id)
                current = await container.task_repo.get(child_id)
                if current.status == "pending" and not current.run_id:
                    await container.task_repo.set_status(child_id, TaskStatus.FAILED)
                    await lifecycle.report(container, job_id, child_id)

        await asyncio.gather(
            *(run_one(member) for member in (job.members or [])),
            return_exceptions=True,
        )

    # --- 消息板（Swarm Board） ---

    async def post_message(
        self,
        *,
        job_id: uuid.UUID,
        body: str,
        author: str = "coordinator",
        target: str = "all",
    ) -> TeamMessage:
        text = body.strip()
        if not text:
            raise ValidationError("消息不能为空", details={"param": "body"})
        async with self._session_factory() as session:
            job = await session.get(TeamJob, job_id)
            if job is None:
                raise NotFoundError(f"团队任务 {job_id} 不存在", details={"job_id": str(job_id)})
            if target != "all":
                member_ids = {str(m.get("task_id")) for m in (job.members or [])}
                if target not in member_ids:
                    raise ValidationError(
                        "目标 worker 不存在于这次协同", details={"target": target}
                    )
            message = TeamMessage(
                id=uuid.uuid4(), job_id=job_id, author=author, target=target, body=text
            )
            session.add(message)
            await session.commit()
            await session.refresh(message)
            return message

    async def list_messages(self, job_id: uuid.UUID, limit: int = 50) -> list[TeamMessage]:
        async with self._session_factory() as session:
            rows = await session.scalars(
                select(TeamMessage)
                .where(TeamMessage.job_id == job_id)
                .order_by(TeamMessage.created_at.asc())
                .limit(limit)
            )
            return list(rows)

    async def board_context(self, job_id: uuid.UUID, limit: int = 10) -> str:
        """注入 worker 下一轮的板面上下文：只带最近几条，不无限膨胀。"""
        messages = await self.list_messages(job_id, limit=limit)
        if not messages:
            return ""
        lines = ["## 团队消息板（最新在下）"]
        for message in messages:
            who = "用户" if message.author == "user" else "协调者"
            lines.append(f"- [{who}] {message.body}")
        return "\n".join(lines)

    async def steer(
        self,
        *,
        container: Any,
        job_id: uuid.UUID,
        instruction: str,
        target: str = "all",
        author: str = "coordinator",
    ) -> dict[str, Any]:
        """把指令写到消息板，并唤醒对应 worker（followup 续跑，保留各自上下文）。

        正在运行的 worker 不重复起 Run：指令已在板上，等它本轮结束后再 steer 即可。
        """
        message = await self.post_message(
            job_id=job_id, body=instruction, author=author, target=target
        )
        job = await self.job(job_id)
        targets = [
            m for m in (job.members or []) if target == "all" or str(m.get("task_id")) == target
        ]
        board = await self.board_context(job_id)
        followup = f"{instruction}\n\n{board}" if board else instruction
        resumed: list[str] = []
        already_running: list[str] = []
        for member in targets:
            child_id = uuid.UUID(str(member["task_id"]))
            child = await container.task_repo.get(child_id)
            if child is None:
                continue
            if await lifecycle.acquire(container, job, child_id, resume=True) != "start":
                already_running.append(str(child_id))
                continue
            with contextlib.suppress(Exception):
                child = await container.task_repo.get(child_id)
                message_id = "team:" + uuid.uuid5(child_id, str(message.id)).hex
                await self._ensure_paid_allowed(
                    container,
                    child,
                    client_message_id=message_id,
                    content=followup,
                    record_message=True,
                )
                await container.task_run_service.start(child, followup=followup)
                asyncio.create_task(self._monitor(container, job_id))
                resumed.append(str(child_id))
        return {
            "message": message.to_dict(),
            "resumed": resumed,
            "already_running": already_running,
        }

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

    async def reconcile_on_startup(self, container: Any) -> int:
        """服务启动时对账未完成的协同（T2）。

        - 上一进程里的执行器已消失、无法续接的 running 成员：标记中断并写明原因；
        - 还有待执行成员的 Job 重新交给调度器（终态成员跳过），汇总器一并重启；
          `_monitor` 以 Job 状态去重，已收尾的 Job 不会再次报告或续写。
        """
        async with self._session_factory() as session:
            rows = await session.scalars(select(TeamJob).where(TeamJob.status == "running"))
            jobs = list(rows)
        settings = await self.settings()
        for job in jobs:
            for member in job.members or []:
                child_id = uuid.UUID(str(member["task_id"]))
                child = await container.task_repo.get(child_id)
                if child is not None and child.status == TaskStatus.RUNNING and not child.run_id:
                    with contextlib.suppress(Exception):
                        await container.task_repo.set_status(child_id, TaskStatus.CANCELLED)
                        from flux.core.task_engine.repository import MessageDraft

                        await container.task_repo.add_messages(
                            child_id,
                            [
                                MessageDraft(
                                    role="assistant",
                                    kind="text",
                                    content="已中断：服务重启，无法续接上一进程的执行。",
                                )
                            ],
                        )
            asyncio.create_task(self._run_members(container, job.id, max(1, settings.max_parallel)))
            asyncio.create_task(self._monitor(container, job.id))
        return len(jobs)

    async def _finish(
        self, job_id: uuid.UUID, status: str, summary: str, verdict: str | None = None
    ) -> None:
        async with self._session_factory() as session:
            job = await session.get(TeamJob, job_id)
            if job is None or job.status != "running":
                return
            job.status = status
            job.summary = summary
            job.verdict = verdict
            job.finished_at = _utcnow()
            await session.commit()

    async def _run_verifier(self, container: Any, job: TeamJob, summary: str) -> str:
        """spawn(verify=true) 时追加的验证者：审一遍团队产出，给出结论与必须修正的点。"""
        settings = await self.settings()
        parent_task = await container.task_repo.get(job.parent_task_id)
        if parent_task.team_job_id or not parent_task.team_mode:
            raise BadRequestError("仅开启团队模式的主对话可派发")
        members = self._members_for_parent(settings, parent_task)
        inherit_builtin = (
            not settings.members
            and str(parent_task.model_source or "") == ModelSource.FLUX.value
        )
        if not members:
            return ""
        member = members[0]
        try:
            task_id = uuid.uuid4()
            task = await container.task_repo.create(
                task_id=task_id,
                description=(
                    "验证\n\n请校验以下团队协作结果：是否完整覆盖目标、结论是否相互一致、"
                    "有无明显错误或遗漏。结论第一行必须以「通过」或「不通过」开头，"
                    "然后给出必须修正的点（没有则说通过）。\n\n"
                    f"{summary}"
                ),
                priority=100,
                project_id=parent_task.project_id,
                team_job_id=job.id,
                permission_mode=parent_task.permission_mode,
                decision_mode=parent_task.decision_mode,
                workspace_root=parent_task.workspace_root,
                agent_id=uuid.UUID(str(member["agent_id"])) if member.get("agent_id") else None,
                model=(member.get("model") or None),
                api_key_id=(uuid.UUID(str(member["key_id"])) if member.get("key_id") else None),
            )
            if inherit_builtin:
                task = await self._inherit_builtin_selection(container, parent_task, task)
            while True:
                action = await lifecycle.acquire(container, job, task_id)
                if action == "skip":
                    await container.task_repo.set_status(task_id, TaskStatus.CANCELLED)
                    return ""
                if action == "start":
                    break
                await asyncio.sleep(_POLL_SECONDS)
            task = await container.task_repo.get(task_id)
            await self._ensure_paid_allowed(container, task)
            await container.task_run_service.start(task)
            deadline = _utcnow().timestamp() + 300.0
            terminal = {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED}
            while _utcnow().timestamp() < deadline:
                current = await container.task_repo.get(task_id)
                if current is not None and current.status in terminal:
                    break
                await asyncio.sleep(_POLL_SECONDS)
            messages, _ = await container.task_repo.list_messages(task_id, limit=20)
            for message in reversed(messages):
                if (
                    message.role == "assistant"
                    and message.kind in ("text", "run_finished")
                    and message.content.strip()
                ):
                    return message.content.strip()[:2000]
        except Exception:  # noqa: BLE001 - verifier 失败不应拖垮整个汇总
            logger.exception("verifier 运行失败 job=%s", job.id)
        return ""

    async def _monitor(self, container: Any, job_id: uuid.UUID) -> None:
        """等所有子任务终态 → 汇总成一条团队报告写回父对话 → 让主 Agent 续写。

        以 Job 状态去重：报告已写入、Job 已收尾后再次触发（如重启对账）不会重复报告或续写。
        """
        try:
            job = await self.job(job_id)
            if job is None or job.status != "running":
                return
            parent_id = job.parent_task_id
            child_ids = [uuid.UUID(str(m["task_id"])) for m in (job.members or [])]
            deadline = _utcnow().timestamp() + _MAX_WAIT_SECONDS
            while True:
                if (await self.job(job_id)).status != "running":
                    return
                tasks = []
                for child_id in child_ids:
                    task = await container.task_repo.get(child_id)
                    if task is not None:
                        tasks.append(task)
                        if task.team_job_id and task.status in ("completed", "failed"):
                            await lifecycle.report(container, job_id, task.id)
                terminal = {
                    TaskStatus.COMPLETED,
                    TaskStatus.FAILED,
                    TaskStatus.CANCELLED,
                }
                if len(tasks) == len(child_ids) and all(task.status in terminal for task in tasks):
                    break
                if any(t.status == "waiting_for_user_decision" for t in tasks):
                    deadline = _utcnow().timestamp() + _MAX_WAIT_SECONDS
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
                        and message.kind in ("text", "run_finished")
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
            verdict: str | None = None
            if job.verify:
                verdict = await self._run_verifier(container, job, summary) or None
                if verdict:
                    summary = f"{summary}\n\n## 验证意见\n{verdict}"
            # 执行完成 ≠ 复核通过：否定结论（「不通过」开头）把这次协同标为 failed，
            # 界面上把「执行结果」与「复核结论」分开呈现（verdict 字段）。
            verdict_failed = bool(verdict) and verdict.lstrip().startswith("不通过")
            status = "completed" if failures == 0 and not verdict_failed else "failed"

            # A board summary never triggers an additional Run.
            if not any(t.team_job_id for t in tasks):
                from flux.core.task_engine.repository import MessageDraft

                await container.task_repo.add_messages(
                    parent_id, [MessageDraft(role="assistant", kind="text", content=summary)]
                )
            if (await self.job(job_id)).status == "running":
                await self._finish(job_id, status, summary, verdict)
        except Exception:  # noqa: BLE001 - 后台汇总失败不能拖垮进程
            logger.exception("团队任务汇总失败 job=%s", job_id)
            with contextlib.suppress(Exception):
                await self._finish(job_id, "failed", "团队结果汇总失败")


__all__ = ["MAX_SUBTASKS", "TeamService"]
