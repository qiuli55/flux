"""TaskRunService.start：启动过程中被取消时的任务收尾。

取消（容器关闭 / 调用方取消）不是 ``Exception`` 子类。预登记 run_id 与置 running
之后的取消必须把任务收成失败，不能让它永远停在 running；而 running 落库之前的
取消不能把从未启动的任务强行改成失败。
"""

from __future__ import annotations

import asyncio
import uuid
from types import SimpleNamespace

import pytest

from flux.core.agent_runtime.runtimes.service import TaskRunService
from flux.enums import TaskStatus


class _TaskRepo:
    def __init__(self, task, *, hang_running: asyncio.Event | None = None) -> None:
        self.task = task
        self.status = task.status
        self.run_id: str | None = None
        self.hang_running = hang_running

    async def reserve_run(self, task, run_id, *, queued=False, retry=False):
        if self.hang_running is not None:
            self.hang_running.set()
            await asyncio.Event().wait()
        self.run_id = run_id
        self.task.run_id = run_id
        self.status = self.task.status = TaskStatus.RUNNING.value
        return self.task

    async def mark_interrupted_start(self, task_id, run_id):
        if self.run_id == run_id and self.status == TaskStatus.RUNNING.value:
            self.status = self.task.status = TaskStatus.FAILED.value

    async def get(self, task_id):  # noqa: ANN001, ANN202
        return self.task

    async def list_messages(self, task_id, limit=50):  # noqa: ANN001, ANN202, ARG002
        return [], 0

    async def latest_message(self, task_id, kind=None):  # noqa: ANN001, ANN202, ARG002
        return None


class _Stream:
    def __init__(self) -> None:
        self.bound: list[tuple[str, str]] = []
        self.unbound: list[str] = []

    def bind_run(self, run_id, task_id):  # noqa: ANN001, ANN202
        self.bound.append((run_id, task_id))

    def unbind_run(self, run_id):  # noqa: ANN001, ANN202
        self.unbound.append(run_id)

    async def publish(self, *args, **kwargs):  # noqa: ANN002, ANN003, ANN202
        raise AssertionError("取消后不应广播 run_started")


class _KeyVault:
    async def channel_for_task(self, task):  # noqa: ANN001, ANN202, ARG002
        return None


class _Runtime:
    def __init__(self, reached: asyncio.Event | None) -> None:
        self.reached = reached

    async def prepare(self, **kwargs):  # noqa: ANN003, ANN202, ARG002
        assert self.reached is not None
        self.reached.set()
        await asyncio.Event().wait()

    async def start(self, launch):  # noqa: ANN001, ANN202, ARG002
        raise AssertionError("取消应发生在 start 之前")


def _task() -> SimpleNamespace:
    return SimpleNamespace(
        id=uuid.uuid4(),
        agent_id=None,
        description="取消测试",
        project_id=None,
        permission_mode="normal",
        status=TaskStatus.PENDING.value,
        confirmation=None,
    )


class _ContextAssembler:
    async def build(self, task_id, **kwargs):  # noqa: ANN001, ANN003, ANN202, ARG002
        return {
            "schema_version": "2",
            "task_id": str(task_id),
            "project_id": None,
            "purpose": "execute",
            "source_revision": "rev-test",
            "confirmed_decisions": [],
            "evidence": [],
            "unverified_claims": [],
            "open_questions": [],
            "refs": [],
            "budget": {
                "unit": "characters",
                "limit": 24000,
                "used": 0,
                "required": 0,
                "omitted": 0,
            },
        }

    async def persist(self, *args, **kwargs):  # noqa: ANN002, ANN003, ANN202, ARG002
        return None


def _service(container: SimpleNamespace, reached: asyncio.Event | None = None) -> TaskRunService:
    service = TaskRunService(container)  # type: ignore[arg-type]
    service._runtime = lambda runtime_id: _Runtime(reached)  # type: ignore[assignment]  # noqa: SLF001
    return service


async def test_start_cancelled_after_running_is_marked_failed() -> None:
    """已置 running 后取消：任务必须收成 FAILED，不能停在 RUNNING，且重新抛出取消。"""
    task = _task()
    reached = asyncio.Event()
    repo = _TaskRepo(task)
    stream = _Stream()
    container = SimpleNamespace(
        task_repo=repo,
        task_stream=stream,
        key_vault=_KeyVault(),
        context_assembler=_ContextAssembler(),
        settings=SimpleNamespace(agent_sdk_only=False, redaction_literal_list=()),
    )
    service = _service(container, reached)

    running = asyncio.create_task(service.start(task))  # type: ignore[arg-type]
    await asyncio.wait_for(reached.wait(), timeout=2)
    assert repo.status == TaskStatus.RUNNING.value

    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running

    assert repo.status == TaskStatus.FAILED.value
    assert repo.status != TaskStatus.RUNNING.value
    assert stream.bound, "预登记后应先绑定 run → 对话"
    assert stream.unbound == [repo.run_id]
    assert stream.bound[0][0] == repo.run_id


async def test_start_cancelled_before_running_keeps_previous_status() -> None:
    """取消发生在事务提交前时，不创建 Run 或改变任务状态。"""
    task = _task()
    reached = asyncio.Event()
    repo = _TaskRepo(task, hang_running=reached)
    stream = _Stream()
    container = SimpleNamespace(
        task_repo=repo,
        task_stream=stream,
        key_vault=_KeyVault(),
        context_assembler=_ContextAssembler(),
        settings=SimpleNamespace(agent_sdk_only=False, redaction_literal_list=()),
    )
    service = _service(container)

    running = asyncio.create_task(service.start(task))  # type: ignore[arg-type]
    await asyncio.wait_for(reached.wait(), timeout=2)
    assert repo.status == TaskStatus.PENDING.value
    assert repo.run_id is None

    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running

    assert repo.status == TaskStatus.PENDING.value
    assert repo.status != TaskStatus.FAILED.value
    assert repo.run_id is None
    assert stream.bound == []
    assert stream.unbound == []
