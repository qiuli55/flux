"""命令 stdout 增量流测试：追加语义、seq 单调、收尾记账与脱敏。

覆盖两处：
- 任务流转发层（`TaskStreamRelay`）把 `tool_output` 变成同 call_id 的追加事件；
- Codex SDK worker 的输出聚合器（按行攒批、收尾补发尾巴）。

OpenCode worker 的轮询逻辑另见 `test_opencode_worker_declares_incremental_output_contract`。
"""

from __future__ import annotations

import asyncio
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

from flux.core.agent_runtime.sdk_workers.codex import _CommandOutput
from flux.core.event.bus import EventBus, Events
from flux.core.task_engine.stream import TaskStreamHub, TaskStreamRelay


class _MemoryTraceRepository:
    def __init__(self) -> None:
        self.replaced: list[tuple[str, str | None, list[dict[str, Any]]]] = []

    async def replace(self, run_id: str, task_id: str | None, items: list[dict[str, Any]]) -> None:
        self.replaced.append((run_id, task_id, list(items)))


class _MemoryIngestor:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    async def ingest(self, **kwargs: Any) -> None:
        self.calls.append(kwargs)


def _outputs(events: list[Any], call_id: str) -> list[str]:
    return [
        str(event.data.get("output") or "")
        for event in events
        if event.data.get("event_type") == "tool_output" and event.data.get("call_id") == call_id
    ]


def test_tool_output_deltas_append_under_one_call_id() -> None:
    """同一 call_id 的增量按序下发；客户端拼接后等于完整输出。"""

    async def scenario() -> list[Any]:
        hub = TaskStreamHub()
        hub.bind_run("r1", "t1")
        bus = EventBus()
        TaskStreamRelay(hub).attach(bus)
        await bus.publish(
            Events.DSH_EVENT,
            {
                "run_id": "r1",
                "event_type": "tool_call",
                "name": "shell",
                "detail": "npm test",
                "call_id": "c1",
            },
        )
        for chunk in ("PASS a\n", "PASS b\n", "tail"):
            await bus.publish(
                Events.DSH_EVENT,
                {"run_id": "r1", "event_type": "tool_output", "call_id": "c1", "output": chunk},
            )
        await bus.publish(
            Events.DSH_EVENT,
            {
                "run_id": "r1",
                "event_type": "tool_result",
                "call_id": "c1",
                "output": "PASS a\nPASS b\ntail",
                "status": "completed",
            },
        )
        return hub.poll("t1")

    events = asyncio.run(scenario())
    # seq 单调递增，且增量事件都排在收尾事件之前
    assert [event.seq for event in events] == sorted(event.seq for event in events)
    deltas = _outputs(events, "c1")
    # 未换行的 "tail" 先被暂缓（可能是密钥前缀），收尾前补发，顺序不变；
    # 尾部换行与收尾快照同口径去掉，拼接结果严格等于快照
    assert "".join(deltas) == "PASS a\nPASS b\ntail"
    assert events[-1].data["event_type"] == "tool_result"
    assert events[-1].data["status"] == "completed"


def test_tool_output_deltas_keep_trace_and_ingest_single_shot() -> None:
    """增量不写轨迹、不摄入：一条命令在轨迹与 step 日志里仍只有一条记录。"""

    async def scenario() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        from flux.core.agent_runtime.trace import RunTraceRecorder

        repo = _MemoryTraceRepository()
        recorder = RunTraceRecorder(repo)  # type: ignore[arg-type]
        ingestor = _MemoryIngestor()
        hub = TaskStreamHub()
        hub.bind_run("r1", "t1")
        bus = EventBus()
        TaskStreamRelay(hub, recorder, ingestor).attach(bus)  # type: ignore[arg-type]
        await bus.publish(
            Events.DSH_EVENT,
            {
                "run_id": "r1",
                "event_type": "tool_call",
                "name": "shell",
                "detail": "npm test",
                "status": "running",
                "call_id": "c1",
            },
        )
        for chunk in ("one\n", "two\n"):
            await bus.publish(
                Events.DSH_EVENT,
                {"run_id": "r1", "event_type": "tool_output", "call_id": "c1", "output": chunk},
            )
        await bus.publish(
            Events.DSH_EVENT,
            {
                "run_id": "r1",
                "event_type": "tool_result",
                "call_id": "c1",
                "name": "shell",
                "output": "one\ntwo",
                "status": "completed",
            },
        )
        # 重复收尾不能二次摄入
        await bus.publish(
            Events.DSH_EVENT,
            {
                "run_id": "r1",
                "event_type": "tool_result",
                "call_id": "c1",
                "name": "shell",
                "output": "one\ntwo",
                "status": "completed",
            },
        )
        await bus.publish(Events.DSH_RUN_COMPLETED, {"run_id": "r1", "status": "completed"})
        return repo.replaced[0][2], ingestor.calls

    items, ingested = asyncio.run(scenario())
    tools = [item for item in items if item["kind"] == "tool"]
    assert len(tools) == 1
    assert tools[0]["call_id"] == "c1"
    assert tools[0]["output"] == "one\ntwo"
    assert len(ingested) == 1
    assert ingested[0]["text"].endswith("output: one\ntwo")


def test_tool_output_delta_redacts_across_frames() -> None:
    """密钥被拆成两帧也要在拼接处打码，不能把前半截先放出去。"""

    async def scenario() -> list[str]:
        hub = TaskStreamHub()
        hub.bind_run("r1", "t1")
        bus = EventBus()
        TaskStreamRelay(hub).attach(bus)
        await bus.publish(
            Events.DSH_EVENT,
            {
                "run_id": "r1",
                "event_type": "tool_call",
                "name": "shell",
                "detail": "printenv",
                "call_id": "c1",
            },
        )
        await bus.publish(
            Events.DSH_EVENT,
            {
                "run_id": "r1",
                "event_type": "tool_output",
                "call_id": "c1",
                "output": "TOKEN=sk-abcdefghij",
            },
        )
        await bus.publish(
            Events.DSH_EVENT,
            {
                "run_id": "r1",
                "event_type": "tool_output",
                "call_id": "c1",
                "output": "klmnopqrstuvwxyz012345\nnext\n",
            },
        )
        return _outputs(hub.poll("t1"), "c1")

    deltas = asyncio.run(scenario())
    joined = "".join(deltas)
    assert "sk-abcdefghij" not in joined
    assert "[REDACTED:key]" in joined
    assert "next" in joined


def test_tool_output_delta_stays_prefix_of_completion_snapshot() -> None:
    """超长命令：增量累计封顶在展示上限内，收尾快照一定以增量前缀开头。"""

    async def scenario() -> tuple[str, str]:
        hub = TaskStreamHub()
        hub.bind_run("r1", "t1")
        bus = EventBus()
        TaskStreamRelay(hub).attach(bus)
        await bus.publish(
            Events.DSH_EVENT,
            {"run_id": "r1", "event_type": "tool_call", "name": "shell", "call_id": "c1"},
        )
        text = "".join(f"line {index}\n" for index in range(3000))
        for start in range(0, len(text), 500):
            await bus.publish(
                Events.DSH_EVENT,
                {
                    "run_id": "r1",
                    "event_type": "tool_output",
                    "call_id": "c1",
                    "output": text[start : start + 500],
                },
            )
        await bus.publish(
            Events.DSH_EVENT,
            {
                "run_id": "r1",
                "event_type": "tool_result",
                "call_id": "c1",
                "output": text,
                "status": "completed",
            },
        )
        events = hub.poll("t1")
        deltas = "".join(_outputs(events, "c1"))
        final = next(
            event.data["output"]
            for event in events
            if event.data.get("event_type") == "tool_result"
        )
        return deltas, final

    deltas, final = asyncio.run(scenario())
    assert deltas
    assert len(deltas) < len(final)
    assert final.startswith(deltas)


def test_tool_output_deltas_keep_thinking_order() -> None:
    """增量不打乱思考/工具交替：思考在增量前发出，就排在所有增量之前。"""

    async def scenario() -> list[tuple[str, str]]:
        hub = TaskStreamHub()
        hub.bind_run("r1", "t1")
        bus = EventBus()
        TaskStreamRelay(hub).attach(bus)
        await bus.publish(
            Events.DSH_EVENT,
            {"run_id": "r1", "event_type": "thinking", "text": "先跑测试"},
        )
        await bus.publish(
            Events.DSH_EVENT,
            {"run_id": "r1", "event_type": "tool_call", "name": "shell", "call_id": "c1"},
        )
        await bus.publish(
            Events.DSH_EVENT,
            {"run_id": "r1", "event_type": "tool_output", "call_id": "c1", "output": "run 1\n"},
        )
        await bus.publish(
            Events.DSH_EVENT,
            {"run_id": "r1", "event_type": "thinking", "text": "测试通过"},
        )
        await bus.publish(
            Events.DSH_EVENT,
            {"run_id": "r1", "event_type": "tool_output", "call_id": "c1", "output": "run 2\n"},
        )
        return [
            (
                str(event.data.get("kind")),
                str(event.data.get("text") or event.data.get("output") or ""),
            )
            for event in hub.poll("t1")
        ]

    ordered = asyncio.run(scenario())
    # 开始事件（只有名字/参数）夹在中间，但思考与增量输出的相对顺序不能变
    assert [(kind, text) for kind, text in ordered if text] == [
        ("thinking", "先跑测试"),
        ("tool", "run 1"),
        ("thinking", "测试通过"),
        ("tool", "\nrun 2"),
    ]


def test_tool_output_delta_flushes_long_unbroken_line() -> None:
    """超长且始终没有换行的输出（进度条/base64）也必须滚动，不能攒到命令结束。"""

    async def scenario() -> list[str]:
        hub = TaskStreamHub()
        hub.bind_run("r1", "t1")
        bus = EventBus()
        TaskStreamRelay(hub).attach(bus)
        await bus.publish(
            Events.DSH_EVENT,
            {"run_id": "r1", "event_type": "tool_call", "name": "shell", "call_id": "c1"},
        )
        await bus.publish(
            Events.DSH_EVENT,
            {
                "run_id": "r1",
                "event_type": "tool_output",
                "call_id": "c1",
                "output": "x" * 9000,
            },
        )
        return _outputs(hub.poll("t1"), "c1")

    deltas = asyncio.run(scenario())
    assert deltas, "长行增量必须立即放出前缀"
    assert all(len(chunk) <= 4000 for chunk in deltas)


def test_command_output_aggregator_batches_by_line() -> None:
    """Codex 聚合器：按行攒批、超长行硬切、收尾补发尾巴、累计原文完整。"""

    output = _CommandOutput()
    assert output.feed("hello\n") == ["hello\n"]
    # 没等到换行先攒着
    assert output.feed("wor") == []
    assert output.feed("ld\nnext\n") == ["world\nnext\n"]
    frames = output.feed("x" * 3000)
    assert len(frames) == 1 and len(frames[0]) == 1200
    assert output.drain().startswith("x")
    assert output.aggregated() == "hello\nworld\nnext\n" + "x" * 3000


def test_opencode_worker_declares_incremental_output_contract() -> None:
    """OpenCode worker：订阅真实工具事件，按 shellID 轮询输出并以 tool_output 追加。"""

    worker = (
        Path(__file__).resolve().parents[1]
        / "flux"
        / "core"
        / "agent_runtime"
        / "sdk_workers"
        / "opencode"
        / "worker.mjs"
    )
    source = worker.read_text(encoding="utf-8")
    for needle in (
        "'session.tool.called'",
        "'session.tool.success'",
        "'session.tool.failed'",
        "sdk.shell.output",
        "emit('tool_output'",
    ):
        assert needle in source
    assert "'session.tool.started'" not in source

    node = shutil.which("node")
    if node is None:
        pytest.skip("node 不可用，跳过语法检查")
    result = subprocess.run(
        [node, "--check", str(worker)], capture_output=True, text=True, timeout=60
    )
    assert result.returncode == 0, result.stderr
