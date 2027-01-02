"""上下文修复 + Agent Memory（结构化笔记 / 主题化 Wiki / Grounded Dreaming）回归测试。"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from flux.config import Settings
from flux.container import Container
from flux.core.mcp.auth import AgentIdentity
from flux.core.mcp.context_packager import package_context
from flux.core.mcp.server import McpServer
from flux.core.memory.dreaming import DreamingService, DreamPolicy
from flux.core.memory.notes import MAX_INDEX_CHARS, MAX_INDEX_LINES
from flux.enums import (
    BrainSection,
    Capability,
    DshRunStatus,
    MemoryNoteKind,
    MemoryNoteStatus,
    StepKind,
    StepStatus,
)

from .conftest import issue_token


@pytest.fixture()
async def mem_container(
    settings: Settings, db_schema: None, tmp_path: Path
) -> AsyncIterator[Container]:
    settings.workspace_root = str(tmp_path)
    container = Container(settings)
    try:
        yield container
    finally:
        await container.dispose()


def _rpc(client: TestClient, token: str, method: str, params: dict | None = None):
    body: dict = {"jsonrpc": "2.0", "id": 1, "method": method}
    if params is not None:
        body["params"] = params
    return client.post("/mcp", json=body, headers={"Authorization": f"Bearer {token}"})


def _call(client: TestClient, token: str, name: str, arguments: dict) -> dict:
    response = _rpc(client, token, "tools/call", {"name": name, "arguments": arguments})
    assert response.status_code == 200, response.text
    return response.json()["result"]


def _payload(result: dict) -> dict:
    assert result["isError"] is False, result["content"][0]["text"]
    return json.loads(result["content"][0]["text"])


async def test_mcp_skips_self_ingestion_for_readonly_context_tools(
    mem_container: Container,
) -> None:
    """只读上下文/记忆工具成功返回不再写回 context_steps 造成自指放大。"""
    agent_id = str(uuid.uuid4())
    run_id = uuid.uuid4().hex
    await mem_container.run_repo.create(
        run_id=run_id,
        session_id="sess",
        instruction="test",
        status=DshRunStatus.RUNNING,
        agent_id=agent_id,
    )
    identity = AgentIdentity(
        agent_id=agent_id,
        token_id="t",
        scopes=frozenset({Capability.FILE_READ}),
        run_id=run_id,
    )
    server = McpServer(mem_container)

    for tool_name in ("flux_context", "memory.recall"):
        resp = await server.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": tool_name, "arguments": {}},
            },
            identity,
        )
        assert resp["result"]["isError"] is False

    steps = await mem_container.context_steps.list_by_run(run_id)
    assert steps == []


async def test_context_search_finds_task_steps_and_blocks_foreign_tasks(
    mem_container: Container,
) -> None:
    """context.search 支持同任务跨 Agent 反向索引检索，同时拒绝跨任务越权与密钥路径。"""
    project = await mem_container.brain.create_project(name="检索项目", repository="/srv/search")
    agent_a, agent_b, agent_c = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    task = await mem_container.task_repo.create(
        task_id=uuid.uuid4(),
        description="任务 1",
        priority=1,
        project_id=project.id,
        agent_id=uuid.UUID(agent_b),
    )
    other_task = await mem_container.task_repo.create(
        task_id=uuid.uuid4(),
        description="任务 2",
        priority=1,
        project_id=project.id,
        agent_id=uuid.UUID(agent_c),
    )
    run_a, run_b, run_c = uuid.uuid4().hex, uuid.uuid4().hex, uuid.uuid4().hex
    await mem_container.run_repo.create(
        run_id=run_a,
        session_id="sa",
        instruction="a",
        status=DshRunStatus.COMPLETED,
        agent_id=agent_a,
        task_id=task.id,
    )
    await mem_container.run_repo.create(
        run_id=run_b,
        session_id="sb",
        instruction="b",
        status=DshRunStatus.RUNNING,
        agent_id=agent_b,
        task_id=task.id,
    )
    await mem_container.run_repo.create(
        run_id=run_c,
        session_id="sc",
        instruction="c",
        status=DshRunStatus.RUNNING,
        agent_id=agent_c,
        task_id=other_task.id,
    )

    ok_step = await mem_container.context_ingestor.ingest(
        run_id=run_a,
        kind=StepKind.COMMAND,
        status=StepStatus.FAIL,
        target_ref="pytest tests/test_login.py",
        exit_code=1,
        text="AssertionError: token mismatch in auth.py",
    )
    assert ok_step is not None

    server = McpServer(mem_container)
    id_b = AgentIdentity(
        agent_id=agent_b,
        token_id="tb",
        scopes=frozenset({Capability.FILE_READ}),
        run_id=run_b,
        context_scope=f"run:{run_b}",
    )
    id_c = AgentIdentity(
        agent_id=agent_c,
        token_id="tc",
        scopes=frozenset({Capability.FILE_READ}),
        run_id=run_c,
        context_scope=f"run:{run_c}",
    )

    search_resp = await server.handle(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "context.search",
                "arguments": {"token": "AssertionError", "kind": "error", "run_id": run_a},
            },
        },
        id_b,
    )
    assert search_resp["result"]["isError"] is False
    data = json.loads(search_resp["result"]["content"][0]["text"])
    assert data["count"] == 1 and data["steps"][0]["step_id"] == ok_step.id

    foreign_resp = await server.handle(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "context.search",
                "arguments": {"token": "AssertionError", "run_id": run_a},
            },
        },
        id_c,
    )
    assert foreign_resp["result"]["isError"] is True


async def test_memory_remember_rate_limit_and_punctuation_dedup(mem_container: Container) -> None:
    """memory.remember 对标点归一化去重，并按 run_id 限制每轮最多 3 条。"""
    agent_id = str(uuid.uuid4())
    run_id = uuid.uuid4().hex
    await mem_container.run_repo.create(
        run_id=run_id,
        session_id="s",
        instruction="i",
        status=DshRunStatus.RUNNING,
        agent_id=agent_id,
    )
    identity = AgentIdentity(
        agent_id=agent_id, token_id="t", scopes=frozenset({Capability.FILE_READ}), run_id=run_id
    )
    server = McpServer(mem_container)

    async def remember(text: str) -> dict:
        resp = await server.handle(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "memory.remember", "arguments": {"content": text}},
            },
            identity,
        )
        assert resp["result"]["isError"] is False
        return json.loads(resp["result"]["content"][0]["text"])

    first = await remember("默认使用中文回复。")
    assert first["saved"] is True
    dup = await remember("默认使用中文回复")
    assert dup["saved"] is False and dup["duplicate"] is True

    assert (await remember("代码注释保持简洁"))["saved"] is True
    assert (await remember("优先用 pytest 跑单测"))["saved"] is True
    fourth = await remember("不要自动提交 git push")
    assert fourth["saved"] is False and fourth["rate_limited"] is True


async def test_brain_agent_notes_are_demoted_to_p1_warm_zone(mem_container: Container) -> None:
    """AGENT_NOTES 流水账移出 P0，落入 P1/WARM 可压缩区，预算吃紧时不再撑爆 P0。"""
    project = await mem_container.brain.create_project(name="P1测试", repository="/srv/p1")
    await mem_container.brain.write(
        project.id, section=BrainSection.CODING_RULES, content="必须先跑 pytest"
    )
    await mem_container.brain.write(
        project.id, section=BrainSection.AGENT_NOTES, content="Apply 落盘：改动 3 个文件"
    )

    pack = await package_context(mem_container, project_id=str(project.id))
    by_kind = {entry["kind"]: entry for entry in pack["entries"]}
    assert by_kind["brain"]["zone"] == "P0"
    assert "Apply 落盘" not in pack["content"].split("项目沉淀笔记")[0]
    assert by_kind["brain_notes"]["zone"] == "P1"
    assert by_kind["brain_notes"]["tier"] == "warm"


async def test_structured_notes_wiki_index_and_packager_injection(
    mem_container: Container, tmp_path: Path
) -> None:
    """记录 working_pattern 与 pitfall，生成硬预算索引与专题 Wiki 并注入 packager。"""
    target_file = tmp_path / "backend" / "auth.py"
    target_file.parent.mkdir(parents=True, exist_ok=True)
    target_file.write_text("def verify():\n    return True\n", encoding="utf-8")

    project = await mem_container.brain.create_project(name="Wiki项目", repository=str(tmp_path))

    n1, merged1 = await mem_container.memory_wiki.record_note(
        project_id=project.id,
        topic="auth",
        kind=MemoryNoteKind.WORKING_PATTERN,
        title="OAuth 回调必须绑定 state nonce",
        content="通过 HMAC state 绑定浏览器会话，实测三端回归全绿。",
        evidence_refs=[{"type": "run", "id": "run-101"}],
        anchor_paths=["backend/auth.py"],
        verified=True,
        promoted=True,
    )
    assert merged1 is False and n1.status == MemoryNoteStatus.VERIFIED.value
    assert len(n1.anchors) == 1 and n1.anchors[0]["path"] == "backend/auth.py"

    n2, _ = await mem_container.memory_wiki.record_note(
        project_id=project.id,
        topic="auth",
        kind=MemoryNoteKind.PITFALL,
        title="不要把 refresh_token 存 localStorage",
        content="XSS 风险，必须走 HttpOnly Cookie。",
        verified=True,
    )
    assert n2.status == MemoryNoteStatus.CANDIDATE.value

    index = await mem_container.memory_wiki.render_index(project.id)
    assert len(index["content"]) <= MAX_INDEX_CHARS
    assert len(index["content"].splitlines()) <= MAX_INDEX_LINES
    assert "OAuth 回调必须绑定 state nonce" in index["content"]
    assert "`auth`" in index["content"]

    page = await mem_container.memory_wiki.render_topic_page(project.id, "auth")
    assert page["count"] == 2
    assert "已验证有效路径" in page["content"]
    assert "踩坑与已排除方案" in page["content"]
    assert (await mem_container.memory_notes.get(n1.id)).fetch_count == 1

    pack = await package_context(mem_container, project_id=str(project.id))
    assert any(entry["kind"] == "memory_index" for entry in pack["entries"])
    assert "项目记忆索引" in pack["content"]


async def test_grounded_dreaming_stale_merge_promote_archive_and_semantic_guard(
    mem_container: Container, tmp_path: Path
) -> None:
    """四阶段 Dreaming：文件锚点标脏、证据晋级、重复合并、高频晋升、归档与语义保护。"""
    src = tmp_path / "app.py"
    src.write_text("v = 1\n", encoding="utf-8")
    project = await mem_container.brain.create_project(name="Dream项目", repository=str(tmp_path))

    anchored, _ = await mem_container.memory_wiki.record_note(
        project_id=project.id,
        topic="core",
        kind=MemoryNoteKind.ARCHITECTURE,
        title="app.py 入口约定",
        content="v=1 是默认入口版本。",
        evidence_refs=[{"type": "batch", "id": "b-1"}],
        anchor_paths=["app.py"],
        verified=True,
        promoted=True,
    )

    hot_note, _ = await mem_container.memory_wiki.record_note(
        project_id=project.id,
        topic="build",
        kind=MemoryNoteKind.WORKING_PATTERN,
        title="SQLite 测试必须用独立临时库",
        content="每个用例独立 sqlite 文件并显式 dispose 引擎，避免 WAL 锁冲突。",
        evidence_refs=[{"type": "batch", "id": "b-2"}],
        verified=False,
    )
    await mem_container.memory_notes.bump_usage([hot_note.id], field="fetch_count")
    await mem_container.memory_notes.bump_usage([hot_note.id], field="fetch_count")

    dup_a = await mem_container.memory_notes.create(
        project_id=project.id,
        topic="build",
        kind=MemoryNoteKind.PITFALL,
        title="重复坑 A",
        content="Windows 下路径分隔符要统一转 POSIX。",
        status=MemoryNoteStatus.VERIFIED,
        evidence_refs=[{"type": "run", "id": "r1"}],
    )
    dup_b = await mem_container.memory_notes.create(
        project_id=project.id,
        topic="build",
        kind=MemoryNoteKind.PITFALL,
        title="重复坑 B",
        content="Windows 下路径分隔符要统一转 POSIX",
        status=MemoryNoteStatus.CANDIDATE,
        evidence_refs=[{"type": "run", "id": "r2"}],
    )

    old_stale = await mem_container.memory_notes.create(
        project_id=project.id,
        topic="legacy",
        kind=MemoryNoteKind.CONVENTION,
        title="远古约定",
        content="已废弃的旧目录布局。",
        status=MemoryNoteStatus.STALE,
    )
    async with mem_container.session_factory() as session:
        row = await session.get(type(old_stale), old_stale.id)
        assert row is not None
        row.updated_at = datetime.now(timezone.utc) - timedelta(days=40)
        await session.commit()

    src.write_text("v = 2\n", encoding="utf-8")

    report = await mem_container.memory_dreamer.dream(project.id, use_llm=False)
    assert report.staled_count == 1
    assert report.verified_count == 1
    assert report.merged_count == 1
    assert report.promoted_count == 1
    assert report.archived_count == 1

    assert (
        await mem_container.memory_notes.get(anchored.id)
    ).status == MemoryNoteStatus.STALE.value
    assert (await mem_container.memory_notes.get(anchored.id)).promoted is False
    assert (
        await mem_container.memory_notes.get(hot_note.id)
    ).status == MemoryNoteStatus.VERIFIED.value
    assert (await mem_container.memory_notes.get(hot_note.id)).promoted is True
    assert (
        await mem_container.memory_notes.get(dup_b.id)
    ).status == MemoryNoteStatus.SUPERSEDED.value
    assert len((await mem_container.memory_notes.get(dup_a.id)).evidence_refs) == 2
    assert (
        await mem_container.memory_notes.get(old_stale.id)
    ).status == MemoryNoteStatus.ARCHIVED.value

    user_dec = await mem_container.memory_notes.create(
        project_id=project.id,
        topic="product",
        kind=MemoryNoteKind.DECISION,
        title="只支持深色与浅色双主题",
        content="用户明确裁定不引入第三套主题。",
        status=MemoryNoteStatus.VERIFIED,
        source="user",
    )
    agent_note = await mem_container.memory_notes.create(
        project_id=project.id,
        topic="product",
        kind=MemoryNoteKind.DECISION,
        title="建议支持三套主题",
        content="增加高对比度主题。",
        status=MemoryNoteStatus.CANDIDATE,
        source="agent",
    )

    class _FakeRouter:
        async def chat(self, _messages):
            return SimpleNamespace(
                content=json.dumps(
                    {
                        "supersede": [
                            {
                                "winner_id": str(agent_note.id),
                                "loser_id": str(user_dec.id),
                                "reason": "尝试覆盖用户决定",
                            }
                        ]
                    }
                )
            )

    dreamer = DreamingService(
        mem_container.memory_wiki,
        router=_FakeRouter(),
        workspace_root=tmp_path,
        policy=DreamPolicy(),
    )
    sem_report = await dreamer.dream(project.id, use_llm=True)
    assert sem_report.semantic_applied == 0
    assert (
        await mem_container.memory_notes.get(user_dec.id)
    ).status == MemoryNoteStatus.VERIFIED.value


def test_mcp_memory_note_wiki_and_dream_end_to_end(mcp_client: TestClient) -> None:
    """MCP 端到端链路：memory.note → memory.wiki（索引/专题/检索）→ memory.dream。"""
    project = mcp_client.post(
        "/api/v1/projects", json={"name": "MCP记忆测试", "repository": None}
    ).json()["data"]
    token = issue_token(mcp_client, scopes=[Capability.FILE_READ])

    created = _payload(
        _call(
            mcp_client,
            token,
            "memory.note",
            {
                "project_id": project["id"],
                "topic": "ci",
                "kind": "working_pattern",
                "title": "CI 全检走 verify.sh",
                "content": "运行 bash scripts/verify.sh 可一次验完 ruff/openapi/alembic/pytest。",
                "evidence_refs": [{"type": "commit", "id": "2851190e"}],
                "verified": True,
            },
        )
    )
    assert created["saved"] is True
    assert created["note"]["status"] == "verified"

    idx = _payload(_call(mcp_client, token, "memory.wiki", {"project_id": project["id"]}))
    assert idx["topic_count"] == 1 and idx["topics"][0]["topic"] == "ci"

    page = _payload(
        _call(mcp_client, token, "memory.wiki", {"project_id": project["id"], "topic": "ci"})
    )
    assert page["count"] == 1 and "verify.sh" in page["content"]

    hits = _payload(
        _call(mcp_client, token, "memory.wiki", {"project_id": project["id"], "query": "verify.sh"})
    )
    assert hits["count"] == 1

    dreamed = _payload(_call(mcp_client, token, "memory.dream", {"project_id": project["id"]}))
    assert dreamed["promoted_count"] == 1
