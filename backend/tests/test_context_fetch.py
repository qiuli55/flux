"""Exercise the versioned evidence contract through the actual MCP HTTP endpoint."""

import json
import uuid

from flux.enums import Capability, StepKind, StepStatus
from flux.models.agent_run import AgentRun
from tests.conftest import create_agent

TEXT = "复核结果 · The quick brown fox\n" * 24


def _call(client, token, run_id, tool, args):
    headers = {"Authorization": f"Bearer {token}", "X-Flux-Run-Id": run_id}
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool, "arguments": args},
    }
    response = client.post("/mcp", json=request, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["result"]


def _data(result):
    assert not result["isError"], result["content"]
    return json.loads(result["content"][0]["text"])


def _seed(client):
    c = client.app.state.container
    agent = create_agent(client, name="context-fixture", permissions=[Capability.FILE_READ])
    task = client.post(
        "/api/v1/tasks",
        json={
            "description": "Check the versioned reference",
            "start": False,
        },
    ).json()["data"]["id"]
    other = client.post(
        "/api/v1/tasks",
        json={
            "description": "Separate task",
            "start": False,
        },
    ).json()["data"]["id"]

    async def prepare():
        async with c.session_factory() as session, session.begin():
            session.add_all(
                [
                    AgentRun(
                        id="sample-run", task_id=uuid.UUID(task), agent_id=agent, status="running"
                    ),
                    AgentRun(
                        id="other-run", task_id=uuid.UUID(other), agent_id=agent, status="running"
                    ),
                ]
            )
        blob = await c.content_store.put(TEXT.encode())
        await c.context_steps.append(
            run_id="sample-run",
            turn_id="turn",
            kind=StepKind.COMMAND,
            status=StepStatus.OK,
            tool="terminal.execute",
            result_sha256=blob.sha256,
            result_bytes=blob.size_raw,
            target_ref="check.py",
        )
        _, raw = await c.agent_tokens.issue(
            agent_id=agent,
            scopes=[Capability.FILE_READ],
            label="flux-context:run:sample-run",
        )
        _, unscoped = await c.agent_tokens.issue(agent_id=agent, scopes=[Capability.FILE_READ])
        return raw, unscoped

    raw, unscoped = client.portal.call(prepare)
    return task, other, raw, unscoped


def test_fetch_returns_source_and_paginates(mcp_client):
    task, _, raw, _ = _seed(mcp_client)
    result = _data(_call(mcp_client, raw, "sample-run", "context.get", {}))
    assert result["task_id"] == task
    ref = next(ref for ref in result["refs"] if ref.startswith("step:"))
    boot = _data(_call(mcp_client, raw, "sample-run", "context.boot", {}))
    assert boot["context"]["refs"] == result["refs"]
    steps = _data(_call(mcp_client, raw, "sample-run", "context.steps", {}))
    assert any(step["ref"] == ref for step in steps["steps"])

    cursor = 0
    fragments = []
    while cursor is not None:
        page = _data(
            _call(
                mcp_client,
                raw,
                "sample-run",
                "context.fetch",
                {"ref": ref, "range": [cursor, len(TEXT)], "budget": 60},
            )
        )
        assert page["ref"] == ref
        assert page["source"]["type"] == "step"
        fragments.append(page["content"])
        cursor = page["next_offset"]
    assert "".join(fragments) == TEXT


def test_scope_rejects_unbound_and_foreign_run_even_with_same_agent(mcp_client):
    _, other, raw, unscoped = _seed(mcp_client)
    for token, run, params in (
        (unscoped, "sample-run", {}),
        (raw, "other-run", {}),
        (raw, "sample-run", {"task_id": other}),
    ):
        denied = _call(mcp_client, token, run, "context.get", params)
        assert denied["isError"] and "permission_denied" in denied["content"][0]["text"]
    stale = _call(mcp_client, raw, "sample-run", "context.fetch", {"ref": "step:1:stale"})
    assert stale["isError"] and "not_found" in stale["content"][0]["text"]
