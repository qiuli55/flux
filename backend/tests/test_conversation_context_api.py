"""API regressions for source-backed handoff and the execution snapshot."""

from __future__ import annotations

import hashlib
import uuid
from pathlib import Path

from flux.core.context.assembler import render
from flux.core.mcp.auth import AgentIdentity
from flux.core.mcp.tools.base import ToolContext
from flux.core.mcp.tools.read_tools import context_fetch, context_get
from flux.core.task_engine.repository import MessageDraft
from flux.models.agent_run import AgentRun
from flux.models.context_delivery import ContextRunInput
from tests.conftest import python_script
from tests.fakes import default_dsh_behavior
from tests.test_agent_switch import _create_agent
from tests.test_solo_lifecycle_api import (
    SIX_DIMENSIONS,
    _solo,
    _start,
    _wait_harnesses,
    _wait_status,
)

PREFIX = "/api/v1"


def _take(response):
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_handoff_uses_an_authorized_source_and_never_calls_model(client, monkeypatch):
    container = client.app.state.container

    async def fail(*args, **kwargs):
        raise AssertionError("context must not call a model")

    monkeypatch.setattr(container.router, "chat", fail)
    first = _take(client.post(f"{PREFIX}/projects", json={"name": "Source"}))
    other = _take(client.post(f"{PREFIX}/projects", json={"name": "Other"}))
    src = _take(
        client.post(
            f"{PREFIX}/tasks",
            json={
                "description": "Original requirement",
                "project_id": first["id"],
                "start": False,
            },
        )
    )
    task_id = src["id"]
    old_items = [{**item} for item in SIX_DIMENSIONS]
    old_items[0]["value"] = "Use the old requirement"
    new_items = [{**item} for item in old_items]
    new_items[0]["value"] = "Use the new requirement"
    for items in (old_items, new_items):
        _take(client.put(f"{PREFIX}/tasks/{task_id}/confirmation", json={"items": items}))
    client.portal.call(
        lambda: container.task_repo.add_messages(
            uuid.UUID(task_id),
            [
                MessageDraft(
                    role="assistant", content="Proposed steps", payload={"steps": ["Review output"]}
                )
            ],
        )
    )
    handoff = _take(client.post(f"{PREFIX}/tasks/{task_id}/handoff"))
    assert handoff["schema_version"] == 2
    assert handoff["preview"] == render(handoff["package"])
    assert "Use the new requirement" in handoff["preview"]
    assert "Use the old requirement" not in handoff["preview"]
    assert handoff["package"]["unverified_claims"][0]["value"]["steps"] == ["Review output"]
    reject = client.post(
        f"{PREFIX}/tasks",
        json={
            "description": "Move across projects",
            "source_ref": handoff["source_ref"],
            "project_id": other["id"],
            "start": False,
        },
    )
    assert reject.status_code == 404
    legacy = client.post(f"{PREFIX}/tasks", json={"description": "Legacy", "summary": "bypass"})
    assert legacy.status_code == 400
    resumed = _take(
        client.post(
            f"{PREFIX}/tasks",
            json={
                "description": "New request",
                "source_ref": handoff["source_ref"],
                "start": False,
            },
        )
    )
    assert resumed["project_id"] == first["id"]
    package = _take(client.get(f"{PREFIX}/tasks/{resumed['id']}/context"))["package"]
    assert "Use the new requirement" in render(package)
    prior = [ref for ref in handoff["package"]["refs"] if ref.startswith("message:")]
    assert any(
        "Use the old requirement"
        in _take(
            client.get(
                f"{PREFIX}/tasks/{task_id}/context/evidence",
                params={"ref": ref},
            )
        )["value"]
        for ref in prior
    )


def test_long_history_allows_continuing_the_original_task(settings, tmp_path, db_schema):
    with _solo(settings, tmp_path, behavior=default_dsh_behavior) as (client, factory):
        container = client.app.state.container
        task = _take(
            client.post(f"{PREFIX}/tasks", json={"description": "Original task", "start": False})
        )
        task_id = task["id"]
        _start(client, task_id)
        _wait_status(client, task_id, "completed")
        long_history = [f"Earlier request {i}. " + "资料" * 45 for i in range(165)]
        client.portal.call(
            lambda: container.task_repo.add_messages(
                uuid.UUID(task_id),
                [MessageDraft(role="user", content=text) for text in long_history],
            )
        )
        followup = "Continue with the next step"
        outcome = _take(
            client.post(f"{PREFIX}/tasks/{task_id}/continue", json={"content": followup})
        )
        assert outcome["task"]["id"] == task_id
        _wait_harnesses(factory, 2)
        _wait_status(client, task_id, "completed")
        package = _take(client.get(f"{PREFIX}/tasks/{task_id}/context"))["package"]
        assert package["budget"]["used"] <= package["budget"]["limit"]
        assert package["budget"]["window"] == 256_000
        assert package["budget"]["unit"] == "tokens"
        compact_url = f"{PREFIX}/tasks/{task_id}/context/compact"
        reduced = _take(client.post(compact_url))
        assert reduced["package"]["budget"]["omitted"] > 0
        assert 0 < reduced["used_tokens"] < package["budget"]["instruction_tokens"]
        assert reduced["percent"] == round(reduced["used_tokens"] / 256_000 * 100)
        assert _take(client.post(compact_url))["used_tokens"] == reduced["used_tokens"]
        assert reduced["package"]["evidence"][0]["value"] == followup
        assert (
            _take(client.get(f"{PREFIX}/tasks/{task_id}/context"))["used_tokens"]
            == reduced["used_tokens"]
        )
        messages = [item for item in package["evidence"] if item["source"]["type"] == "message"]
        assert [item["value"] for item in messages[:2]] == [followup, long_history[-1]]
        original = _take(
            client.get(
                f"{PREFIX}/tasks/{task_id}/context/evidence", params={"ref": messages[1]["ref"]}
            )
        )
        assert original["value"] == long_history[-1]


def test_real_failure_repair_carries_current_decision_and_exact_proposal(
    settings, tmp_path: Path, db_schema
):
    check = tmp_path / "check.py"
    check.write_text(
        "from pathlib import Path\n"
        "assert Path('answer.txt').read_text().strip() == 'fixed', 'FLUX_TEST_ASSERTION'\n",
        encoding="utf-8",
    )
    settings = settings.model_copy(update={"test_command": python_script(check)})
    with _solo(settings, tmp_path, behavior=default_dsh_behavior) as (client, factory):
        c = client.app.state.container
        target = tmp_path / "project" / "answer.txt"
        target.write_text("before", encoding="utf-8")
        first_agent = _create_agent(client, "context-runner-a")
        second_agent = _create_agent(client, "context-runner-b")
        task = _take(
            client.post(
                f"{PREFIX}/tasks",
                json={"description": "Verify answer", "start": False, "agent_id": first_agent},
            )
        )
        task_id = uuid.UUID(task["id"])
        items = [{**item} for item in SIX_DIMENSIONS]
        items[0]["value"] = "Use the latest acceptance condition"
        _take(client.put(f"{PREFIX}/tasks/{task_id}/confirmation", json={"items": items}))
        preview = _take(client.get(f"{PREFIX}/tasks/{task_id}/context"))
        first = _start(client, str(task_id))
        assert preview["instruction_chars"] == len(first["run"]["instruction"])
        (tmp_path / "agent-a-input.txt").write_text(first["run"]["instruction"], encoding="utf-8")
        _wait_status(client, str(task_id), "completed")

        def propose(content):
            return client.portal.call(
                lambda: c.workspace.propose(
                    file_path="answer.txt",
                    original_content="before",
                    proposed_content=content,
                    task_id=task_id,
                )
            )

        failed = propose("broken")
        response = client.post(f"{PREFIX}/workspace/apply", json={"change_ids": [str(failed.id)]})
        assert response.status_code != 200
        assert target.read_text(encoding="utf-8") == "before"
        passed = propose("fixed")
        _take(client.post(f"{PREFIX}/workspace/apply", json={"change_ids": [str(passed.id)]}))

        switched = _take(
            client.post(f"{PREFIX}/tasks/{task_id}/agent", json={"agent_id": second_agent})
        )
        assert switched["agent_id"] == second_agent
        continued = _take(
            client.post(
                f"{PREFIX}/tasks/{task_id}/continue",
                json={
                    "content": "Continue repairing",
                    "failed_change_id": str(failed.id),
                },
            )
        )
        run_id = continued["task"]["run_id"]
        assert continued["task"]["id"] == str(task_id)
        assert continued["task"]["agent_id"] == second_agent
        assert run_id != first["run"]["run_id"]
        _wait_harnesses(factory, 2)
        _wait_status(client, str(task_id), "completed")
        instruction = _take(client.get(f"{PREFIX}/dsh/runs/{run_id}"))["instruction"]
        (tmp_path / "agent-b-input.txt").write_text(instruction, encoding="utf-8")
        assert "FLUX_TEST_ASSERTION" in instruction
        assert "Use the latest acceptance condition" in instruction
        assert str(failed.id) in instruction

        async def stored():
            async with c.session_factory() as session:
                return (await session.get(ContextRunInput, run_id)).package

        package = client.portal.call(stored)
        records = {
            e["source"]["id"]: e["value"]
            for e in package["evidence"]
            if e["source"]["type"] == "proposal"
        }
        assert records[str(failed.id)]["verification"]["rollback"] == "restored"
        assert records[str(passed.id)]["verification"]["status"] == "passed"
        assert package["instruction_sha256"] == hashlib.sha256(instruction.encode()).hexdigest()


def test_mcp_denies_cross_task_refs_and_keeps_a_stable_snapshot(client):
    c = client.app.state.container
    a = _take(client.post(f"{PREFIX}/tasks", json={"description": "A", "start": False}))
    b = _take(client.post(f"{PREFIX}/tasks", json={"description": "B", "start": False}))
    a_id, b_id = uuid.UUID(a["id"]), uuid.UUID(b["id"])

    async def exercise():
        import pytest

        from flux.errors import NotFoundError, PermissionDeniedError, ValidationError

        await c.task_repo.add_messages(b_id, [MessageDraft(role="user", content="Private source")])
        async with c.session_factory() as session, session.begin():
            session.add(AgentRun(id="active-a", task_id=a_id, agent_id="own", status="running"))
        ctx = ToolContext(
            c,
            AgentIdentity(
                agent_id="own",
                token_id="fixture",
                scopes=frozenset(),
                run_id="active-a",
                context_scope="run:active-a",
            ),
            "context.get",
        )
        package = await context_get(ctx, {})
        assert package == await context_get(ctx, {})
        with pytest.raises(PermissionDeniedError):
            await context_get(ctx, {"task_id": b["id"]})
        b_package = await c.context_assembler.build(b_id)
        b_ref = next(ref for ref in b_package["refs"] if ref.startswith("message:"))
        with pytest.raises(NotFoundError):
            await context_fetch(ctx, {"ref": b_ref})
        with pytest.raises(ValidationError, match="超出字符预算"):
            await context_get(ctx, {"budget": 1})

    client.portal.call(exercise)


def test_project_experience_requires_evidence_and_can_be_replaced(client):
    project = _take(client.post(f"{PREFIX}/projects", json={"name": "Experience"}))
    task = _take(
        client.post(
            f"{PREFIX}/tasks",
            json={
                "description": "Determine the serialization format",
                "project_id": project["id"],
                "start": False,
            },
        )
    )
    task_id = task["id"]
    context = _take(client.get(f"{PREFIX}/tasks/{task_id}/context"))["package"]
    ref = context["confirmed_decisions"][0]["ref"]
    experience = f"{PREFIX}/tasks/{task_id}/context/experience"
    note = _take(client.post(experience, json={"content": "Use JSON", "refs": [ref]}))
    duplicate = _take(client.post(experience, json={"content": "Use JSON", "refs": [ref]}))
    assert note["id"] == duplicate["id"]
    assert note["metadata"]["state"] == "user_confirmed"
    updated = _take(
        client.post(
            experience,
            json={
                "content": "Use NDJSON",
                "refs": [ref],
                "replaces": note["id"],
            },
        )
    )
    assert updated["metadata"]["replaces"] == note["id"]
    package = _take(client.get(f"{PREFIX}/tasks/{task_id}/context"))["package"]
    assert "Use NDJSON" in render(package)
    assert '"content": "Use JSON"' not in render(package)
    invalid = client.post(experience, json={"content": "Forged", "refs": ["task:invalid:hash"]})
    assert invalid.status_code in (400, 404, 422)


def test_webhook_starts_second_run_in_same_chat(settings, tmp_path, db_schema):
    with _solo(settings, tmp_path, behavior=default_dsh_behavior) as (client, factory):
        tid = _take(
            client.post(f"{PREFIX}/tasks", json={"description": "监控构建结果", "start": False})
        )["id"]
        _start(client, tid)
        _wait_status(client, tid, "completed")
        url = f"{PREFIX}/tasks/{tid}"
        before = _take(client.get(url))["run_id"]
        token = _take(client.post(url + "/wake", json={"enabled": True}))["token"]
        headers = {"Authorization": "Bearer " + token, "Idempotency-Key": "build-123"}
        assert client.post(url + "/wake/events", headers=headers).status_code == 202
        _wait_harnesses(factory, 2)
        _wait_status(client, tid, "completed")
        assert _take(client.get(url))["run_id"] != before
        assert client.post(url + "/wake/events", headers=headers).json()["duplicate"]
        msgs = _take(client.get(url + "/messages"))
        assert not any(m["kind"] == "wake_event" for m in msgs)
        records, _ = client.portal.call(
            client.app.state.container.task_repo.list_messages, uuid.UUID(tid)
        )
        assert [m.role for m in records if m.kind == "wake_event"] == ["assistant"]
        assert client.post(url + "/cancel").status_code == 200
        assert client.post(url + "/wake/events", headers=headers).status_code == 401
