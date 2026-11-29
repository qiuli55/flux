"""子任务调度器的取消 / 更换 / 启动竞态单测（P1-2）。

产品口径：
- 取消失败绝不能假装「已取消」——旧 Agent 可能仍在改工作区；
- 需要更换但旧子任务停不下来时，不得派出新子任务（避免两个 Agent 同时写）；
- start() 期间 / 返回后若子任务已被取消或删除，必须把刚拉起的 Run 按同一套语义
  停掉，且不能把终态覆盖回 running。

启动竞态用例一律走真实的 ``TaskRunService.start()``：只在装配（list_messages）或
真正拉起（dsh.start_run）这两个下层协作点加门闩，不替换整个 start()。
"""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace

import pytest

from flux.container import Container
from flux.core.agent_runtime.runtimes.service import TaskStartAborted
from flux.core.task_engine.cancellation import stop_task
from flux.core.task_engine.subtask_dispatcher import SubtaskDispatcher
from flux.enums import DshRunStatus, TaskOrigin, TaskStatus
from flux.errors import ConflictError, NotFoundError


class _FakeDsh:
    """只记录 start / cancel 的内存 DSH：让真实 DshRuntime 与取消链路都能跑通。"""

    def __init__(self) -> None:
        self.starts: list[str] = []
        self.cancels: list[str] = []
        #: 非 None 时 start_run 会在这里挡住，模拟「已登记 running、Run 尚未真正拉起」。
        self.start_gate: asyncio.Event | None = None
        self.start_reached = asyncio.Event()

    async def start_run(
        self,
        instruction: str,
        *,
        session_id: str | None = None,
        run_id: str | None = None,
        task_id: str | None = None,
        model: str | None = None,
        channel: object | None = None,
        permission_mode: str | None = None,
    ) -> SimpleNamespace:
        self.starts.append(str(run_id))
        self.start_reached.set()
        if self.start_gate is not None:
            await self.start_gate.wait()
        return SimpleNamespace(
            pid=None,
            pgid=None,
            to_dict=lambda: {"run_id": run_id, "status": "running"},
        )

    async def cancel(self, run_id: str) -> SimpleNamespace:
        self.cancels.append(str(run_id))
        return SimpleNamespace(status=DshRunStatus.CANCELLED)

    async def shutdown(self) -> None:
        return None


def _use_fake_dsh(container: Container) -> _FakeDsh:
    fake = _FakeDsh()
    container.dsh = fake  # type: ignore[assignment]
    return fake


def _gate_assembly(container: Container, reached: asyncio.Event, release: asyncio.Event) -> None:
    """在 start() 的装配阶段（读历史消息）加门闩，制造「写入 run_id 之前」的窗口。"""
    original = container.task_repo.list_messages
    state = {"gated": False}

    async def gated(task_id, *, limit: int = 30, before: int | None = None):  # noqa: ANN001, ANN202
        if not state["gated"]:
            state["gated"] = True
            reached.set()
            await release.wait()
        return await original(task_id, limit=limit, before=before)

    container.task_repo.list_messages = gated  # type: ignore[method-assign]


async def _parent(container: Container):  # noqa: ANN202
    return await container.task_repo.create(
        task_id=uuid.uuid4(),
        description="主助理",
        priority=100,
        project_id=None,
        agent_id=None,
        origin=TaskOrigin.ASSISTANT,
    )


async def _child(container: Container, parent) -> object:  # noqa: ANN001, ANN202
    return await container.task_repo.create(
        task_id=uuid.uuid4(),
        description="子任务",
        priority=100,
        project_id=None,
        agent_id=None,
        origin=TaskOrigin.SUBTASK,
        parent_task_id=parent.id,
    )


async def _running_child(container: Container, parent, run_id: str):  # noqa: ANN001, ANN202
    child = await _child(container, parent)
    await container.task_repo.set_run_id(child.id, run_id)
    await container.task_repo.set_status(child.id, TaskStatus.RUNNING)
    return await container.task_repo.get(child.id)


def test_cancel_active_does_not_fake_cancelled_when_dsh_fails(container: Container) -> None:
    async def scenario() -> None:
        parent = await _parent(container)
        child = await _running_child(container, parent, "run-cancel-fail")

        async def _cannot_cancel(run_id: str) -> object:
            raise RuntimeError(f"进程树清理失败：{run_id}")

        container.dsh.cancel = _cannot_cancel  # type: ignore[method-assign]
        dispatcher = SubtaskDispatcher(container)

        with pytest.raises(ConflictError):
            await dispatcher.cancel_active(parent)

        latest = await container.task_repo.get(child.id)
        # 清理失败如实记 failed，绝不粉饰成 cancelled。
        assert latest.status == TaskStatus.FAILED.value

    asyncio.run(scenario())


def test_replace_does_not_dispatch_new_child_when_old_cannot_stop(
    container: Container,
) -> None:
    async def scenario() -> None:
        parent = await _parent(container)
        child = await _running_child(container, parent, "run-replace-fail")

        async def _cannot_cancel(run_id: str) -> object:
            raise RuntimeError(f"进程树清理失败：{run_id}")

        container.dsh.cancel = _cannot_cancel  # type: ignore[method-assign]
        dispatcher = SubtaskDispatcher(container)

        with pytest.raises(ConflictError):
            await dispatcher.dispatch(parent, "换一个做法", replace=True)

        children = await container.task_repo.list_children(parent.id)
        # 旧 Agent 可能仍在跑：不能又派一个新子任务去改同一工作区。
        assert [item.id for item in children] == [child.id]

    asyncio.run(scenario())


def test_start_aborts_without_launch_when_cancelled_during_assembly(
    container: Container,
) -> None:
    """真实 start()：装配窗口内被取消，预登记必须中止且绝不拉起 runtime。"""

    async def scenario() -> None:
        parent = await _parent(container)
        child = await _child(container, parent)
        fake = _use_fake_dsh(container)
        reached = asyncio.Event()
        release = asyncio.Event()
        _gate_assembly(container, reached, release)

        job = asyncio.create_task(container.task_run_service.start(child))
        await reached.wait()
        # start() 还没写 run_id / running：此时取消看到的是「无 Run」的任务。
        await stop_task(container, await container.task_repo.get(child.id))
        release.set()

        with pytest.raises(TaskStartAborted):
            await job

        latest = await container.task_repo.get(child.id)
        assert latest.status == TaskStatus.CANCELLED.value
        assert latest.run_id is None
        assert fake.starts == []
        assert fake.cancels == []

    asyncio.run(scenario())


def test_start_child_cancel_during_assembly_is_not_rewritten_as_failed(
    container: Container,
) -> None:
    """经 _start_child 走真实 start()：取消后不得再走 _fail_to_start 改成 failed。"""

    async def scenario() -> None:
        parent = await _parent(container)
        child = await _child(container, parent)
        fake = _use_fake_dsh(container)
        dispatcher = SubtaskDispatcher(container)
        reached = asyncio.Event()
        release = asyncio.Event()
        _gate_assembly(container, reached, release)

        fail_calls: list[Exception] = []
        original_fail = dispatcher._fail_to_start

        async def spy(child_id: uuid.UUID, exc: Exception) -> None:
            fail_calls.append(exc)
            await original_fail(child_id, exc)

        dispatcher._fail_to_start = spy  # type: ignore[method-assign]

        job = asyncio.create_task(dispatcher._start_child(child.id))
        await reached.wait()
        await stop_task(container, await container.task_repo.get(child.id))
        release.set()
        await job

        assert fail_calls == []
        latest = await container.task_repo.get(child.id)
        assert latest.status == TaskStatus.CANCELLED.value
        assert fake.starts == []

    asyncio.run(scenario())


def test_start_stops_launched_run_when_cancelled_before_launch_returns(
    container: Container,
) -> None:
    """真实 start()：已登记 running、Run 正在拉起时被取消，拉起后必须补停。"""

    async def scenario() -> None:
        parent = await _parent(container)
        child = await _child(container, parent)
        fake = _use_fake_dsh(container)
        fake.start_gate = asyncio.Event()

        job = asyncio.create_task(container.task_run_service.start(child))
        await fake.start_reached.wait()
        current = await container.task_repo.get(child.id)
        assert current.status == TaskStatus.RUNNING.value
        run_id = current.run_id
        assert run_id
        assert fake.starts == [run_id]

        # 用户在 Run 真正拉起前取消：此刻 stop_task 只能停「登记了但尚未存在」的 Run。
        await stop_task(container, current)
        assert fake.cancels == [run_id]

        fake.start_gate.set()
        with pytest.raises(TaskStartAborted):
            await job

        # 拉起后复查到终态：必须用同一个 run_id 再补停一次，终态不被覆盖。
        assert fake.cancels == [run_id, run_id]
        latest = await container.task_repo.get(child.id)
        assert latest.status == TaskStatus.CANCELLED.value

    asyncio.run(scenario())


def test_start_stops_launched_run_when_deleted_before_launch_returns(
    container: Container,
) -> None:
    """真实 start()：Run 拉起窗口内任务被级联删库，已拉起的 Run 仍必须补停。"""

    async def scenario() -> None:
        parent = await _parent(container)
        child = await _child(container, parent)
        fake = _use_fake_dsh(container)
        fake.start_gate = asyncio.Event()

        job = asyncio.create_task(container.task_run_service.start(child))
        await fake.start_reached.wait()
        run_id = fake.starts[0]

        await container.task_repo.delete(child.id)
        fake.start_gate.set()
        with pytest.raises(TaskStartAborted):
            await job

        assert fake.cancels == [run_id]
        with pytest.raises(NotFoundError):
            await container.task_repo.get(child.id)

    asyncio.run(scenario())


def test_start_child_stops_run_when_task_deleted_after_start_returns(
    container: Container,
) -> None:
    """start() 已返回 run_id、随后任务被删库：_start_child 必须用它补停 Run。"""

    async def scenario() -> None:
        parent = await _parent(container)
        child = await _child(container, parent)
        fake = _use_fake_dsh(container)
        dispatcher = SubtaskDispatcher(container)

        original_publish = container.task_stream.publish
        deleted = {"done": False}

        async def publish(task_id, event_type: str, data=None):  # noqa: ANN001, ANN202
            # start() 的拉起后复查已经通过，再模拟「返回前」任务被并发删除。
            if event_type == "run_started" and not deleted["done"]:
                deleted["done"] = True
                await container.task_repo.delete(child.id)
            return await original_publish(task_id, event_type, data)

        container.task_stream.publish = publish  # type: ignore[method-assign]

        await dispatcher._start_child(child.id)

        assert fake.starts
        assert fake.cancels == [fake.starts[0]]
        with pytest.raises(NotFoundError):
            await container.task_repo.get(child.id)

    asyncio.run(scenario())
