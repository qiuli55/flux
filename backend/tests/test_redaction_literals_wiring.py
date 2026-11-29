"""PR #42 遗留回归：其余裸 `redact` 路径接入 `FLUX_REDACTION_LITERALS`。

验收报告第 5 节第 3 项点名了 MCP 工具、Context 打包、知识索引、工作记忆与 DSH
沉淀仍在用裸 `redact(...)`：内置规则只认高熵 / 带前缀密钥，配置里的无前缀短字面量
会以明文进入审批展示、步骤摘要、上下文、知识库与长期记忆。这里用虚构字面量逐条
锁定：装配层把 `Settings.redaction_literal_list` 注入后，这些路径都应出现
`[REDACTED:key]` 且不再包含明文。

所有测试值均为明显虚构的 `CUSTOM_LITERAL_SMOKE_XYZ`，不含任何真实凭据。
"""

from __future__ import annotations

import asyncio
import importlib
import json
import logging
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from flux.config import Settings
from flux.container import Container
from flux.core.event.bus import Events
from flux.core.knowledge.indexer import BRAIN, CONVERSATION, DOC
from flux.core.mcp.auth import AgentIdentity
from flux.core.mcp.context_packager import (
    APPLY_ERROR_CONTEXT_CHARS,
    RUN_ERROR_CONTEXT_CHARS,
    package_context,
)
from flux.core.mcp.tools.base import ToolContext
from flux.core.mcp.tools.read_tools import context_steps
from flux.core.task_engine.dsh_bridge import SEDIMENT_ERROR_CHARS
from flux.core.task_engine.repository import MessageDraft, TaskRepository
from flux.core.task_engine.work_memory import MEMORY_ERROR_CHARS, build_memory_card
from flux.db.session import create_engine, create_session_factory
from flux.enums import (
    BrainSection,
    Capability,
    DshRunStatus,
    StepKind,
    StepStatus,
    TaskStatus,
    VirtualChangeStatus,
)
from flux.main import create_app
from flux.models.knowledge import KnowledgeChunk

LITERAL = "CUSTOM_LITERAL_SMOKE_XYZ"
PLACEHOLDER = "[REDACTED:key]"

#: 包 `flux.core.mcp.tools` 导出了同名函数，必须按模块路径取模块对象才能 monkeypatch
terminal_tools = importlib.import_module("flux.core.mcp.tools.terminal_tools")


@pytest.fixture()
def literal_settings(settings: Settings, tmp_path: Path) -> Settings:
    """开启可控字面量清单，并给知识库一个临时 docs 目录。"""
    docs = tmp_path / "literal-docs"
    docs.mkdir()
    return settings.model_copy(
        update={
            "redaction_literals": LITERAL,
            "knowledge_docs_dir": str(docs),
        }
    )


def _identity(*, run_id: str | None = None, mode: str = "normal") -> AgentIdentity:
    return AgentIdentity(
        agent_id=str(uuid.uuid4()),
        token_id="test-token",
        scopes=frozenset({Capability.TERMINAL_EXECUTE, Capability.FILE_READ}),
        run_id=run_id,
        permission_mode=mode,
    )


# --- MCP：terminal.execute 审批展示 / 日志 ---


async def test_terminal_approval_display_and_log_redact_configured_literal(
    literal_settings: Settings,
    db_schema: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """审批卡里的命令与免审日志都要打码，不能把明文密钥写给用户或写进日志。"""
    container = Container(literal_settings)
    try:
        captured: dict[str, object] = {}

        async def fake_task_uuid(_ctx: ToolContext) -> uuid.UUID:
            return uuid.uuid4()

        async def fake_raise_approval(_container: Container, **kwargs: object) -> dict[str, str]:
            captured.update(kwargs)
            return {"id": "decision-1"}

        async def fake_wait_for_approval(*_args: object, **_kwargs: object) -> str:
            return "allowed"

        monkeypatch.setattr(terminal_tools, "_task_uuid", fake_task_uuid)
        monkeypatch.setattr(terminal_tools, "raise_approval", fake_raise_approval)
        monkeypatch.setattr(terminal_tools, "wait_for_approval", fake_wait_for_approval)

        command = f"rm -rf {LITERAL}"
        ctx = ToolContext(
            container=container,
            identity=_identity(run_id=uuid.uuid4().hex),
            tool_name="terminal.execute",
        )
        await terminal_tools._approve_if_needed(ctx, command)

        detail = str(captured.get("detail") or "")
        meta = captured.get("meta") or {}
        meta_command = str(meta.get("command") or "")  # type: ignore[union-attr]
        assert LITERAL not in detail and PLACEHOLDER in detail
        assert LITERAL not in meta_command and PLACEHOLDER in meta_command

        # 无人值守分支只记日志，也不能把明文写进日志
        caplog.set_level(logging.WARNING)
        unattended = ToolContext(
            container=container,
            identity=_identity(mode="unattended"),
            tool_name="terminal.execute",
        )
        await terminal_tools._approve_if_needed(unattended, command)
        assert LITERAL not in caplog.text
        assert PLACEHOLDER in caplog.text
    finally:
        await container.dispose()


# --- MCP：context_steps 摘要 ---


async def test_context_steps_summary_redacts_configured_literal(
    literal_settings: Settings, db_schema: None
) -> None:
    """历史 step 的 result_head 回给 Agent 前，也要按配置清单兜底打码。"""
    container = Container(literal_settings)
    try:
        run_id = uuid.uuid4().hex
        await container.context_steps.append(
            run_id=run_id,
            turn_id=f"turn-{run_id}",
            kind=StepKind.COMMAND,
            status=StepStatus.OK,
            tool="bash",
            result_head=f"echo {LITERAL}",
        )
        ctx = ToolContext(
            container=container,
            identity=_identity(run_id=run_id),
            tool_name="context.steps",
        )
        result = await context_steps(ctx, {})
        summary = result["steps"][0]["summary"]
        assert LITERAL not in summary
        assert PLACEHOLDER in summary
    finally:
        await container.dispose()


# --- Context 打包：最近 Run 错误 ---


async def test_context_packager_recent_run_error_redacts_configured_literal(
    literal_settings: Settings, db_schema: None
) -> None:
    """上一轮 Run 的 error 会回灌下一轮上下文，必须同样按配置清单打码。"""
    container = Container(literal_settings)
    try:
        task = await container.task_repo.create(
            task_id=uuid.uuid4(),
            description="修复登录",
            priority=0,
            project_id=None,
            agent_id=None,
        )
        run_id = uuid.uuid4().hex
        await container.run_repo.create(
            run_id=run_id,
            session_id="s",
            instruction="修复登录",
            status=DshRunStatus.RUNNING,
            task_id=task.id,
        )
        await container.run_repo.set_status(
            run_id,
            DshRunStatus.FAILED,
            error=f"网关拒绝：{LITERAL}",
            finish_reason="error",
            finished=True,
        )

        pack = await package_context(container, task_id=str(task.id))

        assert "最近 Run" in pack["content"]
        assert LITERAL not in pack["content"]
        assert PLACEHOLDER in pack["content"]
    finally:
        await container.dispose()


# --- 知识索引：对话 / docs / 项目记忆 ---


async def test_knowledge_indexer_redacts_configured_literal_before_storage(
    literal_settings: Settings, db_schema: None
) -> None:
    """三类来源入库前都要按配置清单清洗，检索侧不能反查出明文。"""
    docs = Path(literal_settings.knowledge_docs_dir)
    (docs / "secret.md").write_text(f"# 密钥备忘\n\n{LITERAL}\n", encoding="utf-8")
    container = Container(literal_settings)
    try:
        assert await container.knowledge_indexer.index_docs() == 1

        task_id = uuid.uuid4()
        await container.task_repo.create(
            task_id=task_id,
            description="核对密钥",
            priority=0,
            project_id=None,
            agent_id=None,
        )
        await container.task_repo.add_messages(
            task_id, [MessageDraft(role="user", content=f"口令是 {LITERAL}")]
        )
        assert await container.knowledge_indexer.index_conversations() == 1

        project = await container.brain.create_project(name="字面量项目")
        await container.brain.write(
            project.id,
            section=BrainSection.DECISIONS,
            content=f"统一口令 {LITERAL}",
        )
        assert await container.knowledge_indexer.index_brain() == 1

        async with container.session_factory() as session:  # type: ignore[attr-defined]
            chunks = list(await session.scalars(select(KnowledgeChunk)))

        assert {chunk.source_type for chunk in chunks} == {DOC, CONVERSATION, BRAIN}
        assert all(LITERAL not in chunk.content for chunk in chunks)
        assert PLACEHOLDER in "\n".join(chunk.content for chunk in chunks)
    finally:
        await container.dispose()


# --- 工作记忆卡 / DSH 沉淀 ---


def test_memory_card_redacts_configured_literal_in_failure_reason() -> None:
    """显式传入清单时失败原因打码；默认空清单保持旧单测的原文行为。"""
    task = SimpleNamespace(id=uuid.uuid4(), description="修复登录", confirmation=None)
    run = SimpleNamespace(
        id="run-1",
        instruction="## 本轮任务\n修复登录",
        status="failed",
        finish_reason="error",
        error=f"provider quota exhausted: {LITERAL}",
    )

    card = build_memory_card(task=task, run=run, status="failed", literals=(LITERAL,))
    assert LITERAL not in card
    assert PLACEHOLDER in card

    legacy = build_memory_card(task=task, run=run, status="failed")
    assert LITERAL in legacy


def test_memory_card_redacts_configured_literal_in_confirmation_and_finish_reason() -> None:
    """确认项 label/value 与结束原因也是卡片正文：显式清单时同样打码。"""
    task = SimpleNamespace(
        id=uuid.uuid4(),
        description="修复登录",
        confirmation={
            "items": [
                {"label": f"预算 {LITERAL}", "value": f"每月 {LITERAL}"},
            ]
        },
    )
    run = SimpleNamespace(
        id="run-1",
        instruction="## 本轮任务\n修复登录",
        status="failed",
        finish_reason=f"error {LITERAL}",
        error="provider quota exhausted",
    )

    card = build_memory_card(task=task, run=run, status="failed", literals=(LITERAL,))
    assert LITERAL not in card
    # 结束原因 + 确认项 label + 确认项 value 三处都换成统一占位符
    assert card.count(PLACEHOLDER) >= 3
    assert "已确认需求" in card

    legacy = build_memory_card(task=task, run=run, status="failed")
    assert LITERAL in legacy


async def test_task_bridge_literals_reach_sediment_and_memory_card(
    literal_settings: Settings, db_schema: None
) -> None:
    """Container 装配的 TaskRunBridge 要带清单：Brain 沉淀与工作记忆卡都不能留明文。"""
    container = Container(literal_settings)
    try:
        project = await container.brain.create_project(name="字面量沉淀")
        task = await container.task_repo.create(
            task_id=uuid.uuid4(),
            description="修复登录",
            priority=0,
            project_id=project.id,
            agent_id=None,
        )
        await container.task_repo.set_confirmation(
            task.id,
            {
                "actor": "user",
                "items": [{"label": f"预算 {LITERAL}", "value": f"每月 {LITERAL}"}],
            },
        )
        task = await container.task_repo.get(task.id)
        run_id = "run-literal-1"
        await container.run_repo.create(
            run_id=run_id,
            session_id="s",
            instruction="修复登录",
            status=DshRunStatus.RUNNING,
            task_id=task.id,
        )
        await container.run_repo.set_status(
            run_id,
            DshRunStatus.FAILED,
            error=f"Run 失败：{LITERAL}",
            finish_reason=f"error {LITERAL}",
            finished=True,
        )

        await container.task_runs._sediment(
            task,
            status=TaskStatus.FAILED,
            run_id=run_id,
            body={"error": f"沉淀错误：{LITERAL}", "finish_reason": f"error {LITERAL}"},
        )
        notes = (await container.brain.sections(project.id))[BrainSection.AGENT_NOTES.value]
        assert len(notes) == 1
        note = str(notes[0]["content"])
        assert LITERAL not in note and PLACEHOLDER in note
        assert "结束原因" in note

        await container.task_runs._write_memory_card(
            task, run_id, status=TaskStatus.FAILED, body={}
        )
        card = await container.task_memory.latest(task.id)
        assert card is not None
        assert LITERAL not in card.content
        assert PLACEHOLDER in card.content
        # 记忆卡装配路径也要覆盖确认项与结束原因，避免只测到失败原因
        assert "已确认需求" in card.content
        assert "结束原因" in card.content
    finally:
        await container.dispose()


# --- 推流：Container 端到端装配 ---


async def test_container_assembled_stream_redacts_configured_literal_everywhere(
    literal_settings: Settings, db_schema: None
) -> None:
    """经 `Container(...)` 装配后的推流：tool 的 detail/output/title 与 thinking/text 全打码。

    既有单测只在 `TaskStreamRelay(hub, literals=...)` 构造函数上直接注入清单；这里走
    Container 端到端，锁定 `FLUX_REDACTION_LITERALS` → 容器装配 → 推流字段的完整链路。
    每个事件用独立的 run / 任务流，避免读到前一条事件。
    """
    container = Container(literal_settings)
    try:

        async def take(event_type: str, **fields: object) -> dict:
            task_id = f"task-{uuid.uuid4().hex}"
            run_id = f"run-{uuid.uuid4().hex}"
            container.task_stream.bind_run(run_id, task_id)
            stream = container.task_stream.stream(task_id)
            await container.bus.publish(
                Events.DSH_EVENT,
                {"run_id": run_id, "event_type": event_type, **fields},
            )
            event = await anext(stream)
            await stream.aclose()
            assert event is not None
            return event.data

        tool = await take(
            "tool_result",
            name="bash",
            detail=f"echo {LITERAL}",
            output=f"stdout: {LITERAL}",
            title=f"title {LITERAL}",
            status="completed",
            call_id="call-e2e",
        )
        assert LITERAL not in json.dumps(tool, ensure_ascii=False)
        assert PLACEHOLDER in tool["detail"]
        assert PLACEHOLDER in tool["output"]
        assert PLACEHOLDER in tool["title"]

        thinking = await take("thinking", text=f"思考 {LITERAL}")
        assert LITERAL not in thinking["text"]
        assert PLACEHOLDER in thinking["text"]

        message = await take("message", text=f"正文 {LITERAL}")
        assert LITERAL not in message["text"]
        assert PLACEHOLDER in message["text"]
    finally:
        await container.dispose()


# --- 第四批：claude_account 统一打码 ---


def test_claude_account_settle_redacts_literal_and_token_via_container(
    literal_settings: Settings, db_schema: None
) -> None:
    """经 Container 装配的 ClaudeAccountService：失败摘要走统一 redact + 配置清单。"""
    container = Container(literal_settings)
    try:
        service = container.claude_account
        session = SimpleNamespace(
            login_id="login-literal",
            status="starting",
            token_captured=False,
            output=f"setup failed: {LITERAL} and also padding",
            message="",
        )
        service._settle(session, 1)  # noqa: SLF001 - 验证明文不进入用户可见摘要
        assert LITERAL not in session.message
        assert PLACEHOLDER in session.message

        # 官方订阅令牌形态也必须继续被挡住（统一规则改为 [REDACTED:key]）
        token_session = SimpleNamespace(
            login_id="login-token",
            status="starting",
            token_captured=False,
            output="token: sk-ant-oat01-abcdefghij",
            message="",
        )
        service._settle(token_session, 1)  # noqa: SLF001
        assert "sk-ant" not in token_session.message
        assert PLACEHOLDER in token_session.message
    finally:
        asyncio.run(container.dispose())


# --- 第四批：任务流 / HTTP 投影打码 ---


def test_task_message_http_and_stream_redact_configured_literal(
    literal_settings: Settings, db_schema: None
) -> None:
    """POST /messages 的推流与 HTTP 响应投影都不得带明文；落库对象保持原文。"""
    app = create_app(literal_settings)
    with TestClient(app) as client:
        container: Container = client.app.state.container  # type: ignore[attr-defined]
        created = client.post("/api/v1/tasks", json={"description": "修复登录"}).json()["data"]
        response = client.post(
            f"/api/v1/tasks/{created['id']}/messages",
            json={"content": f"我的口令是 {LITERAL}"},
        )
        assert response.status_code == 200, response.text
        body = json.dumps(response.json(), ensure_ascii=False)
        assert LITERAL not in body
        assert PLACEHOLDER in body

        events = container.task_stream.poll(created["id"])
        streamed = json.dumps([event.to_dict() for event in events], ensure_ascii=False)
        assert LITERAL not in streamed
        assert PLACEHOLDER in streamed


def test_task_assistant_error_event_redacts_configured_literal(
    literal_settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """assistant_error 必须先对完整异常打码再截断，字面量不得进 SSE。"""
    from flux.core.task_engine.assistant import TaskAssistant

    async def boom(self: TaskAssistant, **_kwargs: object) -> None:
        raise RuntimeError(f"provider rejected {LITERAL}")

    monkeypatch.setattr(TaskAssistant, "respond", boom)
    app = create_app(literal_settings)
    with TestClient(app, raise_server_exceptions=False) as client:
        container: Container = client.app.state.container  # type: ignore[attr-defined]
        created = client.post("/api/v1/tasks", json={"description": "修复登录"}).json()["data"]
        response = client.post(f"/api/v1/tasks/{created['id']}/messages", json={"content": "hi"})
        assert response.status_code == 500
        events = container.task_stream.poll(created["id"])
        error = next(event for event in events if event.type == "assistant_error")
        assert LITERAL not in error.data["error"]
        assert PLACEHOLDER in error.data["error"]


# --- 第五批：GET 消息列表 / 同类 HTTP 投影打码 ---


def test_task_messages_list_http_projection_redacts_configured_literal(
    literal_settings: Settings, db_schema: None
) -> None:
    """GET /tasks/{id}/messages 是 HTTP 投影：响应不含明文，落库对象仍是原文。"""
    app = create_app(literal_settings)
    with TestClient(app) as client:
        container: Container = client.app.state.container  # type: ignore[attr-defined]
        created = client.post("/api/v1/tasks", json={"description": "修复登录"}).json()["data"]
        content = f"我的口令是 {LITERAL}"
        posted = client.post(f"/api/v1/tasks/{created['id']}/messages", json={"content": content})
        assert posted.status_code == 200, posted.text

        listed = client.get(f"/api/v1/tasks/{created['id']}/messages")
        assert listed.status_code == 200, listed.text
        body = json.dumps(listed.json(), ensure_ascii=False)
        assert LITERAL not in body
        assert PLACEHOLDER in body

        async def _stored_contents() -> list[str]:
            messages, _ = await container.task_repo.list_messages(
                uuid.UUID(created["id"]), limit=50
            )
            return [message.content for message in messages]

        # 存储语义未变：拦截只发生在 HTTP 投影上。
        assert content in asyncio.run(_stored_contents())


def test_task_confirmation_response_redacts_configured_literal(
    literal_settings: Settings, db_schema: None
) -> None:
    """PUT /confirmation 的响应同样是 HTTP 消息投影，不能把原文带出去。"""
    app = create_app(literal_settings)
    with TestClient(app) as client:
        created = client.post("/api/v1/tasks", json={"description": "修复登录"}).json()["data"]
        items = [
            {"label": label, "value": f"结论 {LITERAL}" if label == "目标" else "待确认"}
            for label in ("目标", "功能范围", "技术方案", "修改范围", "风险", "需人工审核的环节")
        ]
        response = client.put(f"/api/v1/tasks/{created['id']}/confirmation", json={"items": items})
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        # 消息投影与任务对象投影都不能带明文：嵌套的 task.confirmation 同样是下发副本。
        message = data["message"]
        body = json.dumps(message, ensure_ascii=False)
        assert LITERAL not in body
        assert PLACEHOLDER in body
        task_body = json.dumps(data["task"], ensure_ascii=False)
        assert LITERAL not in task_body
        assert PLACEHOLDER in task_body
        confirmation_body = json.dumps(data["task"]["confirmation"], ensure_ascii=False)
        assert LITERAL not in confirmation_body
        assert PLACEHOLDER in confirmation_body

        # 存储语义未变：任务上的确认卡仍是原文，只有 HTTP 投影被打码。
        container: Container = client.app.state.container  # type: ignore[attr-defined]
        stored = asyncio.run(container.task_repo.get(uuid.UUID(created["id"])))
        stored_body = json.dumps(stored.confirmation, ensure_ascii=False)
        assert LITERAL in stored_body


# --- 第五批：assistant_delta 跨帧片段 ---


def _drive_streamed_reply(
    literal_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    chunks: list[str],
) -> tuple[list[str], list[dict[str, object]], dict[str, object]]:
    """经真实 POST 路径驱动一轮流式回复，返回 (增量帧文本, 全部事件, POST 响应体)。"""
    from flux.core.task_engine.assistant import AssistantTurn, TaskAssistant

    reply = "".join(chunks)

    async def fake_respond(self: TaskAssistant, *, on_delta: object = None, **_kwargs: object):
        assert callable(on_delta)
        for chunk in chunks:
            await on_delta(chunk)  # type: ignore[misc]
        return AssistantTurn(reply=reply, provider="fake", model="fake-model")

    monkeypatch.setattr(TaskAssistant, "respond", fake_respond)
    app = create_app(literal_settings)
    with TestClient(app) as client:
        container: Container = client.app.state.container  # type: ignore[attr-defined]
        created = client.post("/api/v1/tasks", json={"description": "修复登录"}).json()["data"]
        response = client.post(f"/api/v1/tasks/{created['id']}/messages", json={"content": "hi"})
        assert response.status_code == 200, response.text
        events = [event.to_dict() for event in container.task_stream.poll(created["id"])]
    deltas = [
        str(event["data"].get("text") or "")
        for event in events
        if event["type"] == "assistant_delta"
    ]
    return deltas, events, response.json()


def test_task_stream_delta_redacts_literal_split_across_frames(
    literal_settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """字面量被拆到相邻两帧时，任一帧与拼接结果都不得出现完整明文或截断片段。"""
    head, tail = LITERAL[:11], LITERAL[11:]
    chunks = ["好的，口令是 ", head, tail, "，请妥善保存。"]
    deltas, events, body = _drive_streamed_reply(literal_settings, monkeypatch, chunks)

    # 跨帧片段：被切开的前后两半、以及历史探针用过的中段。
    fragments = (head, tail, LITERAL[8:])
    for frame in deltas:
        assert LITERAL not in frame
        for fragment in fragments:
            assert fragment not in frame
    joined = "".join(deltas)
    assert LITERAL not in joined
    for fragment in fragments:
        assert fragment not in joined
    assert PLACEHOLDER in joined

    # 最终 assistant_message / HTTP 响应投影仍整体打码。
    for payload in (json.dumps(events, ensure_ascii=False), json.dumps(body, ensure_ascii=False)):
        assert LITERAL not in payload
        assert PLACEHOLDER in payload


def test_task_stream_delta_keeps_streaming_plain_reply(
    literal_settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """对照：普通短句不该被攒成一整段，仍按原帧逐段流出。"""
    chunks = ["这是第一段。", "这是第二段。", "这是第三段。"]
    deltas, _events, _body = _drive_streamed_reply(literal_settings, monkeypatch, chunks)
    assert deltas == chunks


def test_group_message_projection_redacts_configured_literal(
    literal_settings: Settings,
) -> None:
    """群聊消息 HTTP 投影与任务消息同口径打码（路由已下线，直接验证投影函数）。"""
    from flux.api.v1.groups import _message_dict

    message = SimpleNamespace(
        to_dict=lambda: {
            "content": f"口令 {LITERAL}",
            "author_name": f"Bot-{LITERAL}",
            "kind": "text",
            "payload": {"tool": {"output": f"stdout: {LITERAL}"}},
        }
    )
    data = _message_dict(SimpleNamespace(settings=literal_settings), message)
    assert LITERAL not in data["content"]
    assert PLACEHOLDER in data["content"]
    # 整份投影都打码：author_name 与嵌套 payload 同样是下发副本。
    assert LITERAL not in data["author_name"]
    assert PLACEHOLDER in data["author_name"]
    assert LITERAL not in json.dumps(data["payload"], ensure_ascii=False)
    assert PLACEHOLDER in json.dumps(data["payload"], ensure_ascii=False)


# --- 第四批：先打码再截断（字面量跨边界） ---


def _split_window_error(limit: int, cut_into: int = 8) -> tuple[str, str]:
    """构造让完整字面量跨过截断边界的错误文本，返回 (error, 会漏出的片段)。"""
    fragment = LITERAL[cut_into:]
    prefix_len = limit - (len(LITERAL) - cut_into)
    return "P" * prefix_len + LITERAL + "TAIL", fragment


def test_memory_card_redacts_literal_crossing_truncation_boundary() -> None:
    """失败原因先打码再取尾：跨边界的片段也不能漏出。"""
    error, fragment = _split_window_error(MEMORY_ERROR_CHARS)
    task = SimpleNamespace(id=uuid.uuid4(), description="修复登录", confirmation=None)
    run = SimpleNamespace(
        id="run-1",
        instruction="## 本轮任务\n修复登录",
        status="failed",
        finish_reason="error",
        error=error,
    )

    card = build_memory_card(task=task, run=run, status="failed", literals=(LITERAL,))
    assert LITERAL not in card
    assert fragment not in card
    assert PLACEHOLDER in card


def test_memory_card_redacts_goal_and_final_response() -> None:
    """本轮目标与上一轮最终答复同样要打码，不能只打失败原因。"""
    task = SimpleNamespace(id=uuid.uuid4(), description=f"目标 {LITERAL}", confirmation=None)
    card = build_memory_card(
        task=task,
        run=None,
        instruction=f"## 本轮任务\n{LITERAL}",
        final_response=f"答复 {LITERAL}",
        status="completed",
        literals=(LITERAL,),
    )
    assert LITERAL not in card
    assert PLACEHOLDER in card


async def test_dsh_sediment_redacts_literal_crossing_truncation_boundary(
    literal_settings: Settings, db_schema: None
) -> None:
    """DSH 沉淀的任务描述与错误都要先打码再截断。"""
    container = Container(literal_settings)
    try:
        task = await container.task_repo.create(
            task_id=uuid.uuid4(),
            description=f"任务 {LITERAL}",
            priority=0,
            project_id=None,
            agent_id=None,
        )
        error, fragment = _split_window_error(SEDIMENT_ERROR_CHARS)
        text = await container.task_runs._sediment_text(  # noqa: SLF001
            task, status=TaskStatus.FAILED, run_id="run-boundary", body={"error": error}
        )
        assert LITERAL not in text
        assert fragment not in text
        assert PLACEHOLDER in text
    finally:
        await container.dispose()


async def test_context_packager_run_error_crossing_truncation_boundary(
    literal_settings: Settings, db_schema: None
) -> None:
    """近期 Run 错误先对完整原文打码再取尾，跨边界片段不漏出。"""
    container = Container(literal_settings)
    try:
        task = await container.task_repo.create(
            task_id=uuid.uuid4(),
            description="修复登录",
            priority=0,
            project_id=None,
            agent_id=None,
        )
        run_id = uuid.uuid4().hex
        await container.run_repo.create(
            run_id=run_id,
            session_id="s",
            instruction="修复登录",
            status=DshRunStatus.RUNNING,
            task_id=task.id,
        )
        error, fragment = _split_window_error(RUN_ERROR_CONTEXT_CHARS)
        await container.run_repo.set_status(
            run_id,
            DshRunStatus.FAILED,
            error=error,
            finish_reason="error",
            finished=True,
        )

        pack = await package_context(container, task_id=str(task.id))
        assert LITERAL not in pack["content"]
        assert fragment not in pack["content"]
        assert PLACEHOLDER in pack["content"]
    finally:
        await container.dispose()


async def test_context_packager_redacts_task_description_and_proposal_fields(
    literal_settings: Settings, db_schema: None
) -> None:
    """任务描述、提案说明与 apply_error 都要打码，且 apply_error 先打码再截断。"""
    container = Container(literal_settings)
    try:
        task = await container.task_repo.create(
            task_id=uuid.uuid4(),
            description=f"任务描述 {LITERAL}",
            priority=0,
            project_id=None,
            agent_id=None,
        )
        change = await container.workspace.propose(
            file_path="todo_service/store.py",
            original_content="def list_todos():\n    return None\n",
            proposed_content="def list_todos():\n    return []\n",
            task_id=task.id,
            agent_source="developer-agent",
            summary=f"改动说明 {LITERAL}",
        )
        error, fragment = _split_window_error(APPLY_ERROR_CONTEXT_CHARS)
        await container.proposal_repo.set_apply_result(
            change.id,
            status=VirtualChangeStatus.FAILED,
            apply_error=error,
        )

        pack = await package_context(container, task_id=str(task.id))
        content = pack["content"]
        assert LITERAL not in content
        assert fragment not in content
        assert PLACEHOLDER in content
        # 任务描述与提案说明都真的走了打码（各自贡献一个占位符）
        assert content.count(PLACEHOLDER) >= 2
    finally:
        await container.dispose()


# --- 第四批：知识索引标题 / HTTP handoff ---


async def test_knowledge_conversation_title_is_redacted_before_storage(
    literal_settings: Settings, db_schema: None
) -> None:
    """对话标题也会入库并可被检索：入库前要按清单打码。"""
    container = Container(literal_settings)
    try:
        task_id = uuid.uuid4()
        await container.task_repo.create(
            task_id=task_id,
            description=f"标题 {LITERAL}",
            priority=0,
            project_id=None,
            agent_id=None,
        )
        await container.task_repo.add_messages(
            task_id, [MessageDraft(role="user", content="正文不敏感")]
        )
        assert await container.knowledge_indexer.index_conversations() == 1
        documents = await container.knowledge_repo.list_documents(CONVERSATION)
        assert documents and documents[0].title
        assert LITERAL not in documents[0].title
        assert PLACEHOLDER in documents[0].title
    finally:
        await container.dispose()


def test_http_handoff_redacts_configured_literal(
    literal_settings: Settings, db_schema: None
) -> None:
    """HTTP handoff 不再把 task_messages 原文交给摘要并回传。"""
    seed = Container(literal_settings)
    task_id = uuid.uuid4()
    try:
        asyncio.run(
            seed.task_repo.create(
                task_id=task_id,
                description=f"任务描述 {LITERAL}",
                priority=0,
                project_id=None,
                agent_id=None,
            )
        )
        asyncio.run(
            seed.task_repo.add_messages(
                task_id,
                [
                    MessageDraft(role="user", content=f"用户消息 {LITERAL}"),
                    MessageDraft(role="assistant", content="助手回复"),
                ],
            )
        )
    finally:
        asyncio.run(seed.dispose())

    app = create_app(literal_settings)
    with TestClient(app) as client:
        response = client.post(f"/api/v1/tasks/{task_id}/handoff")
        assert response.status_code == 200, response.text
        body = json.dumps(response.json(), ensure_ascii=False)
        assert LITERAL not in body
        assert LITERAL[8:] not in body  # 截断片段也不得漏出
        assert PLACEHOLDER in body


# --- 第六批：任务对象投影 / 审批与计划推流 / 中途截断 flush ---


def test_task_object_http_projection_redacts_configured_literal(
    literal_settings: Settings, db_schema: None
) -> None:
    """创建 / 详情 / 列表返回的 task 对象都是投影：description 不得带明文，库里仍是原文。"""
    description = f"修复登录 {LITERAL}"
    app = create_app(literal_settings)
    with TestClient(app) as client:
        container: Container = client.app.state.container  # type: ignore[attr-defined]
        response = client.post("/api/v1/tasks", json={"description": description})
        assert response.status_code == 200, response.text
        created = response.json()["data"]
        assert LITERAL not in json.dumps(created, ensure_ascii=False)
        assert PLACEHOLDER in created["description"]

        detail = client.get(f"/api/v1/tasks/{created['id']}")
        assert detail.status_code == 200, detail.text
        detail_body = json.dumps(detail.json(), ensure_ascii=False)
        assert LITERAL not in detail_body
        assert PLACEHOLDER in detail_body

        listing = client.get("/api/v1/tasks")
        assert listing.status_code == 200, listing.text
        listing_body = json.dumps(listing.json(), ensure_ascii=False)
        assert LITERAL not in listing_body
        assert PLACEHOLDER in listing_body

        stored = asyncio.run(container.task_repo.get(uuid.UUID(created["id"])))
        assert stored.description == description


def test_task_pending_decision_projection_redacts_configured_literal(
    literal_settings: Settings, db_schema: None
) -> None:
    """decisions / pending_decision 也是任务对象投影的一部分，问题与说明都要打码。"""
    seed = Container(literal_settings)
    task_id = uuid.uuid4()
    decision = {
        "id": "decision-literal-1",
        "question": f"选哪个方案 {LITERAL}",
        "options": [{"label": "A", "description": f"方案说明 {LITERAL}"}],
        "context": f"背景 {LITERAL}",
        "recommendation": None,
        "mode": "manual",
        "status": "pending",
        "chosen": None,
        "note": None,
        "created_at": "2026-01-01T00:00:00+00:00",
        "resolved_at": None,
    }
    try:
        asyncio.run(
            seed.task_repo.create(
                task_id=task_id,
                description="等待选择",
                priority=0,
                project_id=None,
                agent_id=None,
            )
        )
        asyncio.run(seed.task_repo.raise_decision(task_id, decision))
    finally:
        asyncio.run(seed.dispose())

    app = create_app(literal_settings)
    with TestClient(app) as client:
        container: Container = client.app.state.container  # type: ignore[attr-defined]
        response = client.get(f"/api/v1/tasks/{task_id}")
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        body = json.dumps(data, ensure_ascii=False)
        assert LITERAL not in body
        assert PLACEHOLDER in body
        assert data["pending_decision"] is not None
        assert LITERAL not in json.dumps(data["decisions"], ensure_ascii=False)

        stored = asyncio.run(container.task_repo.get(task_id))
        assert LITERAL in json.dumps(stored.decisions, ensure_ascii=False)


async def test_approval_and_expiry_stream_projections_redact_configured_literal(
    literal_settings: Settings, db_schema: None
) -> None:
    """审批卡与超时结果都以消息投影推流：title / detail / decision record 不得带明文。"""
    from flux.core.task_engine.approvals import _expire, raise_approval

    container = Container(literal_settings)
    try:
        task = await container.task_repo.create(
            task_id=uuid.uuid4(),
            description="审批投影用例",
            priority=0,
            project_id=None,
            agent_id=None,
        )
        record = await raise_approval(
            container,
            task_id=task.id,
            run_id="run-approval-literal",
            kind="high_risk_command",
            title=f"是否允许执行 {LITERAL}",
            detail=f"命令：rm -rf {LITERAL}",
            meta={"command": f"rm -rf {LITERAL}", "rule": "rm -rf"},
        )
        await _expire(
            container,
            task_id=task.id,
            decision_id=record["id"],
            run_id="run-approval-literal",
        )

        events = container.task_stream.poll(task.id)
        streamed = json.dumps([event.to_dict() for event in events], ensure_ascii=False)
        assert LITERAL not in streamed
        assert PLACEHOLDER in streamed

        # 落库消息与决策记录仍是原文，只有推流投影被打码。
        stored = await container.task_repo.get(task.id)
        assert LITERAL in json.dumps(stored.decisions, ensure_ascii=False)
        messages, _ = await container.task_repo.list_messages(task.id)
        assert LITERAL in json.dumps([m.to_dict() for m in messages], ensure_ascii=False)
    finally:
        await container.dispose()


async def test_approval_bus_events_redact_configured_literal(
    literal_settings: Settings, db_schema: None
) -> None:
    """EventBus 上的审批事件是订阅者投影：meta 不得带明文，库中决策记录仍是原文。"""
    from flux.core.task_engine.approvals import _expire, raise_approval

    container = Container(literal_settings)
    received: list[tuple[str, dict[str, object]]] = []

    def handler(event: str, payload: dict[str, object]) -> None:
        received.append((event, payload))

    container.bus.subscribe(Events.APPROVAL_REQUESTED, handler)
    container.bus.subscribe(Events.APPROVAL_RESOLVED, handler)
    try:
        task = await container.task_repo.create(
            task_id=uuid.uuid4(),
            description="审批总线投影用例",
            priority=0,
            project_id=None,
            agent_id=None,
        )
        record = await raise_approval(
            container,
            task_id=task.id,
            run_id="run-approval-bus",
            kind="high_risk_command",
            title=f"是否允许执行 {LITERAL}",
            detail=f"命令：rm -rf {LITERAL}",
            meta={"command": f"rm -rf {LITERAL}", "rule": "rm -rf"},
        )
        await _expire(
            container,
            task_id=task.id,
            decision_id=record["id"],
            run_id="run-approval-bus",
        )

        assert [event for event, _payload in received] == [
            Events.APPROVAL_REQUESTED,
            Events.APPROVAL_RESOLVED,
        ]
        requested = received[0][1]
        for event, payload in received:
            body = json.dumps(payload, ensure_ascii=False)
            assert LITERAL not in body, event
        # 审批请求里的 meta.command 走统一占位，订阅者拿不到明文命令。
        requested_meta = json.dumps(requested.get("meta"), ensure_ascii=False)
        assert PLACEHOLDER in requested_meta
        assert str(requested.get("run_id")) == "run-approval-bus"

        # 内部决策记录仍是原文：打码只发生在总线投影上。
        stored = await container.task_repo.get(task.id)
        stored_body = json.dumps(stored.decisions, ensure_ascii=False)
        assert LITERAL in stored_body
        assert "rm -rf " + LITERAL in stored_body
    finally:
        await container.dispose()


async def test_supervisor_conversation_tools_redact_configured_literal(
    literal_settings: Settings, db_schema: None
) -> None:
    """Supervisor 的对话工具把任务 / 消息交给模型前必须打码，库里仍是原文。"""
    from flux.core.mcp.tools.supervisor_tools import (
        assistant_conversation,
        assistant_conversations,
    )

    container = Container(literal_settings)
    try:
        task = await container.task_repo.create(
            task_id=uuid.uuid4(),
            description=f"对话标题 {LITERAL}",
            priority=0,
            project_id=None,
            agent_id=None,
        )
        await container.task_repo.add_messages(
            task.id,
            [
                MessageDraft(
                    role="assistant",
                    kind="text",
                    content=f"口令是 {LITERAL}",
                    payload={"tool": {"output": f"stdout: {LITERAL}"}},
                )
            ],
        )
        ctx = ToolContext(
            container=container,
            identity=_identity(),
            tool_name="assistant.conversation",
        )

        detail = await assistant_conversation(ctx, {"task_id": str(task.id)})
        detail_body = json.dumps(detail, ensure_ascii=False)
        assert LITERAL not in detail_body
        assert PLACEHOLDER in detail_body
        for message in detail["messages"]:
            assert LITERAL not in json.dumps(message, ensure_ascii=False)

        listing = await assistant_conversations(ctx, {"include_assistant": True})
        listing_body = json.dumps(listing, ensure_ascii=False)
        assert LITERAL not in listing_body
        assert PLACEHOLDER in listing_body

        # 存储语义未变：库里任务描述与消息正文仍是原文。
        stored = await container.task_repo.get(task.id)
        assert stored.description == f"对话标题 {LITERAL}"
        messages, _ = await container.task_repo.list_messages(task.id)
        assert messages[0].content == f"口令是 {LITERAL}"
    finally:
        await container.dispose()


async def test_plan_card_stream_projection_redacts_configured_literal(
    literal_settings: Settings,
    db_schema: None,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """计划卡的 title / steps / markdown 会随消息投影下发，推流前必须打码。"""
    from flux.core.mcp.tools.base import ToolContext

    plan_tools = importlib.import_module("flux.core.mcp.tools.plan_tools")
    monkeypatch.setattr(plan_tools, "PLANS_DIR", tmp_path / "plans")
    container = Container(literal_settings)
    try:
        task = await container.task_repo.create(
            task_id=uuid.uuid4(),
            description="计划卡投影用例",
            priority=0,
            project_id=None,
            agent_id=None,
        )
        run_id = uuid.uuid4().hex
        await container.run_repo.create(
            run_id=run_id,
            session_id="s",
            instruction="写计划",
            status=DshRunStatus.RUNNING,
            task_id=task.id,
        )
        ctx = ToolContext(
            container=container,
            identity=AgentIdentity(
                agent_id=str(uuid.uuid4()),
                token_id="t",
                scopes=frozenset({Capability.PLAN_WRITE}),
                run_id=run_id,
                permission_mode="plan",
            ),
            tool_name="plan.write",
        )
        await plan_tools.plan_write(
            ctx,
            {
                "title": f"计划 {LITERAL}",
                "steps": [{"title": f"步骤 {LITERAL}", "detail": f"说明 {LITERAL}"}],
                "files": [f"{LITERAL}.py"],
                "markdown": f"补充 {LITERAL}",
            },
        )

        events = container.task_stream.poll(task.id)
        streamed = json.dumps([event.to_dict() for event in events], ensure_ascii=False)
        assert LITERAL not in streamed
        assert PLACEHOLDER in streamed

        # 落库计划卡保持原文，供后续执行指令使用。
        messages, _ = await container.task_repo.list_messages(task.id)
        card = next(message for message in messages if message.kind == "plan_card")
        assert LITERAL in json.dumps(card.to_dict(), ensure_ascii=False)
    finally:
        await container.dispose()


def test_agent_switch_stream_projection_redacts_configured_literal(
    literal_settings: Settings, db_schema: None
) -> None:
    """agent_switch 事件里的 task / message 投影同样不得带任务描述或交接卡明文。"""
    app = create_app(literal_settings)
    with TestClient(app) as client:
        container: Container = client.app.state.container  # type: ignore[attr-defined]

        def _agent(name: str) -> str:
            response = client.post(
                "/api/v1/agents", json={"name": name, "role": "developer", "runtime": "dsh"}
            )
            assert response.status_code == 200, response.text
            return str(response.json()["data"]["id"])

        agent_a = _agent(f"builder-{uuid.uuid4().hex[:8]}")
        agent_b = _agent(f"reviewer-{uuid.uuid4().hex[:8]}")
        created = client.post(
            "/api/v1/tasks",
            json={"description": f"切换 Agent {LITERAL}", "agent_id": agent_a},
        ).json()["data"]
        task_id = uuid.UUID(created["id"])

        asyncio.run(container.task_repo.set_status(task_id, TaskStatus.RUNNING))
        queued = client.post(f"/api/v1/tasks/{created['id']}/agent", json={"agent_id": agent_b})
        assert queued.status_code == 200, queued.text
        asyncio.run(container.task_repo.set_status(task_id, TaskStatus.COMPLETED))

        async def _apply_pending() -> None:
            task = await container.task_repo.get(task_id)
            await container.agent_switch.apply_pending(task, "run-switch-literal", "completed")

        asyncio.run(_apply_pending())

        events = [event.to_dict() for event in container.task_stream.poll(created["id"])]
        streamed = json.dumps(events, ensure_ascii=False)
        assert "agent_switched" in [event["type"] for event in events]
        assert LITERAL not in streamed
        assert PLACEHOLDER in streamed

        stored = asyncio.run(container.task_repo.get(task_id))
        assert LITERAL in stored.description


async def test_dsh_bridge_stream_projection_redacts_configured_literal(
    literal_settings: Settings, db_schema: None
) -> None:
    """DSH 收尾消息（含自动重试失败原因）推流前也要走统一投影打码。"""
    container = Container(literal_settings)
    try:
        task = await container.task_repo.create(
            task_id=uuid.uuid4(),
            description="DSH 收尾投影用例",
            priority=0,
            project_id=None,
            agent_id=None,
        )
        await container.task_runs._retry_failed_to_start(  # noqa: SLF001
            task, RuntimeError(f"启动失败 {LITERAL}")
        )
        events = container.task_stream.poll(task.id)
        streamed = json.dumps([event.to_dict() for event in events], ensure_ascii=False)
        assert LITERAL not in streamed
        assert PLACEHOLDER in streamed
        messages, _ = await container.task_repo.list_messages(task.id)
        assert LITERAL in json.dumps([m.to_dict() for m in messages], ensure_ascii=False)
    finally:
        await container.dispose()


def test_streaming_delta_abort_drops_incomplete_literal_prefix(
    literal_settings: Settings,
) -> None:
    """中途截断时，未完成的字面量前半截不能被 flush 当正文放出；正常结束仍放安全尾巴。"""
    from flux.api.v1.tasks import _StreamingDeltaRedactor

    container = Container(literal_settings)
    try:
        prefix = LITERAL[:11]
        redactor = _StreamingDeltaRedactor(container)
        assert redactor.feed(f"安全前缀 {prefix}") == "安全前缀 "
        assert redactor.flush(abort=True) == ""
        # abort 后继续 feed 也不会把之前丢弃的前缀补发出来。
        assert redactor.feed("") == ""

        normal = _StreamingDeltaRedactor(container)
        assert normal.feed("hello") == ""
        assert normal.feed(" world") == "hello "
        assert normal.flush() == "world"
    finally:
        asyncio.run(container.dispose())


def test_task_stream_abort_flush_does_not_leak_incomplete_prefix(
    literal_settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """真实 POST 异常路径：流到字面量前半段后中断，delta 帧与拼接文本都不得有残片。"""
    from flux.core.task_engine.assistant import TaskAssistant

    prefix = LITERAL[:11]
    fragment = LITERAL[8:]

    async def fake_respond(self: TaskAssistant, *, on_delta: object = None, **_kwargs: object):
        assert callable(on_delta)
        await on_delta(f"好的，口令是 {prefix}")  # type: ignore[misc]
        raise RuntimeError("stream interrupted")

    monkeypatch.setattr(TaskAssistant, "respond", fake_respond)
    app = create_app(literal_settings)
    with TestClient(app, raise_server_exceptions=False) as client:
        container: Container = client.app.state.container  # type: ignore[attr-defined]
        created = client.post("/api/v1/tasks", json={"description": "中途截断"}).json()["data"]
        response = client.post(f"/api/v1/tasks/{created['id']}/messages", json={"content": "hi"})
        assert response.status_code == 500
        events = [event.to_dict() for event in container.task_stream.poll(created["id"])]

    deltas = [
        str(event["data"].get("text") or "")
        for event in events
        if event["type"] == "assistant_delta"
    ]
    joined = "".join(deltas)
    for frame in deltas:
        assert LITERAL not in frame
        assert prefix not in frame
        assert fragment not in frame
    assert LITERAL not in joined
    assert prefix not in joined
    assert fragment not in joined
    # 前半段之前的安全正文仍可正常流出，不因中断把整段回复吞掉。
    assert joined.strip() == "好的，口令是"


def test_task_stream_flush_releases_safe_deferred_tail(
    literal_settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """正常结束时，被暂缓的普通尾巴仍要 flush 出去（不能为了安全把回复截断）。"""
    deltas, _events, _body = _drive_streamed_reply(
        literal_settings, monkeypatch, ["hello", " world"]
    )
    assert "".join(deltas) == "hello world"


def test_streaming_delta_normal_flush_drops_incomplete_secret_prefixes(
    literal_settings: Settings,
) -> None:
    """正常结束也不能把字面量 / 令牌的未完成前缀当正文放：普通尾巴除外。"""
    from flux.api.v1.tasks import _StreamingDeltaRedactor

    container = Container(literal_settings)
    try:
        prefix = LITERAL[:11]
        literal_tail = _StreamingDeltaRedactor(container)
        assert literal_tail.feed(f"安全前缀 {prefix}") == "安全前缀 "
        assert literal_tail.flush() == ""

        # 正常 flush 也不放 sk- / JWT / Bearer / 未闭合 PEM 的未完成前缀。
        for sneak in (
            "sk-",
            "sk-proj-abc",
            "eyJhbGciOi",
            "Bearer abc123",
            "-----BEGIN RSA PRIVATE KEY-----\nMIIE",
        ):
            redactor = _StreamingDeltaRedactor(container)
            redactor.feed(sneak)
            leaked = redactor.flush()
            assert leaked == "", sneak
            for fragment in ("sk-", "sk-proj", "eyJ", "Bearer", "BEGIN RSA"):
                assert fragment not in leaked

        # 对照：普通完整短句正常结束仍应完整流出。
        normal = _StreamingDeltaRedactor(container)
        assert normal.feed("hello") == ""
        assert normal.feed(" world") == "hello "
        assert normal.flush() == "world"
    finally:
        asyncio.run(container.dispose())


def test_task_stream_normal_flush_drops_incomplete_literal_prefix(
    literal_settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """真实 POST 正常结束：停在字面量前半段时，delta 帧与拼接文本都不放残片。"""
    prefix = LITERAL[:11]
    deltas, _events, _body = _drive_streamed_reply(
        literal_settings, monkeypatch, [f"好的，口令是 {prefix}"]
    )
    joined = "".join(deltas)
    assert LITERAL not in joined
    assert prefix not in joined
    assert LITERAL[8:] not in joined
    for frame in deltas:
        assert prefix not in frame
        assert LITERAL[8:] not in frame
    # 前半段之前的安全正文仍完整流出。
    assert joined.strip() == "好的，口令是"


# --- 第八批：Bearer 全小写长片段 / 落库与消息投影的未完成前缀 ---

#: 全小写、无数字/大写/符号的长令牌片段（虚构，不是任何真实凭据）。
BEARER_TOKEN_SAMPLE = "abcdefghijklmnopqrstuvwxyzabcdef"


def _drive_streamed_round(
    literal_settings: Settings,
    monkeypatch: pytest.MonkeyPatch,
    chunks: list[str],
    *,
    user_content: str = "hi",
) -> tuple[list[str], list[dict[str, object]], dict[str, object], list[object], list[dict]]:
    """经真实 POST 路径驱动一轮回复，并带回落库原文、GET 投影与推流事件。"""
    from flux.core.task_engine.assistant import AssistantTurn, TaskAssistant

    reply = "".join(chunks)

    async def fake_respond(self: TaskAssistant, *, on_delta: object = None, **_kwargs: object):
        assert callable(on_delta)
        for chunk in chunks:
            await on_delta(chunk)  # type: ignore[misc]
        return AssistantTurn(reply=reply, provider="fake", model="fake-model")

    monkeypatch.setattr(TaskAssistant, "respond", fake_respond)
    app = create_app(literal_settings)
    with TestClient(app) as client:
        container: Container = client.app.state.container  # type: ignore[attr-defined]
        task = client.post("/api/v1/tasks", json={"description": "打码边界"}).json()["data"]
        response = client.post(
            f"/api/v1/tasks/{task['id']}/messages", json={"content": user_content}
        )
        assert response.status_code == 200, response.text
        events = [event.to_dict() for event in container.task_stream.poll(task["id"])]
        listed = client.get(f"/api/v1/tasks/{task['id']}/messages")
        assert listed.status_code == 200
        rows, _ = asyncio.run(container.task_repo.list_messages(uuid.UUID(task["id"])))
    deltas = [
        str(event["data"].get("text") or "")
        for event in events
        if event["type"] == "assistant_delta"
    ]
    return deltas, events, response.json(), list(rows), listed.json()["data"]


def test_streaming_delta_flush_drops_lowercase_and_punctuated_bearer_tokens(
    literal_settings: Settings,
) -> None:
    """Bearer 大小写与尾随标点都不能绕过 flush；普通业务短词仍照常放出。"""
    from flux.api.v1.tasks import _StreamingDeltaRedactor

    token = BEARER_TOKEN_SAMPLE
    container = Container(literal_settings)
    try:
        for sneak in (
            f"Bearer {token}",
            f"bearer {token}",
            f"Bearer {token}。",
            f"bearer {token}。",
        ):
            normal = _StreamingDeltaRedactor(container)
            normal.feed(sneak)
            assert normal.flush() == "", sneak

            aborted = _StreamingDeltaRedactor(container)
            aborted.feed(sneak)
            leaked = aborted.flush(abort=True)
            assert token not in leaked, sneak

        # 对照：普通短词（含复数）不得被误杀。
        for prose in ("Bearer token", "Bearer tokens"):
            redactor = _StreamingDeltaRedactor(container)
            redactor.feed(prose)
            assert redactor.flush() == prose, prose
    finally:
        asyncio.run(container.dispose())


def test_task_stream_normal_flush_drops_lowercase_bearer_token_everywhere(
    literal_settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """正常结束停在 `bearer <全小写长片段>`：增量、落库、GET 与推流都不得出现该片段。"""
    token = BEARER_TOKEN_SAMPLE
    deltas, events, body, rows, listed = _drive_streamed_round(
        literal_settings, monkeypatch, [f"凭证是 bearer {token}"]
    )

    joined = "".join(deltas)
    assert token not in joined
    assert "凭证是" in joined  # 安全前缀仍正常流出
    for frame in deltas:
        assert token not in frame

    stored = json.dumps([row.to_dict() for row in rows], ensure_ascii=False)  # type: ignore[attr-defined]
    for payload in (
        stored,
        json.dumps(events, ensure_ascii=False),
        json.dumps(body, ensure_ascii=False),
        json.dumps(listed, ensure_ascii=False),
    ):
        assert token not in payload


def test_assistant_storage_and_projection_drop_incomplete_literal_prefix(
    literal_settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """正常结束停在字面量前半段：落库 assistant、GET messages 与最终推流都无残片。"""
    from flux.enums import TaskMessageRole

    prefix = LITERAL[:11]
    fragment = LITERAL[8:]
    user_text = f"用户自己的口令 {LITERAL}"
    deltas, events, body, rows, listed = _drive_streamed_round(
        literal_settings, monkeypatch, [f"好的，口令是 {prefix}"], user_content=user_text
    )

    joined = "".join(deltas)
    assert LITERAL not in joined
    assert prefix not in joined
    assert fragment not in joined
    assert "好的，口令是" in joined
    for frame in deltas:
        assert prefix not in frame
        assert fragment not in frame

    # 落库原文（不经 HTTP 投影）：assistant 无完整字面量、无前缀残片；user 原文不动。
    assistant_rows = [m for m in rows if m.role == TaskMessageRole.ASSISTANT.value]  # type: ignore[attr-defined]
    assert assistant_rows, "assistant 回复应已落库"
    stored = assistant_rows[-1]
    stored_dump = json.dumps(stored.to_dict(), ensure_ascii=False)  # type: ignore[attr-defined]
    assert LITERAL not in stored_dump
    assert prefix not in stored_dump
    assert fragment not in stored_dump
    assert "好的，口令是" in stored.content  # type: ignore[attr-defined]

    user_rows = [m for m in rows if m.role == TaskMessageRole.USER.value]  # type: ignore[attr-defined]
    assert user_rows[-1].content == user_text  # type: ignore[attr-defined]

    # HTTP GET messages：assistant 干净；user 的完整字面量仍按投影打码。
    for row in listed:
        dumped = json.dumps(row, ensure_ascii=False)
        if row["role"] == "assistant":
            assert LITERAL not in dumped
            assert prefix not in dumped
            assert fragment not in dumped
            assert "好的，口令是" in row["content"]
        else:
            assert LITERAL not in dumped
            assert PLACEHOLDER in dumped

    # 推流最终 assistant_message 与 POST 响应同样干净。
    for payload in (
        json.dumps(events, ensure_ascii=False),
        json.dumps(body, ensure_ascii=False),
    ):
        assert LITERAL not in payload
        assert prefix not in payload
        assert fragment not in payload


# --- 第九批：句中小写 bearer / 全部 assistant 落库路径 ---

#: 与 test_context_redact 同一虚构片段：高辅音、全小写、长度 8–31，不是真实凭据。
INLINE_BEARER_TOKEN = "qxzjvkwpqzbcdfghjklm"
TOKEN_PLACEHOLDER = "[REDACTED:token]"
INCOMPLETE_PREFIX = LITERAL[:11]  # CUSTOM_LITE
INCOMPLETE_FRAGMENT = LITERAL[8:]  # ITERAL_SMOKE_XYZ


def test_streaming_delta_flush_keeps_lowercase_bearer_english_prose(
    literal_settings: Settings,
) -> None:
    """对照：`bearer tokenization` / `bearer token(s)` 正常结束仍完整放出。"""
    from flux.api.v1.tasks import _StreamingDeltaRedactor

    container = Container(literal_settings)
    try:
        for prose in ("bearer tokenization", "bearer token", "bearer tokens"):
            redactor = _StreamingDeltaRedactor(container)
            redactor.feed(prose)
            assert redactor.flush() == prose, prose
    finally:
        asyncio.run(container.dispose())


def test_inline_lowercase_bearer_token_not_in_stream_http_or_storage(
    literal_settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """句中的 `bearer <全小写片段>`（后面还有正文）不得进入增量、投影或 assistant 落库。"""
    token = INLINE_BEARER_TOKEN
    chunks = ["凭证是 bearer ", token[:5], token[5:], "，后面还有正文。"]
    deltas, events, body, rows, listed = _drive_streamed_round(
        literal_settings, monkeypatch, chunks
    )

    joined = "".join(deltas)
    assert "后面还有正文" in joined  # 令牌之后的正文仍完整流出
    assert token not in joined
    assert TOKEN_PLACEHOLDER in joined
    for frame in deltas:
        assert token not in frame

    assistant_rows = [m for m in rows if m.role == "assistant"]
    assert assistant_rows
    stored_dump = json.dumps(assistant_rows[-1].to_dict(), ensure_ascii=False)
    assert token not in stored_dump
    assert TOKEN_PLACEHOLDER in assistant_rows[-1].content
    assert "后面还有正文" in assistant_rows[-1].content

    for payload in (
        json.dumps(events, ensure_ascii=False),
        json.dumps(body, ensure_ascii=False),
        json.dumps(listed, ensure_ascii=False),
    ):
        assert token not in payload
        assert TOKEN_PLACEHOLDER in payload


def test_lowercase_bearer_english_prose_survives_stream(
    literal_settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """对照：`bearer tokenization` / `bearer tokens` 这类普通英语短语不得被打码。"""
    reply = "说明 bearer tokenization 与 bearer tokens 的区别。"
    deltas, _events, _body, rows, listed = _drive_streamed_round(
        literal_settings, monkeypatch, [reply]
    )
    joined = "".join(deltas)
    assert joined == reply
    assert TOKEN_PLACEHOLDER not in joined

    assistant_rows = [m for m in rows if m.role == "assistant"]
    assert assistant_rows[-1].content == reply
    listed_assistant = [row for row in listed if row["role"] == "assistant"]
    assert listed_assistant[-1]["content"] == reply


async def test_approval_card_storage_drops_incomplete_secret_prefix(
    literal_settings: Settings, db_schema: None
) -> None:
    """审批卡消息与 decision JSON 直接读库也不得留下 `CUSTOM_LITE` / `ITERAL_SMOKE_XYZ`。"""
    from flux.core.task_engine.approvals import raise_approval

    container = Container(literal_settings)
    try:
        task = await container.task_repo.create(
            task_id=uuid.uuid4(),
            description="审批前缀用例",
            priority=0,
            project_id=None,
            agent_id=None,
        )
        await raise_approval(
            container,
            task_id=task.id,
            run_id="run-approval-prefix",
            kind="high_risk_command",
            title=f"是否允许执行 {INCOMPLETE_PREFIX}",
            detail=f"命令：rm -rf {INCOMPLETE_PREFIX}",
            meta={"command": f"rm -rf {INCOMPLETE_PREFIX}", "rule": "rm -rf"},
        )

        messages, _ = await container.task_repo.list_messages(task.id)
        stored_task = await container.task_repo.get(task.id)
        dump = json.dumps([m.to_dict() for m in messages], ensure_ascii=False)
        dump += json.dumps(stored_task.decisions, ensure_ascii=False)
        assert LITERAL not in dump
        assert INCOMPLETE_PREFIX not in dump
        assert INCOMPLETE_FRAGMENT not in dump
        assert "是否允许执行" in dump
    finally:
        await container.dispose()


def test_decision_storage_and_projection_drop_incomplete_secret_prefix(
    literal_settings: Settings, db_schema: None
) -> None:
    """决策卡走真实 HTTP 登记：消息、decision JSON 与响应投影都无未完成前缀。"""
    app = create_app(literal_settings)
    with TestClient(app) as client:
        container: Container = client.app.state.container  # type: ignore[attr-defined]
        created = client.post("/api/v1/tasks", json={"description": "决策前缀用例"}).json()["data"]
        task_id = uuid.UUID(created["id"])
        asyncio.run(container.task_repo.set_run_id(task_id, "run-decision-prefix"))
        # user 对照：同一任务里的用户原文不因落库消毒被改动。
        user_text = f"用户自己的口令 {INCOMPLETE_PREFIX}"
        asyncio.run(
            container.task_repo.add_messages(
                task_id, [MessageDraft(role="user", content=user_text)]
            )
        )

        response = client.post(
            f"/api/v1/tasks/{created['id']}/decisions",
            json={
                "question": f"选哪个方案 {INCOMPLETE_PREFIX}",
                "options": [
                    {"label": "A", "description": f"方案说明 {INCOMPLETE_PREFIX}"},
                    {"label": "B", "description": "备选方案"},
                ],
                "context": f"背景 {INCOMPLETE_PREFIX}",
            },
        )
        assert response.status_code == 200, response.text
        response_body = json.dumps(response.json(), ensure_ascii=False)
        assert INCOMPLETE_PREFIX not in response_body
        assert INCOMPLETE_FRAGMENT not in response_body

        messages, _ = asyncio.run(container.task_repo.list_messages(task_id))
        stored_task = asyncio.run(container.task_repo.get(task_id))
        assistant_dump = json.dumps(
            [m.to_dict() for m in messages if m.role == "assistant"], ensure_ascii=False
        )
        assistant_dump += json.dumps(stored_task.decisions, ensure_ascii=False)
        assert LITERAL not in assistant_dump
        assert INCOMPLETE_PREFIX not in assistant_dump
        assert INCOMPLETE_FRAGMENT not in assistant_dump
        assert "选哪个方案" in assistant_dump

        user_rows = [m for m in messages if m.role == "user"]
        assert user_rows[-1].content == user_text


async def test_dsh_finish_storage_drops_incomplete_secret_prefix(
    literal_settings: Settings, db_schema: None
) -> None:
    """DSH 收尾消息与 payload 直接读库也无未完成前缀，原有安全正文仍在。"""
    container = Container(literal_settings)
    try:
        task = await container.task_repo.create(
            task_id=uuid.uuid4(),
            description="DSH 收尾前缀用例",
            priority=0,
            project_id=None,
            agent_id=None,
        )
        await container.task_runs._retry_failed_to_start(  # noqa: SLF001
            task, RuntimeError(f"启动失败 {INCOMPLETE_PREFIX}")
        )

        messages, _ = await container.task_repo.list_messages(task.id)
        dump = json.dumps([m.to_dict() for m in messages], ensure_ascii=False)
        assert LITERAL not in dump
        assert INCOMPLETE_PREFIX not in dump
        assert INCOMPLETE_FRAGMENT not in dump
        assert "自动重试未能启动" in dump
        assert "启动失败" in dump
    finally:
        await container.dispose()


def test_task_summary_storage_drops_incomplete_secret_prefix(
    literal_settings: Settings, db_schema: None
) -> None:
    """建任务带入的前情摘要（assistant 消息）直接读库也无未完成前缀。"""
    app = create_app(literal_settings)
    with TestClient(app) as client:
        container: Container = client.app.state.container  # type: ignore[attr-defined]
        response = client.post(
            "/api/v1/tasks",
            json={
                "description": "摘要前缀用例",
                "summary": f"上一轮前情 {INCOMPLETE_PREFIX}",
                "start": False,
            },
        )
        assert response.status_code == 200, response.text
        task_id = uuid.UUID(response.json()["data"]["id"])

        messages, _ = asyncio.run(container.task_repo.list_messages(task_id))
        summary_rows = [m for m in messages if m.kind == "summary"]
        assert summary_rows
        dump = json.dumps(summary_rows[-1].to_dict(), ensure_ascii=False)
        assert LITERAL not in dump
        assert INCOMPLETE_PREFIX not in dump
        assert INCOMPLETE_FRAGMENT not in dump
        assert "上一轮前情" in summary_rows[-1].content


async def test_group_bot_reply_storage_drops_incomplete_secret_prefix(
    literal_settings: Settings, db_schema: None
) -> None:
    """群聊 bot 正文接入同一套消毒帮手；user 群消息原文保持不动（路由仍不挂载）。"""
    from flux.core.group.repository import GroupMessageDraft

    container = Container(literal_settings)
    try:
        group = await container.group_repo.create(name="前缀群")
        user_text = f"用户原文 {LITERAL}"
        await container.group_repo.add_messages(
            group.id,
            [
                GroupMessageDraft(role="user", content=user_text, author_name="我"),
                GroupMessageDraft(
                    role="bot",
                    content=f"回复 {INCOMPLETE_PREFIX}",
                    author_name="bot",
                ),
            ],
        )
        rows, _ = await container.group_repo.list_messages(group.id)
        bot_dump = json.dumps(rows[1].to_dict(), ensure_ascii=False)
        assert INCOMPLETE_PREFIX not in bot_dump
        assert INCOMPLETE_FRAGMENT not in bot_dump
        assert rows[0].content == user_text
        assert "回复" in rows[1].content
    finally:
        await container.dispose()


def test_redacted_message_only_sanitizes_assistant_incomplete_prefix(
    literal_settings: Settings,
) -> None:
    """投影层：assistant 的未完成前缀被去掉（含同正文 payload），user 手打前缀不吞。"""
    from flux.core.context.projection import redacted_message

    prefix = LITERAL[:11]
    user_message = SimpleNamespace(
        to_dict=lambda: {"role": "user", "kind": "text", "content": f"用户输入 {prefix}"}
    )
    user_data = redacted_message(literal_settings, user_message)
    assert user_data["content"] == f"用户输入 {prefix}"

    assistant_message = SimpleNamespace(
        to_dict=lambda: {
            "role": "assistant",
            "kind": "text",
            "content": f"好的，口令是 {prefix}",
            "payload": {"echo": f"好的，口令是 {prefix}", "other": "保留"},
        }
    )
    assistant_data = redacted_message(literal_settings, assistant_message)
    assert prefix not in assistant_data["content"]
    assert "好的，口令是" in assistant_data["content"]
    assert prefix not in json.dumps(assistant_data["payload"], ensure_ascii=False)
    assert assistant_data["payload"]["other"] == "保留"


# --- 第十批：未注入消毒来源时也必须默认生效 ---
#
# 落库消毒此前依赖 Container 调 `set_assistant_sanitizer_source`。调用方只写
# `TaskRepository(session_factory)` / `GroupRepository(session_factory)` 时内置规则
# 会整体失效。下面全部**直接构造仓储且不注入来源**，读库验证默认消毒；不借 Container。


def _bare_session_factory(settings: Settings):
    """只按数据库地址建引擎与会话工厂，不装配 Container、不注入任何 Settings。"""
    engine = create_engine(settings.database_url)
    return engine, create_session_factory(engine)


async def test_task_repository_without_injected_source_sanitizes_assistant(
    settings: Settings, db_schema: None
) -> None:
    """`TaskRepository(session_factory)` 不注入来源：内置规则与未完成前缀仍生效。"""
    engine, factory = _bare_session_factory(settings)
    try:
        repo = TaskRepository(factory)  # 刻意不调用 set_assistant_sanitizer_source
        task_id = uuid.uuid4()
        await repo.create(
            task_id=task_id,
            description="默认消毒",
            priority=0,
            project_id=None,
            agent_id=None,
        )

        token = INLINE_BEARER_TOKEN
        user_text = f"用户自己的口令 {LITERAL}，凭证 bearer {token}"
        incomplete_fragments = (
            "sk-",
            "eyJhbGciOi",
            "Bearer abc123",
            "-----BEGIN RSA PRIVATE KEY-----\nMIIE",
        )
        await repo.add_messages(
            task_id,
            [
                MessageDraft(role="user", content=user_text),
                MessageDraft(role="assistant", content=f"凭证是 bearer {token}，后面还有正文。"),
                *[
                    MessageDraft(role="assistant", content=f"停在 {fragment}")
                    for fragment in incomplete_fragments
                ],
            ],
        )
        # 决策 JSON 与 assistant 确认卡同样走默认消毒。
        await repo.raise_decision(
            task_id,
            {
                "id": "decision-default-1",
                "question": f"凭证 bearer {token}",
                "context": "停在 sk-",
                "status": "pending",
            },
        )
        await repo.set_confirmation(
            task_id,
            {"actor": "assistant", "items": [{"label": "目标", "value": f"Bearer {token}"}]},
        )

        messages, _ = await repo.list_messages(task_id, limit=50)
        assistant_rows = [m for m in messages if m.role == "assistant"]
        assistant_dump = json.dumps([m.to_dict() for m in assistant_rows], ensure_ascii=False)
        assert token not in assistant_dump
        assert TOKEN_PLACEHOLDER in assistant_dump
        assert "后面还有正文" in assistant_dump
        for fragment in ("sk-", "eyJhbGciOi", "Bearer abc123", "BEGIN RSA"):
            assert fragment not in assistant_dump, fragment

        stored_task = await repo.get(task_id)
        nested_dump = json.dumps(stored_task.decisions, ensure_ascii=False)
        nested_dump += json.dumps(stored_task.confirmation, ensure_ascii=False)
        assert token not in nested_dump
        assert "sk-" not in nested_dump
        assert "Bearer abc123" not in nested_dump

        # 对照：同一批写入的 user 消息原文完全不变（含完整字面量与 bearer 令牌）。
        user_rows = [m for m in messages if m.role == "user"]
        assert user_rows[-1].content == user_text
    finally:
        await engine.dispose()


async def test_task_repository_without_injected_source_keeps_complete_literal(
    settings: Settings, db_schema: None
) -> None:
    """无注入时完整配置字面量仍按既有约定留在库里，只有投影层打码。"""
    engine, factory = _bare_session_factory(settings)
    try:
        repo = TaskRepository(factory)
        task_id = uuid.uuid4()
        await repo.create(
            task_id=task_id,
            description="完整字面量留存",
            priority=0,
            project_id=None,
            agent_id=None,
        )
        content = f"完整字面量 {LITERAL} 仍留在库里"
        await repo.add_messages(task_id, [MessageDraft(role="assistant", content=content)])

        messages, _ = await repo.list_messages(task_id, limit=50)
        assistant_rows = [m for m in messages if m.role == "assistant"]
        assert assistant_rows[-1].content == content
    finally:
        await engine.dispose()


async def test_task_repository_injected_source_still_strips_incomplete_literal_prefix(
    settings: Settings, db_schema: None
) -> None:
    """有注入时未完成字面量前缀仍被去掉（既有 Container 回归不削弱）。"""
    literal_settings = settings.model_copy(update={"redaction_literals": LITERAL})
    engine, factory = _bare_session_factory(literal_settings)
    try:
        repo = TaskRepository(factory)
        repo.set_assistant_sanitizer_source(literal_settings)
        task_id = uuid.uuid4()
        await repo.create(
            task_id=task_id,
            description="注入前缀",
            priority=0,
            project_id=None,
            agent_id=None,
        )
        await repo.add_messages(
            task_id,
            [
                MessageDraft(role="assistant", content=f"好的，口令是 {INCOMPLETE_PREFIX}"),
                MessageDraft(role="assistant", content=f"完整 {LITERAL} 留库"),
            ],
        )

        messages, _ = await repo.list_messages(task_id, limit=50)
        assistant_rows = [m for m in messages if m.role == "assistant"]
        assert INCOMPLETE_PREFIX not in assistant_rows[0].content
        assert INCOMPLETE_FRAGMENT not in assistant_rows[0].content
        assert "好的，口令是" in assistant_rows[0].content
        # 完整字面量不走落库 redact，仍保持原文（由投影层统一打码）。
        assert assistant_rows[1].content == f"完整 {LITERAL} 留库"
    finally:
        await engine.dispose()


async def test_group_repository_without_injected_source_sanitizes_bot_messages(
    settings: Settings, db_schema: None
) -> None:
    """`GroupRepository(session_factory)` 不注入来源：bot/assistant 默认消毒，user 不动。"""
    from flux.core.group.repository import GroupMessageDraft, GroupRepository

    engine, factory = _bare_session_factory(settings)
    try:
        repo = GroupRepository(factory)  # 刻意不调用 set_assistant_sanitizer_source
        group = await repo.create(name="默认消毒群")
        token = INLINE_BEARER_TOKEN
        user_text = f"用户原文 bearer {token} 与 {LITERAL}"

        await repo.add_messages(
            group.id,
            [
                GroupMessageDraft(role="user", content=user_text, author_name="我"),
                GroupMessageDraft(
                    role="bot",
                    content=f"回复 bearer {token}，后面还有正文。",
                    author_name="bot",
                ),
                GroupMessageDraft(role="assistant", content="停在 sk-", author_name="bot2"),
                GroupMessageDraft(role="bot", content=f"完整 {LITERAL} 留库", author_name="bot3"),
            ],
        )
        rows, _ = await repo.list_messages(group.id)
        bot_dump = json.dumps([rows[1].to_dict(), rows[2].to_dict()], ensure_ascii=False)
        assert token not in bot_dump
        assert TOKEN_PLACEHOLDER in bot_dump
        assert "sk-" not in bot_dump
        assert "后面还有正文" in bot_dump
        # 完整字面量按既有约定留在库里。
        assert rows[3].content == f"完整 {LITERAL} 留库"
        # 对照：user 群消息原文完全不变。
        assert rows[0].content == user_text

        # 个人笔记同样是 bot 发言副本：无注入时也要默认消毒。
        task_id = uuid.uuid4()
        await TaskRepository(factory).create(
            task_id=task_id,
            description="笔记任务",
            priority=0,
            project_id=None,
            agent_id=None,
        )
        state = await repo.record_member_turn(
            group.id, task_id, seq=1, note=f"笔记 bearer {token}，结束"
        )
        assert token not in state.memory
        assert TOKEN_PLACEHOLDER in state.memory
    finally:
        await engine.dispose()


# --- 第十一批：PR #46 新增路径（assistant / project_assistant）打码 ---

ASSISTANT_PREFIX = LITERAL[:11]  # CUSTOM_LITE
ASSISTANT_FRAGMENT = LITERAL[8:]  # ITERAL_SMOKE_XYZ


def _create_api_task(
    client: TestClient, *, description: str = "主助理", origin: str | None = None
) -> dict:
    body: dict[str, object] = {"description": description, "start": False}
    if origin is not None:
        body["origin"] = origin
    response = client.post("/api/v1/tasks", json=body)
    assert response.status_code == 200, response.text
    return response.json()["data"]


def _streaming_respond(chunks: list[str]) -> object:
    """构造一个按给定片段回调 on_delta 的假 respond。"""
    from flux.core.task_engine.assistant import AssistantTurn, TaskAssistant

    reply = "".join(chunks)

    async def fake_respond(self: TaskAssistant, *, on_delta: object = None, **_kwargs: object):
        assert callable(on_delta)
        for chunk in chunks:
            await on_delta(chunk)  # type: ignore[misc]
        return AssistantTurn(reply=reply, provider="fake", model="fake-model")

    return fake_respond


def _delta_texts(events: list[dict[str, object]]) -> list[str]:
    return [
        str(event["data"].get("text") or "")  # type: ignore[union-attr]
        for event in events
        if event["type"] == "assistant_delta"
    ]


def test_assistant_origin_delta_redacts_literal_split_across_frames(
    literal_settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """主助理（origin=assistant）的流式增量必须跨帧打码，不能单帧各自通过。"""
    from flux.core.task_engine.assistant import TaskAssistant

    chunks = ["好的，口令是 ", ASSISTANT_PREFIX, LITERAL[11:], "，请妥善保存。"]
    monkeypatch.setattr(TaskAssistant, "respond", _streaming_respond(chunks))

    app = create_app(literal_settings)
    with TestClient(app) as client:
        container: Container = client.app.state.container  # type: ignore[attr-defined]
        task = _create_api_task(client, origin="assistant")
        response = client.post(f"/api/v1/tasks/{task['id']}/messages", json={"content": "你好"})
        assert response.status_code == 200, response.text
        events = [event.to_dict() for event in container.task_stream.poll(task["id"])]

    deltas = _delta_texts(events)
    joined = "".join(deltas)
    for frame in deltas:
        assert LITERAL not in frame
        assert ASSISTANT_PREFIX not in frame
        assert ASSISTANT_FRAGMENT not in frame
    assert LITERAL not in joined
    assert ASSISTANT_PREFIX not in joined
    assert ASSISTANT_FRAGMENT not in joined
    assert PLACEHOLDER in joined
    assert "好的，口令是" in joined
    # 最终投影（SSE + HTTP 响应）同样整体打码。
    for payload in (
        json.dumps(events, ensure_ascii=False),
        json.dumps(response.json(), ensure_ascii=False),
    ):
        assert LITERAL not in payload
        assert ASSISTANT_FRAGMENT not in payload
        assert PLACEHOLDER in payload


def test_project_assistant_delta_redacts_literal_split_across_frames(
    literal_settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """项目助理的流式增量同样走跨帧打码器（该路径两种 origin 都要覆盖）。"""
    from flux.core.task_engine.assistant import TaskAssistant

    chunks = ["汇总：口令是 ", ASSISTANT_PREFIX, LITERAL[11:], "，仅你可见。"]
    monkeypatch.setattr(TaskAssistant, "respond", _streaming_respond(chunks))

    app = create_app(literal_settings)
    with TestClient(app) as client:
        container: Container = client.app.state.container  # type: ignore[attr-defined]
        created = client.post(
            "/api/v1/assistants",
            json={"name": "项目A", "source_task_ids": [], "confirmed": True},
        )
        assert created.status_code == 200, created.text
        conversation_id = created.json()["data"]["conversation_task_id"]
        response = client.post(
            f"/api/v1/tasks/{conversation_id}/messages", json={"content": "进度怎么样？"}
        )
        assert response.status_code == 200, response.text
        events = [event.to_dict() for event in container.task_stream.poll(conversation_id)]

    deltas = _delta_texts(events)
    joined = "".join(deltas)
    for frame in deltas:
        assert LITERAL not in frame
        assert ASSISTANT_PREFIX not in frame
        assert ASSISTANT_FRAGMENT not in frame
    assert LITERAL not in joined
    assert ASSISTANT_FRAGMENT not in joined
    for payload in (
        json.dumps(events, ensure_ascii=False),
        json.dumps(response.json(), ensure_ascii=False),
    ):
        assert LITERAL not in payload
        assert ASSISTANT_FRAGMENT not in payload
        assert PLACEHOLDER in payload


def test_assistant_origin_error_event_redacts_before_truncation(
    literal_settings: Settings, db_schema: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """主助理错误事件先打码再截断：字面量跨 500 字边界也不留半截。"""
    from flux.core.task_engine.assistant import TaskAssistant

    # 让完整字面量跨过 500 字截断点：先截后打码会漏出后半段残片。
    error_text = "P" * (500 - len(ASSISTANT_FRAGMENT)) + LITERAL + "TAIL"

    async def boom(self: TaskAssistant, **_kwargs: object) -> None:
        raise RuntimeError(error_text)

    monkeypatch.setattr(TaskAssistant, "respond", boom)
    app = create_app(literal_settings)
    with TestClient(app, raise_server_exceptions=False) as client:
        container: Container = client.app.state.container  # type: ignore[attr-defined]
        task = _create_api_task(client, origin="assistant")
        response = client.post(f"/api/v1/tasks/{task['id']}/messages", json={"content": "你好"})
        assert response.status_code == 500
        events = [event.to_dict() for event in container.task_stream.poll(task["id"])]

    error = next(event for event in events if event["type"] == "assistant_error")
    text = str(error["data"]["error"])  # type: ignore[index]
    assert len(text) <= 500
    assert LITERAL not in text
    assert ASSISTANT_FRAGMENT not in text
    assert LITERAL[:8] not in text


def test_subtask_payload_redacts_title_and_result_before_truncation(
    literal_settings: Settings,
) -> None:
    """标题 / 结果先打码再截断：跨 120 / 2000 字边界都不留密钥残片。"""
    from flux.core.task_engine.subtask_dispatcher import subtask_payload

    description = "修复" + "P" * (120 - len(ASSISTANT_FRAGMENT) - 2) + LITERAL + "TAIL"
    task = SimpleNamespace(
        id=uuid.uuid4(),
        parent_task_id=None,
        status=TaskStatus.CANCELLED.value,
        agent_id=None,
        model=None,
        api_key_id=None,
        bot_name=None,
        description=description,
    )
    payload = subtask_payload(
        task,
        source=literal_settings,
        result="结果 " + "Q" * (2000 - 8 - 3) + LITERAL + "TAIL",
    )
    assert payload["title"].startswith("修复")
    assert LITERAL not in payload["title"]
    assert ASSISTANT_FRAGMENT not in payload["title"]
    assert LITERAL not in payload["result"]
    assert ASSISTANT_FRAGMENT not in payload["result"]
    # 打码后再截断，占位符本身可能被截掉一截，但已不再是密钥。
    assert "[REDACTE" in payload["result"]


def test_subtask_title_redacted_on_messages_subtasks_and_start_exits(
    literal_settings: Settings, db_schema: None
) -> None:
    """POST /messages、GET /subtasks、POST /start 三个出口的 title 都不得带明文。"""
    app = create_app(literal_settings)
    with TestClient(app) as client:
        container: Container = client.app.state.container  # type: ignore[attr-defined]

        async def _noop_start(task: object, *args: object, **kwargs: object) -> None:
            return None

        container.task_run_service.start = _noop_start  # type: ignore[method-assign]

        # POST /messages：需求里的字面量跨过 bot_name 的 40 字截断点。
        task = _create_api_task(client, origin="assistant")
        requirement = "修复" + "P" * 30 + LITERAL + "TAIL"
        response = client.post(
            f"/api/v1/tasks/{task['id']}/messages", json={"content": requirement}
        )
        assert response.status_code == 200, response.text
        body = response.json()
        subtask = body["data"]["subtask"]
        child_id = subtask["subtask_id"]
        assert LITERAL not in subtask["title"]
        assert ASSISTANT_FRAGMENT not in subtask["title"]
        assert LITERAL not in json.dumps(body, ensure_ascii=False)
        # 先打码再截断：40 字边界落在占位符中间，留下的是占位符前缀而非密钥。
        assert "[REDACTE" in subtask["title"]

        # GET /subtasks 是另一个独立出口。
        listed = client.get(f"/api/v1/tasks/{task['id']}/subtasks")
        assert listed.status_code == 200, listed.text
        assert LITERAL not in json.dumps(listed.json(), ensure_ascii=False)
        assert ASSISTANT_FRAGMENT not in json.dumps(listed.json(), ensure_ascii=False)

        # 落库的 bot_name 也是先打码再截断（审查要求写入前打码）。
        stored = asyncio.run(container.task_repo.get(uuid.UUID(child_id)))
        assert stored.bot_name is not None
        assert LITERAL not in stored.bot_name
        assert ASSISTANT_FRAGMENT not in stored.bot_name

        # POST /start（旧客户端路径）同样派子任务并下发 title。
        start_task = _create_api_task(
            client,
            description="修复" + "P" * 100 + LITERAL + "TAIL",
            origin="assistant",
        )
        started = client.post(f"/api/v1/tasks/{start_task['id']}/start", json={})
        assert started.status_code == 200, started.text
        started_subtask = started.json()["data"]["subtask"]
        assert LITERAL not in started_subtask["title"]
        assert ASSISTANT_FRAGMENT not in started_subtask["title"]
        assert LITERAL not in json.dumps(started.json(), ensure_ascii=False)


def _add_raw_message(client: TestClient, task_id: str, role: str, content: str) -> None:
    container: Container = client.app.state.container  # type: ignore[attr-defined]

    async def _run() -> None:
        await container.task_repo.add_messages(
            uuid.UUID(task_id), [MessageDraft(role=role, content=content)]
        )

    asyncio.run(_run())


def test_progress_excerpt_and_title_redact_before_truncation(
    literal_settings: Settings, db_schema: None
) -> None:
    """进度摘录先打码再折空白/截断；标题同样先打码再截断。"""
    app = create_app(literal_settings)
    with TestClient(app) as client:
        # 标题：字面量跨过标题的 60 字截断点。
        source = _create_api_task(client, description="标题" + "P" * 54 + LITERAL + "TAIL")
        # 摘录：字面量跨过摘录的 80 字截断点。
        _add_raw_message(client, source["id"], "user", "P" * 72 + LITERAL + "TAIL")
        created = client.post(
            "/api/v1/assistants",
            json={"name": "项目A", "source_task_ids": [source["id"]], "confirmed": True},
        )
        assert created.status_code == 200, created.text
        assistant_id = created.json()["data"]["id"]

        progress = client.get(f"/api/v1/assistants/{assistant_id}/progress")
        assert progress.status_code == 200, progress.text
        item = next(
            row
            for row in progress.json()["data"]["conversations"]
            if row["task_id"] == source["id"]
        )

    assert item["title"].startswith("标题")
    assert LITERAL not in item["title"]
    assert ASSISTANT_FRAGMENT not in item["title"]
    assert item["last_message"].startswith("P")
    assert LITERAL not in item["last_message"]
    assert ASSISTANT_FRAGMENT not in item["last_message"]


def test_suggestions_titles_redact_before_truncation(
    literal_settings: Settings, db_schema: None
) -> None:
    """项目助理建议里的对话标题同样是投影：先打码再截断到 40 字。"""
    app = create_app(literal_settings)
    with TestClient(app) as client:
        task = _create_api_task(client, description="P" * 32 + LITERAL + "TAIL")
        response = client.get("/api/v1/assistants/suggestions")
        assert response.status_code == 200, response.text
        body = json.dumps(response.json(), ensure_ascii=False)

    assert task["id"]
    assert LITERAL not in body
    assert ASSISTANT_FRAGMENT not in body
    # 先打码再截到 40 字：40 字边界落在占位符里是预期结果。
    assert "[REDACTE" in body


def test_project_assistant_context_and_fork_summary_redact_before_truncate(
    literal_settings: Settings, db_schema: None
) -> None:
    """只读上下文 / 副本摘要都先打码再折空白与截断，跨边界不留残片。"""
    from flux.core.task_engine.assistant import AssistantTurn

    app = create_app(literal_settings)
    with TestClient(app) as client:
        container: Container = client.app.state.container  # type: ignore[attr-defined]
        source = _create_api_task(client, description="标题" + "P" * 54 + LITERAL + "TAIL")
        # 一条含完整字面量（用于确认占位符出现），一条跨 600 / 400 字截断点。
        _add_raw_message(client, source["id"], "user", "口令 " + LITERAL)
        _add_raw_message(
            client,
            source["id"],
            "user",
            "P" * (600 - len(ASSISTANT_FRAGMENT)) + LITERAL + "TAIL",
        )

        captured: dict[str, object] = {}

        async def fake_respond(**kwargs: object) -> AssistantTurn:
            captured.update(kwargs)
            return AssistantTurn(reply="收到。", provider="fake", model="fake")

        container.assistant.respond = fake_respond  # type: ignore[method-assign]
        created = client.post(
            "/api/v1/assistants",
            json={"name": "项目A", "source_task_ids": [source["id"]], "confirmed": True},
        )
        assert created.status_code == 200, created.text
        conversation_id = created.json()["data"]["conversation_task_id"]
        sent = client.post(
            f"/api/v1/tasks/{conversation_id}/messages", json={"content": "进度怎么样？"}
        )
        assert sent.status_code == 200, sent.text

        context = str(captured["context"])
        assert LITERAL not in context
        assert ASSISTANT_FRAGMENT not in context
        assert PLACEHOLDER in context
        assert "标题" in context

        fork = client.post(
            f"/api/v1/assistants/{created.json()['data']['id']}/fork",
            json={"source_task_id": source["id"], "name": "副本", "confirmed": True},
        )
        assert fork.status_code == 200, fork.text
        fork_id = fork.json()["data"]["task"]["id"]
        rows, _ = asyncio.run(container.task_repo.list_messages(uuid.UUID(fork_id)))
        summary = next(message.content for message in rows if message.kind == "summary")

    assert LITERAL not in summary
    assert ASSISTANT_FRAGMENT not in summary
    assert PLACEHOLDER in summary


def test_project_assistant_continue_user_messages_redact_literal(
    literal_settings: Settings, db_schema: None
) -> None:
    """「接着干」推送的两处用户消息必须走消息投影，不能 to_dict() 原样带明文。"""
    app = create_app(literal_settings)
    with TestClient(app) as client:
        container: Container = client.app.state.container  # type: ignore[attr-defined]
        source = _create_api_task(client)
        # 目标对话必须是已结束的一轮，「接着干」才允许续跑（pending 会被当成进行中）。
        asyncio.run(container.task_repo.set_status(uuid.UUID(source["id"]), TaskStatus.COMPLETED))
        created = client.post(
            "/api/v1/assistants",
            json={"name": "项目A", "source_task_ids": [source["id"]], "confirmed": True},
        )
        assert created.status_code == 200, created.text
        assistant_id = created.json()["data"]["id"]

        async def fake_start(task: object, *args: object, **kwargs: object) -> object:
            updated = await container.task_repo.set_status(  # type: ignore[attr-defined]
                task.id,
                TaskStatus.RUNNING,  # type: ignore[attr-defined]
            )
            return SimpleNamespace(task=updated, run={"run_id": "fake"})

        container.task_run_service.start = fake_start  # type: ignore[method-assign]
        response = client.post(
            f"/api/v1/assistants/{assistant_id}/continue",
            json={
                "source_task_id": source["id"],
                "content": "接着干 " + LITERAL,
                "confirmed": True,
            },
        )
        assert response.status_code == 200, response.text
        events = [event.to_dict() for event in container.task_stream.poll(source["id"])]

    user_events = [event for event in events if event["type"] == "user_message"]
    assert user_events
    streamed = json.dumps(user_events, ensure_ascii=False)
    assert LITERAL not in streamed
    assert PLACEHOLDER in streamed
    body = json.dumps(response.json(), ensure_ascii=False)
    assert LITERAL not in body
    assert PLACEHOLDER in body
