"""轮次内的逻辑请求与账务状态关联（内置模型实施单 §5.3 第 3 条 / §7.4）。

只记事实，不记账：金额与终态在云端。这里的用途是**断线恢复时的判定依据**：

- 已出站（`dispatched=True`）的请求必须查云端状态，禁止换 Run 重试；
- 未出站的请求可以安全重来（授权仍在、未产生推理）。

`turn_inference_refs` 对 `(turn_id, logical_request_id)` 唯一：同一逻辑请求在传输层重试
只会更新同一行，不会多出一条账务关联。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from flux.models.task import TaskTurn, TurnInferenceRef

#: 允许换 Run 重试的账务状态（尚未真正计费）
_SAFE_TO_RETRY = frozenset({"", "released", "none"})


@dataclass(frozen=True, slots=True)
class DispatchVerdict:
    """能否换 Run 重试的判定结果。"""

    allowed: bool
    reason: str
    dispatched: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, object]:
        return {
            "allowed": self.allowed,
            "reason": self.reason,
            "dispatched": list(self.dispatched),
        }


class TurnRequestStore:
    """`turn_inference_refs` 的读写入口。"""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def record(
        self,
        *,
        turn_id: uuid.UUID,
        logical_request_id: str,
        run_id: str | None = None,
        step_index: int = 0,
        dispatched: bool = False,
        billing_state: str | None = None,
    ) -> TurnInferenceRef:
        """登记一次逻辑请求；同号重复调用只更新事实，不新增行。"""
        async with self._session_factory() as session:
            row = await session.scalar(
                select(TurnInferenceRef).where(
                    TurnInferenceRef.turn_id == turn_id,
                    TurnInferenceRef.logical_request_id == logical_request_id,
                )
            )
            if row is None:
                row = TurnInferenceRef(
                    turn_id=turn_id,
                    run_id=run_id,
                    logical_request_id=logical_request_id,
                    step_index=step_index,
                    dispatched=dispatched,
                    billing_state=billing_state,
                )
                session.add(row)
            else:
                row.run_id = run_id or row.run_id
                row.step_index = step_index or row.step_index
                row.dispatched = bool(row.dispatched or dispatched)
                row.billing_state = billing_state or row.billing_state
            try:
                await session.commit()
            except IntegrityError:
                # 并发同号：另一事务已插入，回滚后按"已存在"处理（调用方读回即可）
                await session.rollback()
                existing = await session.scalar(
                    select(TurnInferenceRef).where(
                        TurnInferenceRef.turn_id == turn_id,
                        TurnInferenceRef.logical_request_id == logical_request_id,
                    )
                )
                if existing is None:
                    raise
                return existing
            await session.refresh(row)
            return row

    async def mark_dispatched(
        self, *, turn_id: uuid.UUID, logical_request_id: str, billing_state: str | None = None
    ) -> TurnInferenceRef:
        return await self.record(
            turn_id=turn_id,
            logical_request_id=logical_request_id,
            dispatched=True,
            billing_state=billing_state,
        )

    async def mark_billing(
        self, *, turn_id: uuid.UUID, logical_request_id: str, billing_state: str
    ) -> TurnInferenceRef:
        return await self.record(
            turn_id=turn_id, logical_request_id=logical_request_id, billing_state=billing_state
        )

    async def list_for_turn(self, turn_id: uuid.UUID) -> list[TurnInferenceRef]:
        async with self._session_factory() as session:
            rows = await session.scalars(
                select(TurnInferenceRef)
                .where(TurnInferenceRef.turn_id == turn_id)
                .order_by(TurnInferenceRef.step_index.asc(), TurnInferenceRef.created_at.asc())
            )
            return list(rows)

    async def can_retry(self, turn_id: uuid.UUID) -> DispatchVerdict:
        """已出站就禁止换 Run 重试；未出站且授权未用才允许重来。"""
        rows = await self.list_for_turn(turn_id)
        dispatched = tuple(row.logical_request_id for row in rows if row.dispatched)
        if dispatched:
            return DispatchVerdict(allowed=False, reason="inference_started", dispatched=dispatched)
        charged = [
            row.logical_request_id
            for row in rows
            if (row.billing_state or "") not in _SAFE_TO_RETRY
        ]
        if charged:
            return DispatchVerdict(
                allowed=False, reason="billing_in_flight", dispatched=tuple(charged)
            )
        return DispatchVerdict(allowed=True, reason="not_started")


def retry_state_for(verdict: DispatchVerdict) -> str:
    """把判定结果映射成 `task_turns.retry_state` 的取值。"""
    if verdict.allowed:
        return "not_started"
    return "inference_started"


async def turn_of(session: AsyncSession, turn_id: uuid.UUID) -> TaskTurn | None:
    return await session.get(TaskTurn, turn_id)


__all__ = ["DispatchVerdict", "TurnRequestStore", "retry_state_for", "turn_of"]
