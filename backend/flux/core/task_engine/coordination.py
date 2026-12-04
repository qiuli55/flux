"""Preferences, searchable conversation context and execution choices for the Flux assistant."""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from itertools import islice
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

from flux.core.agent_runtime.model_catalog import (
    SUBSCRIPTION_RUNTIMES,
    models_for_runtime,
    supports_provider,
)
from flux.core.agent_runtime.runtimes.base import DEFAULT_RUNTIME
from flux.core.context.projection import redact_assistant_text, redact_text
from flux.core.model_gateway.base import ModelProviderBase
from flux.core.model_gateway.providers.chatgpt_plan import (
    ChatGPTPlanProvider,
    read_plan,
    write_private_json,
)
from flux.core.model_gateway.providers.registry import build_channel_provider
from flux.core.task_engine.context_usage import CONTEXT_MESSAGE_KINDS
from flux.enums import ModelProvider
from flux.errors import AIOSError, BadRequestError, ConflictError, ProviderNotConfiguredError

if TYPE_CHECKING:
    from flux.container import Container
    from flux.models.task import Task

_ASSISTANT_HISTORY_KINDS = {*CONTEXT_MESSAGE_KINDS, "final", "run_finished"} - {"secure_input"}

_uuid_pattern = re.compile(r"\b[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\b")
_search_pattern = re.compile(r'["“「]([^"”」]{2,80})["”」]|[\w./-]{3,80}')


class AssistantPreferences(BaseModel):
    source: str = Field(default="", max_length=80)
    model: str = Field(default="", max_length=128)
    task_agent_id: uuid.UUID | None = None
    task_model: str = Field(default="", max_length=128)
    task_key_id: uuid.UUID | None = None


class AssistantCoordinator:
    def __init__(self, container: Container) -> None:
        self._container = container
        self._directory = Path(container.settings.dsh_home) / "assistant"
        self._plan_lock = asyncio.Lock()

    def preferences(self) -> AssistantPreferences:
        try:
            return AssistantPreferences.model_validate_json(
                (self._directory / "settings.json").read_text(encoding="utf-8")
            )
        except FileNotFoundError:
            return AssistantPreferences()
        except (OSError, ValueError) as exc:
            raise ConflictError("助理设置无法读取，请重新保存设置") from exc

    async def update(self, prefs: AssistantPreferences) -> None:
        if prefs.source or prefs.model:
            await self.provider(prefs)
        if prefs.task_agent_id or prefs.task_model or prefs.task_key_id:
            await self.task_routes(prefs)
        write_private_json(self._directory / "settings.json", prefs.model_dump(mode="json"))

    async def model_options(self) -> list[dict[str, Any]]:
        container = self._container
        options = [
            {"source": key.id, "label": key.name, "models": key.models, "kind": key.provider}
            for key in await container.key_vault.catalog_entries()
            if key.provider not in SUBSCRIPTION_RUNTIMES
            and (key.provider == "anthropic" or key.wire_api != "responses")
            and key.models
        ]
        for path in sorted((self._directory / "chatgpt").glob("*.json")):
            if len(path.stem) > 64:
                continue
            record = read_plan(path)
            models = record.get("models")
            if (
                not isinstance(models, list)
                or not models
                or not all(isinstance(model, str) and 0 < len(model) <= 128 for model in models)
            ):
                continue
            options.append(
                {
                    "source": "chatgpt:" + path.stem,
                    "label": str(record.get("label") or "ChatGPT 订阅")[:80],
                    "models": models,
                    "kind": "chatgpt_plan",
                }
            )
        return options

    async def provider(self, prefs: AssistantPreferences) -> ModelProviderBase | None:
        if not prefs.source:
            if prefs.model:
                raise BadRequestError("请先选择助理的模型来源")
            router = self._container.router
            instance = router.select()
            if instance.provider != ModelProvider.LOCAL:
                return instance
            for provider in router.available():
                if provider != ModelProvider.LOCAL:
                    return router.get(provider)
            raise ProviderNotConfiguredError("请在助理设置中选择可用的对话模型")
        options = await self.model_options()
        selected = next(
            (
                option
                for option in options
                if option["source"] == prefs.source and prefs.model in option["models"]
            ),
            None,
        )
        if selected is None:
            raise ProviderNotConfiguredError("所选助理模型已不可用，请在助理设置中重新选择")
        settings = self._container.settings
        if selected["kind"] == "chatgpt_plan":
            path = self._directory / "chatgpt" / (prefs.source.removeprefix("chatgpt:") + ".json")
            return ChatGPTPlanProvider(
                prefs.model, path, self._plan_lock, settings.model_timeout_seconds
            )
        channel = await self._container.key_vault.channel_for_key(prefs.source, prefs.model)
        if channel.provider in SUBSCRIPTION_RUNTIMES:
            raise BadRequestError("该订阅仅供执行 Agent 使用")
        return build_channel_provider(
            channel,
            model=prefs.model,
            timeout=settings.model_timeout_seconds,
            max_retries=settings.model_max_retries,
        )

    async def task_routes(self, prefs: AssistantPreferences) -> dict[str, dict[str, Any]]:
        container = self._container
        entries = await container.key_vault.catalog_entries()
        routes = {}
        for agent in container.agents.list():
            if prefs.task_agent_id and agent.id != prefs.task_agent_id:
                continue
            runtime = agent.spec.runtime
            if runtime == DEFAULT_RUNTIME and not container.settings.dsh_enabled:
                continue
            try:
                await container.task_run_service.require_ready(runtime)
            except AIOSError:
                continue
            if prefs.task_model or prefs.task_key_id:
                try:
                    model, key_id = await container.key_vault.resolve_selection(
                        runtime=runtime,
                        model=prefs.task_model,
                        key_id=str(prefs.task_key_id) if prefs.task_key_id else None,
                    )
                except AIOSError:
                    continue
                values = [(model, str(key_id) if key_id else None, "")]
            else:
                values = [(None, None, "默认")]
                values.extend(
                    (model, None, "") for model in models_for_runtime(container.settings, runtime)
                )
                values.extend(
                    (model, entry.id, entry.name)
                    for entry in entries
                    if supports_provider(runtime, entry.provider)
                    for model in entry.models
                )
            for model, key_id, source in islice(values, 64):
                routes[str(len(routes) + 1)] = {
                    "agent_id": str(agent.id),
                    "name": agent.spec.name,
                    "runtime": runtime,
                    "model": model,
                    "key_id": key_id,
                    "source": source,
                }
        if not routes and (prefs.task_agent_id or prefs.task_model or prefs.task_key_id):
            raise BadRequestError("所选任务 Agent 或模型来源已不可用，请调整助理设置")
        return routes

    async def context(self, task: Task, prompt: str, routes: dict[str, dict[str, Any]]) -> str:
        container = self._container
        repository = container.task_repo
        selected = {}
        for token in islice(dict.fromkeys(_uuid_pattern.findall(prompt)), 4):
            try:
                found = await repository.get(uuid.UUID(token))
            except AIOSError:
                continue
            if found.id != task.id:
                selected[found.id] = found
        for match in islice(_search_pattern.finditer(prompt), 8):
            term = match.group(1) or match.group()
            for hit in await repository.list_conversations(
                keyword=term, search_messages=True, limit=4
            ):
                if hit.task.id != task.id:
                    selected.setdefault(hit.task.id, hit.task)
        recent = await repository.list_conversations(limit=16)
        for item in recent:
            if item.task.id != task.id:
                selected.setdefault(item.task.id, item.task)
        conversations = []
        for found in islice(selected.values(), 12):
            messages, _ = await repository.list_messages(found.id, limit=10)
            conversations.append(
                {
                    "id": str(found.id),
                    "title": redact_text(
                        container, redact_assistant_text(container, found.description)
                    )[:320],
                    "status": found.status,
                    "messages": [
                        {
                            "role": msg.role,
                            "text": redact_text(
                                container, redact_assistant_text(container, msg.content)
                            )[:700],
                        }
                        for msg in messages
                        if msg.kind in _ASSISTANT_HISTORY_KINDS
                    ],
                }
            )
        return json.dumps(
            {
                "conversations": conversations,
                "task_routes": {
                    route_id: {key: route[key] for key in ("name", "runtime", "model", "source")}
                    for route_id, route in islice(routes.items(), 160)
                },
            },
            ensure_ascii=False,
        )
