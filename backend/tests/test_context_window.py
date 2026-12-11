"""Window samples use current thread occupancy and survive reconnects."""

from __future__ import annotations

import queue
import uuid
from types import SimpleNamespace as NS

import pytest

from flux.core.agent_runtime.context_window import (
    codex_context_scope,
    effective_token_budget,
    input_token_estimate,
    record_codex_window,
)
from flux.core.agent_runtime.runtimes.base import ModelChannel, RuntimeLaunch
from flux.core.agent_runtime.sdk_workers.codex import _sdk_window, _wait_sdk_compaction
from flux.core.attachment_store import UploadedFile, validate_direct_images
from flux.errors import ValidationError


def test_model_budget_uses_smaller_window_and_output_reserve():
    channel = ModelChannel(
        "openai",
        "https://fixture.test",
        "fixture",
        context_window_tokens=128_000,
        context_budget_tokens=100_000,
    )
    assert effective_token_budget(channel, None, 4096) == 100_000
    assert effective_token_budget(channel, 64_000, 4096) == 59_904
    assert effective_token_budget(channel, 1024, 4096) == 0
    assert input_token_estimate("A中🙂") == 8


@pytest.mark.parametrize("usage_first", [False, True])
def test_sdk_compaction_pairs_exact_turn_usage_with_completion(usage_first):
    inbox = queue.Queue()
    usage = NS(
        method="thread/tokenUsage/updated",
        payload=NS(
            thread_id="thread",
            turn_id="compact",
            token_usage=NS(
                last=NS(total_tokens=31_000),
                total=NS(total_tokens=842_000),
                model_context_window=100_000,
            ),
        ),
    )
    completed = NS(
        method="turn/completed",
        payload=NS(
            thread_id="thread",
            turn=NS(id="compact", status="completed"),
        ),
    )
    inbox.put(
        NS(
            method=usage.method,
            payload=NS(
                thread_id="other-thread",
                turn_id="compact",
                token_usage=usage.payload.token_usage,
            ),
        )
    )
    for event in (usage, completed) if usage_first else (completed, usage):
        inbox.put(event)
    assert _wait_sdk_compaction(inbox, "thread", timeout=0.2) == {
        "used_tokens": 31_000,
        "runtime_window_tokens": 100_000,
    }
    assert _sdk_window(NS(token_usage=NS(total=NS(total_tokens=842_000)))) == {}


async def test_window_reads_running_and_compacted_sample_after_storage(container):
    task = await container.task_repo.create(
        task_id=uuid.uuid4(),
        description="fixture",
        priority=0,
        project_id=None,
        agent_id=None,
    )
    launch = RuntimeLaunch("codex", "run-1", "fixture", task_id=str(task.id), model="model")
    route = codex_context_scope(None, launch.model, sdk=True)
    await record_codex_window(
        container,
        launch,
        "thread",
        {
            "used_tokens": 83_000,
            "runtime_window_tokens": 100_000,
        },
        sdk=True,
    )
    await record_codex_window(
        container,
        launch,
        "thread",
        {
            "compaction": {"status": "running", "before_tokens": 83_000, "after_tokens": None},
        },
        sdk=True,
    )
    snapshot = await container.runtime_sessions.read_window(task.id, route, None)
    assert snapshot["used_tokens"] == 83_000
    assert snapshot["compaction_latched"]
    await record_codex_window(
        container,
        launch,
        "thread",
        {
            "used_tokens": 31_000,
            "compaction": {"status": "completed", "before_tokens": 83_000, "after_tokens": 31_000},
        },
        sdk=True,
    )
    compacted = await container.runtime_sessions.read_window(task.id, route, None)
    assert compacted["used_tokens"] == 31_000
    assert not compacted["compaction_latched"]
    assert compacted["compaction"]["id"] == snapshot["compaction"]["id"]
    assert compacted["revision"] == snapshot["revision"] + 1
    event = container.task_stream.poll(task.id)[-1]
    assert event.data["window"]["percent"] == 31
    await record_codex_window(
        container,
        launch,
        "new-thread",
        {
            "used_tokens": 42,
            "runtime_window_tokens": 100_000,
        },
        sdk=True,
    )
    newer = await container.runtime_sessions.read_window(task.id, route, None)
    assert newer["scope_id"] != snapshot["scope_id"]
    assert newer["revision"] == 1 and "compaction" not in newer


def test_direct_images_require_both_capabilities_and_file_signature(tmp_path):
    path = tmp_path / "photo.png"
    path.write_bytes(b"\x89PNG\r\n\x1a\nfixture")
    image = UploadedFile("image-id", "photo.png", path.stat().st_size, "image/png", str(path))
    assert validate_direct_images([image], runtime="codex", sdk=True, modalities=("image",)) == (
        str(path),
    )
    for runtime, sdk, modalities in (
        ("codex", True, ("text",)),
        ("codex", False, ("image",)),
        ("dsh", True, ("image",)),
    ):
        with pytest.raises(ValidationError) as error:
            validate_direct_images([image], runtime=runtime, sdk=sdk, modalities=modalities)
        assert error.value.details["name"] == "photo.png"
    path.write_bytes(b"fake-image")
    with pytest.raises(ValidationError):
        validate_direct_images([image], runtime="codex", sdk=True, modalities=("image",))
