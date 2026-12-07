"""创作分区 CLI（flux creation）与 artifact.publish(file_path=...) 端到端用例。"""

from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path

import pytest

from flux.cli.main import main
from flux.config import Settings
from flux.container import Container
from flux.core.agent_runtime.manager import AgentSpec
from flux.enums import AgentRole, Capability, DshRunStatus


def _run_cli(
    settings: Settings, argv: list[str], capsys: pytest.CaptureFixture[str]
) -> tuple[int, dict]:
    code = main(argv, settings=settings)
    out = capsys.readouterr().out
    return code, json.loads(out)


def _seed_run_token(settings: Settings) -> tuple[str, str, uuid.UUID]:
    """创建任务、Run 与具备 FILE_WRITE 权限的 Agent 令牌。"""
    task_id = uuid.uuid4()
    run_id = uuid.uuid4().hex

    async def _seed() -> str:
        container = Container(settings)
        try:
            handle = await container.agents.create(
                AgentSpec(
                    name="creation-agent",
                    role=AgentRole.DEVELOPER,
                    permissions=frozenset({Capability.FILE_READ, Capability.FILE_WRITE}),
                )
            )
            await container.task_repo.create(
                task_id=task_id,
                description="做一个 3D 可交互网页",
                priority=100,
                project_id=None,
                agent_id=handle.id,
            )
            await container.run_repo.create(
                run_id=run_id,
                session_id="sess-creation-test",
                instruction="做一个 3D 可交互网页",
                status=DshRunStatus.RUNNING,
                agent_id=handle.id_str,
                task_id=task_id,
            )
            _, raw = await container.agent_tokens.issue(
                agent_id=handle.id_str,
                scopes=[Capability.FILE_READ, Capability.FILE_WRITE],
            )
            return raw
        finally:
            await container.dispose()

    return asyncio.run(_seed()), run_id, task_id


def test_creation_zones_and_route(settings: Settings, capsys: pytest.CaptureFixture[str]) -> None:
    code, payload = _run_cli(settings, ["creation", "zones"], capsys)
    assert code == 0
    assert payload["ok"] is True
    zone_types = [z["type"] for z in payload["data"]["zones"]]
    assert zone_types == ["page", "doc", "design"]

    code, page_route = _run_cli(
        settings, ["creation", "route", "帮我做一个 3D 可交互的太阳系网页"], capsys
    )
    assert code == 0
    assert page_route["data"]["intent"] == "page"
    assert page_route["data"]["artifact_type"] == "page"
    assert "artifact.publish" in page_route["data"]["tool_hint"]

    code, design_route = _run_cli(
        settings, ["creation", "route", "帮我画一张登录页视觉设计稿"], capsys
    )
    assert code == 0
    assert design_route["data"]["intent"] == "design"
    assert design_route["data"]["artifact_type"] is None

    code, doc_route = _run_cli(
        settings, ["creation", "route", "帮我整理一份接口说明文档"], capsys
    )
    assert code == 0
    assert doc_route["data"]["intent"] == "doc"


def test_creation_publish_from_local_and_workspace_file(
    settings: Settings, db_schema: None, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    ws_html = workspace / "solar-3d.html"
    ws_html.write_text(
        "<!doctype html><html><head><title>3D 太阳系</title></head>"
        "<body><canvas id='gl'></canvas></body></html>",
        encoding="utf-8",
    )
    (workspace / ".env").write_text("SECRET=123\n", encoding="utf-8")

    local_md = tmp_path / "report.md"
    local_md.write_text("# 架构说明\n\n这是文档正文。\n", encoding="utf-8")

    ws_settings = settings.model_copy(update={"workspace_root": str(workspace)})
    token, run_id, _ = _seed_run_token(ws_settings)

    # 1) 通过 --workspace-file 触发 artifact.publish(file_path=...)
    code, pub_page = _run_cli(
        ws_settings,
        [
            "creation",
            "publish",
            "--zone",
            "page",
            "--workspace-file",
            "solar-3d.html",
            "--description",
            "可拖拽旋转的 3D 太阳系演示",
            "--run-id",
            run_id,
            "--token",
            token,
        ],
        capsys,
    )
    assert code == 0
    assert pub_page["ok"] is True
    assert pub_page["data"]["zone"] == "page"
    assert pub_page["data"]["result"]["type"] == "page"
    assert pub_page["data"]["result"]["title"] == "3D 太阳系"

    # 2) 通过 --file 发布本地 Markdown 文档
    code, pub_doc = _run_cli(
        ws_settings,
        [
            "creation",
            "publish",
            "--zone",
            "doc",
            "--file",
            str(local_md),
            "--run-id",
            run_id,
            "--token",
            token,
        ],
        capsys,
    )
    assert code == 0
    assert pub_doc["data"]["result"]["type"] == "doc"
    assert pub_doc["data"]["result"]["title"] == "架构说明"

    # 3) 敏感路径（.env）必须被拦截
    code, blocked = _run_cli(
        ws_settings,
        [
            "creation",
            "publish",
            "--zone",
            "doc",
            "--workspace-file",
            ".env",
            "--run-id",
            run_id,
            "--token",
            token,
        ],
        capsys,
    )
    assert code == 1
    assert blocked["ok"] is False

    # 4) flux creation list 按分区查询
    code, listed = _run_cli(ws_settings, ["creation", "list", "--zone", "page"], capsys)
    assert code == 0
    assert listed["data"]["total"] == 1
    assert listed["data"]["counts"]["page"] == 1
    assert listed["data"]["artifacts"][0]["title"] == "3D 太阳系"
