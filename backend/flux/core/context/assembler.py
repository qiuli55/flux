"""Versioned context built from canonical records without a model call."""

from __future__ import annotations

import hashlib
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID, uuid5

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from flux.core.context.budget import DEFAULT_BUDGET_CHARS
from flux.core.context.index import extract_tokens
from flux.core.context.redact import redact
from flux.core.context.spine import spine_entries
from flux.core.virtual_workspace.path_guard import is_secret_path
from flux.errors import NotFoundError, PermissionDeniedError, ValidationError
from flux.models.agent_run import AgentRun
from flux.models.context import ContextStep
from flux.models.context_delivery import ContextHandoffRef, ContextRunInput
from flux.models.project import ProjectMemory
from flux.models.task import Task, TaskMessage
from flux.models.workspace import VirtualChange

VERSION = 2
PURPOSES = {"execute", "handoff", "agent_switch", "failure_repair", "group_handoff", "inspect"}
MAX_BUDGET = 100_000


def digest(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode()).hexdigest()


def render(package: dict[str, Any]) -> str:
    lines = [f"## 任务上下文 v{VERSION} [{package['source_revision']}]"]
    for key, heading in (
        ("confirmed_decisions", "当前目标和用户决定"),
        ("evidence", "证据"),
        ("unverified_claims", "待验证判断"),
        ("open_questions", "未决事项"),
    ):
        items = package[key]
        if items:
            lines.append(f"### {heading}")
            lines.extend(
                f"- [{item['ref']}] {json.dumps(item['value'], ensure_ascii=False, sort_keys=True)}"
                for item in items
            )
    included = {
        item["ref"]
        for key in ("confirmed_decisions", "evidence", "unverified_claims", "open_questions")
        for item in package[key]
    }
    omitted = [ref for ref in package["refs"] if ref not in included]
    if omitted:
        lines.append("### 可用原始记录（context.fetch）")
        lines.extend(f"- {ref}" for ref in omitted)
    return "\n".join(lines)


class ContextAssembler:
    def __init__(self, sessions: async_sessionmaker[AsyncSession], *, literals: tuple[str, ...]):
        self.sessions = sessions
        self.literals = literals

    @asynccontextmanager
    async def _snapshot(self) -> AsyncIterator[AsyncSession]:
        async with self.sessions() as session, session.begin():
            dialect = session.get_bind().dialect.name
            if dialect == "postgresql":
                await session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ"))
            elif dialect == "sqlite":
                await session.execute(text("BEGIN"))
            yield session

    def _clean(self, value: Any) -> Any:
        if isinstance(value, str):
            return redact(value, literals=self.literals).text
        if isinstance(value, dict):
            return {key: self._clean(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self._clean(item) for item in value]
        return value

    def _record(self, kind: str, key: object, value: Any, *, anchor: Any = None) -> dict:
        revision = digest(value if anchor is None else anchor)
        return {
            "source": {"type": kind, "id": str(key), "version": revision},
            "ref": f"{kind}:{key}:{revision}",
            "value": self._clean(value),
        }

    async def issue(self, task_id: UUID, revision: str) -> UUID:
        async with self.sessions() as session, session.begin():
            entry = ContextHandoffRef(task_id=task_id, source_revision=revision)
            session.add(entry)
            await session.flush()
            return entry.id

    async def resolve(self, ref: UUID) -> UUID:
        async with self.sessions() as session:
            entry = await session.get(ContextHandoffRef, ref)
            if entry is None:
                raise NotFoundError("交接来源不可用，请从原任务重新生成")
            return entry.task_id

    @staticmethod
    def run_input(run_id: str, task_id: UUID, package: dict, instruction: str) -> ContextRunInput:
        return ContextRunInput(
            run_id=run_id,
            task_id=task_id,
            package={
                **package,
                "instruction_sha256": hashlib.sha256(instruction.encode()).hexdigest(),
                "instruction_chars": len(instruction),
            },
        )

    async def persist(self, run_id: str, task_id: UUID, package: dict, instruction: str) -> None:
        async with self.sessions() as session, session.begin():
            session.add(self.run_input(run_id, task_id, package, instruction))

    async def build(
        self,
        task_id: UUID,
        *,
        purpose: str = "execute",
        budget: int = DEFAULT_BUDGET_CHARS,
        token_counter=None,
        failed_change_id: UUID | None = None,
    ) -> dict:
        measure = token_counter.count if token_counter else len
        unit = "tokens" if token_counter else "characters"
        if purpose not in PURPOSES or budget <= 0 or (not token_counter and budget > MAX_BUDGET):
            raise ValidationError("上下文用途或字符预算无效")
        async with self._snapshot() as session:
            task = await session.get(Task, task_id)
            if task is None:
                raise NotFoundError("上下文任务不存在")
            required, candidates = await self._collect(session, task, failed_change_id)
            source_rev = digest(
                [task.id, task.project_id, purpose, failed_change_id, required, candidates]
            )
            package = {
                "schema_version": VERSION,
                "task_id": str(task.id),
                "project_id": str(task.project_id) if task.project_id else None,
                "purpose": purpose,
                "source_revision": source_rev,
                "confirmed_decisions": [],
                "evidence": [],
                "unverified_claims": [],
                "open_questions": [],
                "refs": [],
                "budget": {"unit": unit, "limit": budget},
            }
        for section, item in required:
            package[section].append(item)
            package["refs"].append(item["ref"])
        if token_counter:
            package["budget"].update(
                estimated=token_counter.encoding is None, window=token_counter.window
            )
        required_chars = measure(render(package))
        if required_chars > budget:
            raise ValidationError(
                f"必需上下文需要 {required_chars:,} Token，可用 {budget:,}"
                if token_counter
                else "必需的上下文超出字符预算",
                details={
                    "budget": budget,
                    "required_chars": required_chars,
                    "options": ["提高预算", "缩小当前任务范围"],
                },
            )
        if token_counter:
            # Typical case fits in one pass. Fall back to priority packing on overflow.
            trial = {
                key: list(value) if isinstance(value, list) else value
                for key, value in package.items()
            }
            seen = set(trial["refs"])
            for section, item in candidates:
                if item["ref"] in seen:
                    continue
                seen.add(item["ref"])
                trial["refs"].append(item["ref"])
                if section:
                    trial[section].append(item)
            if measure(render(trial)) <= budget:
                package = trial
        seen = set(package["refs"])
        for section, item in candidates:
            if item["ref"] in seen:
                continue
            package["refs"].append(item["ref"])
            if section:
                package[section].append(item)
            if measure(render(package)) > budget:
                if section:
                    package[section].pop()
                if measure(render(package)) > budget:
                    package["refs"].pop()
                    continue
            seen.add(item["ref"])
        included_count = sum(
            len(package[key])
            for key in ("confirmed_decisions", "evidence", "unverified_claims", "open_questions")
        )
        package["budget"].update(
            used=measure(render(package)),
            required=required_chars,
            omitted=max(0, len(required) + len(candidates) - included_count),
        )
        return package

    async def _collect(self, session: AsyncSession, task: Task, failed_change_id: UUID | None):
        mandatory = [("confirmed_decisions", self._record("task", task.id, task.description))]
        candidates = []
        self._decisions(task, mandatory, candidates)
        await self._records(session, task, mandatory, candidates, failed_change_id=failed_change_id)
        if task.context_source_id:
            source = await session.get(Task, task.context_source_id)
            if (
                source is None
                or source.project_id != task.project_id
                or source.origin == "assistant"
            ):
                mandatory.append(
                    (
                        "open_questions",
                        self._record(
                            "task",
                            task.id,
                            "原交接来源不可用，请重新核对依据",
                            anchor=task.context_source_id,
                        ),
                    )
                )
            else:
                inherited = []
                # The new user's decisions take precedence. The older ones are provenance only.
                self._decisions(source, inherited, candidates)
                for _, item in inherited:
                    candidates.append(("evidence", item))
                await self._records(session, source, [], candidates, include_runs=False)
        return mandatory, candidates

    def _decisions(self, task: Task, mandatory: list, candidates: list) -> None:
        confirmation = task.confirmation or {}
        if confirmation.get("items"):
            destination = mandatory if confirmation.get("actor") == "user" else candidates
            section = "confirmed_decisions" if destination is mandatory else "unverified_claims"
            destination.append((section, self._record("confirmation", task.id, confirmation)))
        latest = {}
        for entry in task.decisions or []:
            if isinstance(entry, dict):
                key = (
                    entry.get("key")
                    or entry.get("title")
                    or entry.get("question")
                    or entry.get("id")
                )
                latest[str(key)] = entry
        for entry in latest.values():
            status = entry.get("status")
            if status in {"auto_resolved", "expired"}:
                candidates.append(("unverified_claims", self._record("decision", task.id, entry)))
            elif status in {"pending", "resolved", "rejected"}:
                section = "open_questions" if status == "pending" else "confirmed_decisions"
                mandatory.append((section, self._record("decision", task.id, entry)))

    async def _records(
        self,
        session: AsyncSession,
        task: Task,
        mandatory: list,
        candidates: list,
        *,
        failed_change_id: UUID | None = None,
        include_runs: bool = True,
    ) -> None:
        changes = list(
            await session.scalars(
                select(VirtualChange)
                .where(
                    VirtualChange.task_id == task.id,
                    VirtualChange.project_id == task.project_id,
                )
                .order_by(VirtualChange.created_at.desc(), VirtualChange.id.desc())
                .limit(40)
            )
        )
        if failed_change_id:
            target = await session.get(VirtualChange, failed_change_id)
            if (
                target is None
                or target.task_id != task.id
                or target.project_id != task.project_id
                or target.status != "failed"
                or (target.verification or {}).get("rollback") != "restored"
            ):
                raise NotFoundError("原任务的失败与回滚证据不可用")
            mandatory.append(("evidence", self._proposal(target, snippet=True)))
            changes = [change for change in changes if change.id != failed_change_id]
        for change in changes:
            candidates.append(("evidence", self._proposal(change, snippet=True)))

        messages = list(
            await session.scalars(
                select(TaskMessage)
                .where(
                    TaskMessage.task_id == task.id,
                    TaskMessage.kind == "text",
                    TaskMessage.role == "user",
                )
                .order_by(TaskMessage.seq.desc())
            )
        )
        prior_confirmations = await session.scalars(
            select(TaskMessage)
            .where(
                TaskMessage.task_id == task.id,
                TaskMessage.kind == "confirmation",
                TaskMessage.role == "user",
            )
            .order_by(TaskMessage.seq.desc())
            .limit(20)
        )
        for index, msg in enumerate(messages):
            if (
                include_runs
                and index
                and task.context_compact_seq
                and msg.seq <= task.context_compact_seq
            ):
                # Keep original revisions fetchable. Redact before excerpting.
                clean = self._clean(msg.content)
                excerpt = (
                    clean
                    if len(clean) <= 240
                    else clean[:140] + " … [节选，按引用取回原文] … " + clean[-80:]
                )
                candidates.append(
                    (
                        "evidence" if index <= 5 else None,
                        self._record("message", msg.id, excerpt, anchor=msg.content),
                    )
                )
                continue
            item = ("evidence", self._record("message", msg.id, msg.content))
            # 长对话里仅本轮原话必留。旧消息仍按原文引用并优先装入较新的记录。
            if include_runs and index == 0:
                mandatory.append(item)
            else:
                candidates.append(item)
        for previous in prior_confirmations:
            candidates.append((None, self._record("message", previous.id, previous.content)))
        if not include_runs:
            return
        plan = await session.scalar(
            select(TaskMessage)
            .where(
                TaskMessage.task_id == task.id,
                TaskMessage.role == "assistant",
                (TaskMessage.kind == "plan")
                | TaskMessage.payload["steps"].as_string().is_not(None),
            )
            .order_by(TaskMessage.seq.desc())
            .limit(1)
        )
        if plan is not None:
            candidates.append(("unverified_claims", self._plan(plan)))
        if task.project_id:
            notes = await session.scalars(
                select(ProjectMemory)
                .where(
                    ProjectMemory.project_id == task.project_id,
                    ProjectMemory.meta["source"].as_string() == "context_v2",
                )
                .order_by(ProjectMemory.updated_at.desc(), ProjectMemory.id)
                .limit(20)
            )
            for note in notes:
                meta = note.meta or {}
                if meta.get("superseded_by"):
                    continue
                current = await self._current_experience(session, task, meta)
                state = meta.get("state") if current else "needs_review"
                section = "evidence" if state == "user_confirmed" else "unverified_claims"
                candidates.append(
                    (
                        section,
                        self._record(
                            "project_note",
                            note.id,
                            {"content": note.content, "state": state},
                            anchor=[note.content, meta],
                        ),
                    )
                )
        runs = list(
            await session.scalars(
                select(AgentRun)
                .where(AgentRun.task_id == task.id)
                .order_by(AgentRun.created_at.desc(), AgentRun.id.desc())
                .limit(4)
            )
        )
        step_ids = [run.id for run in runs] + [f"task:{task.id}"]
        for run in runs:
            candidates.append(("evidence", self._run(run)))
        steps = await session.scalars(
            select(ContextStep)
            .where(
                ContextStep.run_id.in_(step_ids),
                ~ContextStep.tool.like("context.%"),
                ContextStep.tool.not_in(("assistant_message", "user_message")),
            )
            .order_by(ContextStep.id.desc())
            .limit(40)
        )
        terms = {term.casefold() for term in task.description.split()}
        ranked = sorted(
            steps,
            key=lambda step: (
                -sum(token.casefold() in terms for _, token in extract_tokens(step)),
                -step.id,
            ),
        )
        for step in ranked:
            if step.result_sha256 and not (step.target_ref and is_secret_path(step.target_ref)):
                candidates.append(("evidence", self.step_record(step)))

    async def _current_experience(self, session, task, meta) -> bool:
        try:
            source = await session.get(Task, UUID(meta.get("task_id", "")))
            if (
                source is None
                or source.project_id != task.project_id
                or source.origin == "assistant"
            ):
                return False
            refs = meta.get("refs") or []
            if not refs:
                return False
            for ref in refs:
                kind, key, version = ref.split(":")
                if kind == "project_note":
                    return False
                item = await self._resolve_evidence(
                    session, source, {source.id}, kind, key, None, version
                )
                if not item or item["source"]["version"] != version:
                    return False
                if kind == "proposal":
                    proposed = await session.get(VirtualChange, UUID(key))
                    latest = await session.scalar(
                        select(VirtualChange)
                        .where(
                            VirtualChange.project_id == task.project_id,
                            VirtualChange.file_path == proposed.file_path,
                            VirtualChange.status == "applied",
                        )
                        .order_by(VirtualChange.updated_at.desc(), VirtualChange.id)
                        .limit(1)
                    )
                    if (
                        latest is not None
                        and latest.id != proposed.id
                        and latest.updated_at > proposed.updated_at
                    ):
                        return False
            return True
        except (ValueError, TypeError, AttributeError):
            return False

    def _plan(self, message: TaskMessage) -> dict:
        return self._record(
            "message",
            message.id,
            {"text": message.content, "steps": (message.payload or {}).get("steps")},
        )

    def _proposal(self, change: VirtualChange, *, snippet: bool = False) -> dict:
        verification = dict(change.verification or {})
        value = {
            "path": change.file_path,
            "status": change.status,
            "verification": verification,
            "original_sha256": change.original_hash,
            "proposed_sha256": (
                hashlib.sha256(change.proposed_content.encode()).hexdigest()
                if change.proposed_content is not None
                else None
            ),
            "apply_error": change.apply_error,
        }
        version = digest(value)
        value = self._clean(value)
        verification = value["verification"]
        if snippet:
            if isinstance(verification.get("output"), str):
                verification["output"] = verification["output"][-1800:]
            if isinstance(value["apply_error"], str):
                value["apply_error"] = value["apply_error"][-500:]
        return self._record("proposal", change.id, value, anchor=version)

    def _run(self, run: AgentRun) -> dict:
        return self._record(
            "run",
            run.id,
            {
                "status": run.status,
                "finish_reason": run.finish_reason,
                "timeout": run.timeout_kind,
            },
        )

    def step_record(self, step: ContextStep) -> dict:
        return self._record("step", step.id, list(spine_entries(step)), anchor=step.result_sha256)

    async def evidence(self, task_id: UUID, ref: str, *, store) -> dict:
        try:
            kind, key, version = ref.split(":")
        except ValueError as exc:
            raise NotFoundError("该证据引用不可用") from exc
        async with self._snapshot() as session:
            task = await session.get(Task, task_id)
            if task is None:
                raise NotFoundError("该证据引用不可用")
            allowed = {task.id}
            if task.context_source_id:
                source = await session.get(Task, task.context_source_id)
                if source and source.project_id == task.project_id and source.origin != "assistant":
                    allowed.add(source.id)
            try:
                item = await self._resolve_evidence(
                    session, task, allowed, kind, key, store, version
                )
            except (ValueError, TypeError) as exc:
                raise NotFoundError("该证据引用不可用") from exc
            if not item or item["source"]["version"] != version:
                raise NotFoundError("该来源已更新、删除或不可用")
            return item

    async def _resolve_evidence(self, session, task, allowed, kind, key, store, version):
        if kind == "message":
            msg = await session.get(TaskMessage, UUID(key))
            if msg and msg.task_id in allowed:
                if msg.role == "user" and msg.kind in ("text", "confirmation"):
                    return self._record(kind, msg.id, msg.content)
                if msg.role == "assistant" and (
                    msg.kind == "plan" or (msg.payload or {}).get("steps")
                ):
                    return self._plan(msg)
        elif kind == "proposal":
            change = await session.get(VirtualChange, UUID(key))
            if change and change.task_id in allowed and change.project_id == task.project_id:
                return self._proposal(change)
        elif kind == "run":
            run = await session.get(AgentRun, key)
            if run and run.task_id in allowed:
                return self._run(run)
        elif kind == "step":
            step = await session.get(ContextStep, int(key))
            if (
                step
                and not (step.tool or "").startswith("context.")
                and step.tool not in ("assistant_message", "user_message")
                and step.result_sha256
                and not (step.target_ref and is_secret_path(step.target_ref))
            ):
                run = await session.get(AgentRun, step.run_id)
                if (run and run.task_id in allowed) or any(
                    step.run_id == f"task:{tid}" for tid in allowed
                ):
                    record = self.step_record(step)
                    if store is not None and record["source"]["version"] == version:
                        raw = await store.get(step.result_sha256)
                        record["value"] = self._clean(raw.decode("utf-8", errors="replace"))
                        return record
        elif kind in {"task", "confirmation", "decision"} and UUID(key) in allowed:
            source = await session.get(Task, UUID(key))
            if source is None:
                return None
            if kind == "task":
                return self._record(kind, key, source.description)
            if kind == "confirmation" and source.confirmation:
                return self._record(kind, key, source.confirmation)
            for entry in source.decisions or []:
                record = self._record("decision", key, entry)
                if record["source"]["version"] == version:
                    return record
        elif kind == "project_note" and task.project_id:
            note = await session.get(ProjectMemory, UUID(key))
            if (
                note
                and note.project_id == task.project_id
                and (note.meta or {}).get("source") == "context_v2"
            ):
                return self._record(
                    kind,
                    key,
                    {"content": note.content, "metadata": note.meta},
                    anchor=[note.content, note.meta],
                )
        return None

    async def save_experience(
        self,
        task_id: UUID,
        content: str,
        refs: list[str],
        *,
        actor: str,
        replaces: UUID | None = None,
    ) -> dict:
        clean = self._clean(content.strip())
        if not clean or len(clean) > 1800 or not 1 <= len(refs) <= 8:
            raise ValidationError("经验需要正文和 1 至 8 条证据")
        refs = sorted(set(refs))
        if replaces and actor != "user":
            raise PermissionDeniedError("替换项目经验需要用户确认")
        async with self.sessions() as session, session.begin():
            task = await session.get(Task, task_id)
            if not task or task.project_id is None or task.origin == "assistant":
                raise NotFoundError("找不到可写入经验的任务项目")
            for ref in refs:
                try:
                    kind, key, version = ref.split(":")
                    if kind == "project_note":
                        raise ValueError("A note cannot verify another note")
                    item = await self._resolve_evidence(
                        session, task, {task.id}, kind, key, None, version
                    )
                except (ValueError, TypeError) as exc:
                    raise ValidationError("证据引用无效") from exc
                if not item or item["source"]["version"] != version:
                    raise NotFoundError("该项证据已经过期或不属于当前任务")
            note_id = uuid5(task.project_id, digest([task_id, clean, refs, actor, replaces]))
            prior = await session.get(ProjectMemory, note_id)
            if prior:
                return self._clean(prior.to_dict())
            previous = (
                await session.get(ProjectMemory, replaces, with_for_update=True)
                if replaces
                else None
            )
            if replaces and (
                previous is None
                or previous.project_id != task.project_id
                or (previous.meta or {}).get("source") != "context_v2"
                or (previous.meta or {}).get("superseded_by")
            ):
                raise NotFoundError("待替换的经验不可用")
            note = ProjectMemory(
                id=note_id,
                project_id=task.project_id,
                type="agent_notes",
                content=clean,
                meta={
                    "source": "context_v2",
                    "task_id": str(task.id),
                    "refs": refs,
                    "state": "user_confirmed" if actor == "user" else "unverified",
                    "replaces": str(replaces) if replaces else None,
                },
            )
            try:
                async with session.begin_nested():
                    session.add(note)
                    await session.flush()
            except IntegrityError:
                existing = await session.get(ProjectMemory, note_id)
                if existing is None:
                    raise
                return self._clean(existing.to_dict())
            if previous is not None:
                previous.meta = {**previous.meta, "superseded_by": str(note_id)}
            await session.refresh(note)
            return self._clean(note.to_dict())

    async def scope_run(self, run_id: str | None, agent_id: str, scope: str) -> UUID:
        if run_id:
            async with self.sessions() as session:
                run = await session.get(AgentRun, run_id)
                if (
                    run is not None
                    and run.task_id
                    and run.agent_id == agent_id
                    and not run.finished_at
                    and scope in {f"run:{run.id}", f"task:{run.task_id}"}
                ):
                    task = await session.get(Task, run.task_id)
                    if task is not None and task.origin != "assistant":
                        return task.id
        raise PermissionDeniedError("上下文工具需要绑定当前任务的运行令牌")
