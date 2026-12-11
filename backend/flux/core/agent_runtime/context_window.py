"""Budget arithmetic and identifiers for observed runtime context windows."""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from typing import Any

from flux.core.agent_runtime.runtimes.base import ModelChannel


def codex_context_scope(channel: ModelChannel | None, model: str, *, sdk: bool = False) -> str:
    identity = (
        (channel.key_id, channel.account_identity, channel.base_url, channel.wire_api)
        if channel
        else ()
    )
    digest = hashlib.sha256(repr((identity, model)).encode()).hexdigest()[:24]
    return f"{'sdkctx' if sdk else 'ctx'}:{digest}"


def effective_token_budget(
    channel: ModelChannel | None, runtime_window: int | None, output_reserve: int | None
) -> int | None:
    configured_window = channel.context_window_tokens if channel else None
    windows = [value for value in (configured_window, runtime_window) if value is not None]
    budget = channel.context_budget_tokens if channel else None
    if windows:
        available = max(0, min(windows) - max(0, output_reserve or 0))
        return min(available, budget) if budget is not None else available
    return budget


def window_sample_scope(route_scope: str, thread_id: str) -> str:
    return hashlib.sha256(f"{route_scope}:{thread_id}".encode()).hexdigest()[:24]


def input_token_estimate(text: str) -> int:
    """Safety estimate for custom models without an installed tokenizer.

    UTF-8 bytes keep CJK, emoji and machine-generated text from receiving a
    Latin-text discount. The provider remains the authority for exact counts.
    """
    return len(text.encode("utf-8"))


def present_context_window(snapshot: dict[str, Any]) -> dict[str, Any]:
    used = snapshot.get("used_tokens")
    budget = snapshot.get("effective_budget_tokens")
    ratio = used / budget if used is not None and budget else None
    if used is not None and budget == 0:
        ratio = 1.0
    return {
        **{key: value for key, value in snapshot.items() if key != "compaction_latched"},
        "percent": min(100, int(ratio * 100)) if ratio is not None else None,
        "level": ("full" if ratio >= 1 else "warning" if ratio >= 0.8 else "normal")
        if ratio is not None
        else None,
    }


async def record_codex_window(
    container: Any, launch: Any, thread_id: str, values: dict[str, Any], *, sdk: bool = False
) -> None:
    repo = getattr(container, "runtime_sessions", None)
    if not launch.task_id or not hasattr(repo, "save_window"):
        return
    task_id = uuid.UUID(launch.task_id)
    agent_id = uuid.UUID(launch.agent_id) if launch.agent_id else None
    route = codex_context_scope(launch.channel, launch.model, sdk=sdk)
    scope = window_sample_scope(route, thread_id)
    previous = await repo.read_window(task_id, route, agent_id) or {}
    if previous.get("scope_id") != scope:
        previous = {}
    sample = dict(values)
    compaction = sample.get("compaction")
    if compaction:
        sample["compaction"] = {
            **compaction,
            "id": uuid.uuid4().hex
            if compaction["status"] == "running"
            else (previous.get("compaction") or {}).get("id"),
        }
        if compaction["status"] == "running":
            sample["compaction_latched"] = True
    runtime_window = sample.get("runtime_window_tokens") or previous.get("runtime_window_tokens")
    budget = effective_token_budget(
        launch.channel, runtime_window, getattr(container.settings, "model_max_output_tokens", None)
    )
    used = sample.get("used_tokens")
    if used is not None and budget and used * 100 < budget * 70:
        sample["compaction_latched"] = False
    saved = await repo.save_window(
        task_id,
        route,
        agent_id,
        thread_id,
        {
            **sample,
            "runtime_window_tokens": runtime_window,
            "effective_budget_tokens": budget,
            "source": "runtime",
            "unit": "tokens",
            "run_id": launch.run_id,
            "scope_id": scope,
            "observed_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    await container.task_stream.publish(
        task_id,
        "context_compaction_changed" if compaction else "context_usage_updated",
        {"window": present_context_window(saved)},
    )
