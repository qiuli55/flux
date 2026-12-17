"""并发审核回归（P0：两台设备同时回答同一个决策 / 批量审核只成功一半）。

两个缺陷都出在「多步写入没有事务」：

- 决策点：`choose_decision` 原本是「读 pending → 校验 → 改记录 → 改任务状态 → 写消息」，
  每一步各自提交；两台设备同时提交时两边都读到 pending，于是都返回 200、
  都写了一条 `decision_result`，后写的覆盖先写的选择。
- 批量审核：`_transition_many` 原本先整批校验，再逐条 `set_status` 各自提交；
  中途一条 CAS 失败，前面的已经落库，用户看到"整批失败"但部分状态已改。

这里的用例走真实数据库 + 真实路由，断言"只有一个成功 + 库里只有一份结果"。
真正并发的地方用 `asyncio.gather`（同一事件循环里的真实交错）或线程池；
需要固定交错顺序的地方显式插桩（在 A 的写入前让 B 先提交），不靠运气复现。
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from flux.config import Settings
from flux.core.task_engine.approvals import APPROVAL_ALLOW, _expire, raise_approval
from flux.core.task_engine.repository import MessageDraft
from flux.enums import DecisionMode, DecisionStatus, TaskStatus, VirtualChangeStatus
from flux.main import create_app

PREFIX = "/api/v1"

ORIGINAL = "def login(user):\n    return False\n"
PROPOSED = "def login(user):\n    return check_password(user)\n"

_OPTIONS: list[dict[str, Any]] = [
    {
        "label": "方案 A：加索引",
        "description": "改动最小",
        "impact": "查询变快",
        "recommended": True,
    },
    {
        "label": "方案 B：改表结构",
        "description": "彻底但要迁移",
        "impact": "需停机",
        "recommended": False,
    },
]


# --- 夹具 ---


@asynccontextmanager
async def _async_client(settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
    """同一进程内的异步 HTTP 客户端（ASGI 直连）。

    `asyncio.gather` 要求两个请求跑在同一个事件循环上；`TestClient` 是同步的，
    用它"并发"只能靠线程，测不出同一 loop 里的真实交错。收尾时显式 dispose 容器，
    避免 aiosqlite 线程活过事件循环。
    """
    app = create_app(settings)
    transport = httpx.ASGITransport(app=app)
    try:
        async with httpx.AsyncClient(transport=transport, base_url="http://flux.test") as client:
            yield client
    finally:
        await app.state.container.dispose()


async def _seed_task(container: Any, *, decision_mode: DecisionMode = DecisionMode.MANUAL) -> Any:
    return await container.task_repo.create(
        task_id=uuid.uuid4(),
        description="并发决策用例",
        priority=0,
        project_id=None,
        agent_id=None,
        decision_mode=decision_mode,
    )


async def _raise_pending(container: Any, task_id: uuid.UUID, *, question: str = "索引怎么加？"):
    """登记一条 pending 决策点并把任务挂到等待态（模拟 Agent 执行中撞上选择题）。"""
    record = {
        "id": uuid.uuid4().hex,
        "question": question,
        "context": None,
        "options": _OPTIONS,
        "recommendation": None,
        "mode": str(DecisionMode.MANUAL),
        "status": DecisionStatus.PENDING.value,
        "chosen": None,
        "note": None,
        "raised_at": "2026-12-17T00:00:00+00:00",
        "resolved_at": None,
    }
    await container.task_repo.raise_decision(task_id, record)
    await container.task_repo.set_status(task_id, TaskStatus.WAITING_FOR_USER_DECISION)
    return record


def _decision_messages(client: TestClient, task_id: str) -> list[dict[str, Any]]:
    response = client.get(f"{PREFIX}/tasks/{task_id}/messages", params={"limit": 200})
    assert response.status_code == 200, response.text
    return [m for m in response.json()["data"] if m["kind"] == "decision_result"]


def _task(client: TestClient, task_id: str) -> dict[str, Any]:
    response = client.get(f"{PREFIX}/tasks/{task_id}")
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _propose(container: Any, *, file_path: str) -> Any:
    return await container.workspace.propose(
        file_path=file_path,
        original_content=ORIGINAL,
        proposed_content=PROPOSED,
        agent_source="developer-agent",
    )


def _change(client: TestClient, change_id: str) -> dict[str, Any]:
    response = client.get(f"{PREFIX}/workspace/changes/{change_id}")
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def _noop() -> None:
    """默认不插桩：hooked 在用例装配好真正的竞争者之前被调用时什么都不做。"""


def _terminal_statuses(task: dict[str, Any]) -> list[dict[str, Any]]:
    return [d for d in task["decisions"] if d["status"] != DecisionStatus.PENDING.value]


# --- 缺陷 1：两台设备同时回答同一个决策 ---


def test_two_clients_answering_the_same_decision_only_one_wins(
    settings: Settings, db_schema: None
) -> None:
    """双端并发选择：一个 200、一个 409；库里只有 1 条 decision_result。"""

    async def scenario() -> tuple[list[httpx.Response], dict[str, Any], list[Any]]:
        async with _async_client(settings) as client:
            container = client._transport.app.state.container  # type: ignore[attr-defined]
            task = await _seed_task(container)
            record = await _raise_pending(container, task.id)
            url = f"{PREFIX}/tasks/{task.id}/decisions/choose"

            responses = await asyncio.gather(
                client.post(
                    url,
                    json={
                        "decision_id": record["id"],
                        "action": "choose",
                        "option": "方案 A：加索引",
                    },
                ),
                client.post(
                    url,
                    json={
                        "decision_id": record["id"],
                        "action": "choose",
                        "option": "方案 B：改表结构",
                    },
                ),
            )
            stored = (await container.task_repo.get(task.id)).to_dict()
            messages, _ = await container.task_repo.list_messages(task.id, limit=200)
        return list(responses), stored, messages

    responses, task, messages = asyncio.run(scenario())

    assert sorted(r.status_code for r in responses) == [200, 409], [r.text for r in responses]

    loser = next(r for r in responses if r.status_code == 409)
    body = loser.json()
    assert body["code"] == "decision_already_resolved"
    assert "另一台设备" in body["message"]
    assert body["data"]["current_status"] == DecisionStatus.RESOLVED.value
    assert body["data"]["decision_id"] == body["data"]["current"]["id"]

    winner = next(r for r in responses if r.status_code == 200)
    chosen = winner.json()["data"]["decision"]["chosen"]

    decision_messages = [m for m in messages if m.kind == "decision_result"]
    assert len(decision_messages) == 1, [m.to_dict() for m in decision_messages]
    assert decision_messages[0].payload["decision"]["chosen"] == chosen

    finals = _terminal_statuses(task)
    assert len(finals) == 1
    assert finals[0]["chosen"] == chosen
    assert task["status"] == TaskStatus.RUNNING.value


def test_replaying_a_handled_decision_is_rejected_without_new_message(
    client: TestClient,
) -> None:
    """同一请求再发一次：409，不新增消息，也不改任务状态。"""

    async def seed() -> tuple[str, str]:
        container = client.app.state.container
        task = await _seed_task(container)
        record = await _raise_pending(container, task.id)
        return str(task.id), str(record["id"])

    task_id, decision_id = asyncio.run(seed())
    url = f"{PREFIX}/tasks/{task_id}/decisions/choose"
    body = {"decision_id": decision_id, "action": "choose", "option": "方案 A：加索引"}

    first = client.post(url, json=body)
    assert first.status_code == 200, first.text
    before = _task(client, task_id)

    replay = client.post(url, json=body)
    assert replay.status_code == 409, replay.text
    assert replay.json()["code"] == "decision_already_resolved"
    assert replay.json()["data"]["current_status"] == DecisionStatus.RESOLVED.value

    after = _task(client, task_id)
    assert after["status"] == before["status"] == TaskStatus.RUNNING.value
    assert after["decisions"] == before["decisions"]
    assert len(_decision_messages(client, task_id)) == 1


def test_choose_and_reject_racing_only_one_succeeds(client: TestClient) -> None:
    """同一决策的 reject 与 choose 互相竞争：只有一个成功，另一个 409。"""

    async def seed() -> tuple[str, str]:
        container = client.app.state.container
        task = await _seed_task(container)
        record = await _raise_pending(container, task.id)
        return str(task.id), str(record["id"])

    task_id, decision_id = asyncio.run(seed())
    url = f"{PREFIX}/tasks/{task_id}/decisions/choose"

    def choose() -> httpx.Response:
        return client.post(
            url,
            json={"decision_id": decision_id, "action": "choose", "option": "方案 B：改表结构"},
        )

    def reject() -> httpx.Response:
        return client.post(
            url, json={"decision_id": decision_id, "action": "reject", "note": "都不要"}
        )

    # TestClient 是同步的：用线程真正并行，两个请求各自打同一个决策点
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = [future.result() for future in (pool.submit(choose), pool.submit(reject))]

    assert sorted(r.status_code for r in responses) == [200, 409], [r.text for r in responses]
    task = _task(client, task_id)
    assert len(_terminal_statuses(task)) == 1
    assert len(_decision_messages(client, task_id)) == 1


# --- 缺陷 2：批量审核只成功一半 ---


def test_batch_accept_rolls_back_when_one_member_conflicts(client: TestClient) -> None:
    """批量 accept 里混进一条已 rejected 的提案 → 整批失败，其它提案逐条保持原状。"""

    async def seed() -> list[str]:
        container = client.app.state.container
        return [
            str((await _propose(container, file_path=name)).id) for name in ("a.py", "b.py", "c.py")
        ]

    first, second, third = asyncio.run(seed())
    client.post(f"{PREFIX}/workspace/reject", json={"change_ids": [second]})

    response = client.post(
        f"{PREFIX}/workspace/accept", json={"change_ids": [first, second, third]}
    )

    assert response.status_code == 409, response.text
    assert response.json()["data"]["change_id"] == second
    assert _change(client, first)["status"] == VirtualChangeStatus.PENDING.value
    assert _change(client, second)["status"] == VirtualChangeStatus.REJECTED.value
    assert _change(client, third)["status"] == VirtualChangeStatus.PENDING.value


def test_batch_accept_racing_a_single_reject_never_leaves_mixed_states(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A 批量 accept、B 同时 reject 第二个：要么 A 全成 B 失败，要么 B 成 A 全失败。

    交错顺序固定：B 在 A 读取完（预检通过）之后、写入之前提交。这正是线上出现的窗口——
    A 看到两个都 pending，写第二个时才发现已经被 B 退回。
    """
    container = client.app.state.container

    async def seed() -> list[str]:
        return [str((await _propose(container, file_path=name)).id) for name in ("a.py", "b.py")]

    first, second = asyncio.run(seed())

    original = container.proposal_repo.set_status_many
    state: dict[str, Any] = {"injected": False, "competitor": _noop}

    async def hooked(changes: Any, **kwargs: Any) -> Any:
        if not state["injected"]:
            state["injected"] = True
            await state["competitor"]()
        return await original(changes, **kwargs)

    monkeypatch.setattr(container.proposal_repo, "set_status_many", hooked)

    async def reject_second() -> None:
        await container.workspace.reject(second, reason="这个文件先别动")

    state["competitor"] = reject_second

    response = client.post(f"{PREFIX}/workspace/accept", json={"change_ids": [first, second]})

    assert response.status_code == 409, response.text
    body = response.json()["data"]
    assert body["change_id"] == second
    assert body["status"] == VirtualChangeStatus.REJECTED.value

    # 一个文件都不许被 A 改过：没有"第一个已 accept、第二个 rejected"的混合终态
    assert _change(client, first)["status"] == VirtualChangeStatus.PENDING.value
    assert _change(client, second)["status"] == VirtualChangeStatus.REJECTED.value


def test_batch_accept_that_wins_is_committed_as_a_whole(client: TestClient) -> None:
    """反向交错：A 先整批提交成功，B 对其中一条的审核必须整批失败，两个文件都 accepted。"""
    container = client.app.state.container

    async def seed() -> list[str]:
        return [str((await _propose(container, file_path=name)).id) for name in ("a.py", "b.py")]

    first, second = asyncio.run(seed())

    accepted = client.post(f"{PREFIX}/workspace/accept", json={"change_ids": [first, second]})
    assert accepted.status_code == 200, accepted.text
    returned = {item["id"]: item["status"] for item in accepted.json()["data"]}
    assert returned == {
        first: VirtualChangeStatus.ACCEPTED.value,
        second: VirtualChangeStatus.ACCEPTED.value,
    }

    # B 只审第二条：它已经 accepted，再次 accept 是非法跃迁 → 整批（这里只有一条）失败
    conflict = client.post(f"{PREFIX}/workspace/accept", json={"change_ids": [second]})
    assert conflict.status_code == 409, conflict.text
    assert conflict.json()["data"]["change_id"] == second

    assert _change(client, first)["status"] == VirtualChangeStatus.ACCEPTED.value
    assert _change(client, second)["status"] == VirtualChangeStatus.ACCEPTED.value


def test_concurrent_batch_accept_never_commits_partially(
    settings: Settings, db_schema: None
) -> None:
    """两个批量 accept 抢同一组提案：一个整批成功，另一个整批失败（没有半批）。"""

    async def scenario() -> tuple[list[httpx.Response], dict[str, dict[str, Any]]]:
        async with _async_client(settings) as client:
            container = client._transport.app.state.container  # type: ignore[attr-defined]
            ids = [
                str((await _propose(container, file_path=name)).id)
                for name in ("a.py", "b.py", "c.py")
            ]
            url = f"{PREFIX}/workspace/accept"
            responses = await asyncio.gather(
                client.post(url, json={"change_ids": ids}),
                client.post(url, json={"change_ids": ids}),
            )
            stored = {cid: (await container.workspace.get(cid)).to_dict() for cid in ids}
        return list(responses), stored

    responses, stored = asyncio.run(scenario())

    winners = [r for r in responses if r.status_code == 200]
    assert len(winners) == 1, [r.text for r in responses]
    assert {item["status"] for item in winners[0].json()["data"]} == {
        VirtualChangeStatus.ACCEPTED.value
    }
    for loser in (r for r in responses if r.status_code != 200):
        assert loser.status_code == 409, loser.text
    assert {c["status"] for c in stored.values()} == {VirtualChangeStatus.ACCEPTED.value}
    assert VirtualChangeStatus.APPLYING.value not in {c["status"] for c in stored.values()}


# --- 缺陷 1 的旁路：审批超时收尾与用户并发 ---


def test_expire_after_user_answered_is_a_silent_noop(client: TestClient) -> None:
    """用户先处理 → 超时收尾不报错、不写第二条消息、不改状态。"""

    async def scenario() -> tuple[dict[str, Any], dict[str, Any], int]:
        container = client.app.state.container
        task = await _seed_task(container)
        record = await raise_approval(
            container,
            task_id=task.id,
            run_id=None,
            kind="high_risk_command",
            title="高风险命令 · 需要你确认",
            detail="rm -rf build",
            meta={"command": "rm -rf build", "rule": "rm"},
        )
        # 用户先点了「允许」（与 choose_decision 走同一条原子路径）
        await container.task_repo.resolve_decision_and_resume(
            task.id,
            record["id"],
            status=DecisionStatus.RESOLVED,
            chosen=APPROVAL_ALLOW,
            note=None,
            resolved_at="2026-12-17T00:00:00+00:00",
            resume_status=TaskStatus.RUNNING,
            message_factory=lambda resolved: MessageDraft(
                role="user",
                kind="decision_result",
                content="你的选择：允许",
                payload={"decision": resolved},
            ),
        )
        before = (await container.task_repo.get(task.id)).to_dict()

        # 10 分钟到了，后台超时收尾与用户并发撞上：必须静默让路
        expired = await _expire(container, task_id=task.id, decision_id=record["id"], run_id=None)

        after = (await container.task_repo.get(task.id)).to_dict()
        messages, _ = await container.task_repo.list_messages(task.id, limit=200)
        return (
            before,
            after,
            len([m for m in messages if m.kind == "decision_result"]),
            expired,
        )

    before, after, decision_results, expired = asyncio.run(scenario())

    assert expired is False
    assert after["status"] == before["status"] == TaskStatus.RUNNING.value
    assert after["decisions"] == before["decisions"]
    assert decision_results == 1
