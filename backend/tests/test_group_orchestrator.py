"""群聊编排器行为测试：群主发言权、`[PASS]` 沉默、per-bot 模型与确定性交接。

口径：编排器只依赖仓储与模型通道，测试用内存里的假路由器返回固定脚本，
不触网、不跑真实 Agent。
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from flux.container import Container
from flux.core.group.orchestrator import (
    GroupOrchestrator,
    _parse_decision,
)
from flux.core.group.repository import GroupMessageDraft
from flux.core.model_gateway.base import ChatMessage, ChatResult, TokenUsage
from flux.enums import ModelProvider


class _FakeRouter:
    """按 bot 名字返回脚本内容的假路由器，并记录调用与参数。"""

    def __init__(self, script: dict[str, str]) -> None:
        self._script = script
        self.called: list[str] = []
        self.kwargs: list[dict[str, Any]] = []
        self.prompts: list[str] = []

    async def chat(self, messages: list[ChatMessage], **kwargs: Any) -> ChatResult:
        system = messages[0].content
        name = system.split("你是「", 1)[1].split("」", 1)[0]
        self.called.append(name)
        self.kwargs.append(kwargs)
        self.prompts.append("\n".join(message.content for message in messages))
        return ChatResult(
            content=self._script.get(name, "[PASS]"),
            provider=ModelProvider.LOCAL,
            model=str(kwargs.get("model") or "fake-model"),
            usage=TokenUsage(),
            latency_ms=0,
        )


async def _make_bot(container: Container, name: str, *, model: str | None = None) -> uuid.UUID:
    task = await container.task_repo.create(
        task_id=uuid.uuid4(),
        description=f"{name} 的对话",
        priority=0,
        project_id=None,
        agent_id=None,
        model=model,
        bot_name=name,
    )
    return task.id


async def _make_group(
    container: Container,
    name: str,
    members: list[uuid.UUID],
    *,
    admin: uuid.UUID | None = None,
    max_rounds: int = 2,
) -> uuid.UUID:
    group = await container.group_repo.create(name=name, max_rounds=max_rounds)
    for task_id in members:
        await container.group_repo.add_member(
            group.id, task_id, role="admin" if task_id == admin else "member"
        )
    return group.id


async def _start_epoch(container: Container, group_id: uuid.UUID, content: str) -> uuid.UUID:
    await container.group_repo.add_messages(
        group_id, [GroupMessageDraft(role="user", content=content, author_name="我")]
    )
    epoch = await container.group_repo.create_epoch(group_id, trigger="user", max_rounds=2)
    return epoch.id


def test_parse_decision_treats_pass_as_silence() -> None:
    """`[PASS]` / SILENT / 空回复都算沉默，纯文本回应算发言。"""
    for token in ("[PASS]", "PASS", "SILENT", "[SILENT]", "无", "沉默", ""):
        assert _parse_decision(token).speak is False
    assert _parse_decision('{"speak": false}').speak is False
    assert _parse_decision('{"speak": true, "reply": "收到"}').reply == "收到"
    assert _parse_decision("今天的流量涨了 20%").reply == "今天的流量涨了 20%"


async def test_admin_wave_hands_off_by_mention(container: Container) -> None:
    """有群主时：没点名 → 群主先说；群主 @ 同伴 → 同伴接棒；没人再接就结束。"""
    admin = await _make_bot(container, "群主", model="deepseek-v4-pro")
    helper = await _make_bot(container, "发布")
    group_id = await _make_group(container, "运营群", [admin, helper], admin=admin)
    epoch_id = await _start_epoch(container, group_id, "今天的数据怎么样？")

    router = _FakeRouter(
        {
            "群主": '{"speak": true, "reply": "@发布 你把今天的发布情况说一下"}',
            "发布": '{"speak": true, "reply": "今天发布了两条，流量涨了 20%"}',
        }
    )
    orchestrator = GroupOrchestrator(container.group_repo, router)  # type: ignore[arg-type]
    await orchestrator.run_epoch(group_id, epoch_id)

    assert router.called == ["群主", "发布"]
    # per-bot 模型：群主的 model 覆盖透传给路由器
    assert router.kwargs[0]["model"] == "deepseek-v4-pro"
    assert "model" not in router.kwargs[1]

    messages, _ = await container.group_repo.list_messages(group_id)
    assert [(m.author_name, m.role) for m in messages] == [
        ("我", "user"),
        ("群主", "bot"),
        ("发布", "bot"),
    ]

    epoch = await container.group_repo.get_epoch(epoch_id)
    assert epoch is not None and epoch.status == "done" and epoch.rounds == 2


async def test_pass_ends_wave_without_messages(container: Container) -> None:
    """群主选择 `[PASS]` 时这一波不算发言，epoch 立即收尾。"""
    admin = await _make_bot(container, "群主")
    group_id = await _make_group(container, "静默群", [admin], admin=admin)
    epoch_id = await _start_epoch(container, group_id, "随便聊聊")

    router = _FakeRouter({"群主": "[PASS]"})
    orchestrator = GroupOrchestrator(container.group_repo, router)  # type: ignore[arg-type]
    await orchestrator.run_epoch(group_id, epoch_id)

    assert router.called == ["群主"]
    messages, _ = await container.group_repo.list_messages(group_id)
    assert [m.role for m in messages] == ["user"]

    epoch = await container.group_repo.get_epoch(epoch_id)
    assert epoch is not None and epoch.status == "done" and epoch.rounds == 1


async def test_member_without_admin_keeps_legacy_rounds(container: Container) -> None:
    """没有群主时保持旧行为：每轮给全员机会，全员沉默即结束。"""
    first = await _make_bot(container, "统计")
    second = await _make_bot(container, "校对")
    group_id = await _make_group(container, "无主群", [first, second])
    epoch_id = await _start_epoch(container, group_id, "大家看一下")

    router = _FakeRouter({"统计": "我统计完了", "校对": "[PASS]"})
    orchestrator = GroupOrchestrator(container.group_repo, router)  # type: ignore[arg-type]
    await orchestrator.run_epoch(group_id, epoch_id)

    messages, _ = await container.group_repo.list_messages(group_id)
    assert [m.author_name for m in messages] == ["我", "统计"]
    # 第一轮有人说话 → 进入第二轮；第二轮统计重复被去重、校对仍沉默 → 结束
    assert router.called[:2] == ["统计", "校对"]

    epoch = await container.group_repo.get_epoch(epoch_id)
    assert epoch is not None and epoch.status == "done" and epoch.rounds == 2


async def test_handoff_uses_only_addressed_members_context(container: Container) -> None:
    admin = await _make_bot(container, "群主")
    helper = await _make_bot(container, "接手")
    group_id = await _make_group(container, "运营群", [admin, helper], admin=admin)
    await container.group_repo.upsert_memory(None, scope="team", content="不可读旧团队摘要")
    await container.group_repo.upsert_memory(group_id, scope="group", content="不可读旧群摘要")
    epoch_id = await _start_epoch(container, group_id, "可见群证据 TEST_PRIVATE_EXAMPLE")
    router = _FakeRouter({"群主": "@接手 请继续", "接手": "[PASS]"})
    recipients: list[uuid.UUID] = []

    async def handoff_context(task) -> str:
        recipients.append(task.id)
        return "只在接手成员上下文可见的失败断言"

    orchestrator = GroupOrchestrator(
        container.group_repo,
        router,  # type: ignore[arg-type]
        handoff_context=handoff_context,
        redaction_literals=("TEST_PRIVATE_EXAMPLE",),
    )
    await orchestrator.run_epoch(group_id, epoch_id)

    assert router.called == ["群主", "接手"]
    assert recipients == [helper]
    assert "失败断言" not in router.prompts[0]
    assert "失败断言" in router.prompts[1]
    assert all("不可读旧" not in text for text in router.prompts)
    assert all("TEST_PRIVATE_EXAMPLE" not in text for text in router.prompts)
    assert "可见群证据" in router.prompts[1]
    assert "请继续" in router.prompts[1]
    assert (await container.group_repo.get_memory(group_id, scope="group")).up_to_seq == 0
    assert await container.group_repo.get_member_state(group_id, admin) is None


async def test_epoch_without_handoff_uses_no_extra_calls(container: Container) -> None:
    admin = await _make_bot(container, "群主")
    group_id = await _make_group(container, "历史群", [admin], admin=admin, max_rounds=1)
    epoch_id = await _start_epoch(container, group_id, "足够长的历史 " * 1200)
    router = _FakeRouter({"群主": "[PASS]"})

    async def unexpected_handoff(task) -> str:
        pytest.fail(f"no handoff was requested for {task.id}")

    orchestrator = GroupOrchestrator(
        container.group_repo,
        router,  # type: ignore[arg-type]
        handoff_context=unexpected_handoff,
    )
    await orchestrator.run_epoch(group_id, epoch_id)

    assert router.called == ["群主"]
    assert await container.group_repo.get_memory(group_id, scope="group") is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [('```json\n{"speak": false}\n```', False), ('{"speak": true}', False)],
)
def test_parse_decision_tolerates_code_fences(raw: str, expected: bool) -> None:
    assert _parse_decision(raw).speak is expected
