"""Preferences, searchable conversation context and execution choices for the Flux assistant."""

from __future__ import annotations

import asyncio
import re
import uuid
from itertools import islice
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal
from weakref import WeakValueDictionary

from pydantic import BaseModel, Field

from flux.core.agent_runtime.model_catalog import (
    SUBSCRIPTION_RUNTIMES,
    models_for_runtime,
    supports_provider,
)
from flux.core.agent_runtime.runtimes.base import DEFAULT_RUNTIME
from flux.core.agent_runtime.runtimes.routing import sdk_enabled_for
from flux.core.context.projection import redact_assistant_text, redact_text
from flux.core.model_gateway.base import ModelProviderBase
from flux.core.model_gateway.providers.chatgpt_plan import (
    ChatGPTPlanProvider,
    read_plan,
    write_private_json,
)
from flux.core.model_gateway.providers.registry import build_channel_provider
from flux.core.permissions.capabilities import supported_permission_modes
from flux.core.task_engine.context_usage import CONTEXT_MESSAGE_KINDS
from flux.enums import ModelProvider
from flux.errors import (
    AIOSError,
    BadRequestError,
    ConflictError,
    NotFoundError,
    ProviderNotConfiguredError,
)

if TYPE_CHECKING:
    from flux.container import Container
    from flux.models.task import Task

_ASSISTANT_HISTORY_KINDS = (
    *[kind for kind in CONTEXT_MESSAGE_KINDS if kind != "secure_input"],
    "final",
    "run_finished",
)

_uuid_pattern = re.compile(r"\b[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}\b")
_quoted_term = re.compile(r'["“「]([^"”」]{2,80})["”」]')
_search_pattern = re.compile(r"[A-Za-z0-9][A-Za-z0-9_./-]{1,63}|[\u3400-\u9fff]{2,}")
_cjk_break = re.compile(
    r"麻烦|帮我|查一下|看一下|找一下|关于|那个|这个|之前|昨天|今天|上次|刚才|任务|"
    r"现在|进行到|还剩|怎么样|如何|做到|了没|了吗|有没有|进展|进度|结果|情况|是否|的|了|吗"
)


def assistant_search_terms(prompt: str) -> list[str]:
    # Extract phrases inside Chinese questions instead of matching the whole sentence.
    text = _uuid_pattern.sub(" ", prompt[:1200])
    quotes = [part.strip() for part in _quoted_term.findall(text) if part.strip()]
    words = [
        token
        for token in _search_pattern.findall(_cjk_break.sub(" ", text))
        if token.casefold() not in {"the", "for", "with", "and", "show", "status", "about"}
    ]
    parts = [
        part[index : index + 4]
        for part in words
        if part[0] >= "\u3400" and len(part) > 4
        for index in range(len(part) - 3)
    ]
    return list(islice(dict.fromkeys([*quotes, *words, *parts]), 12))


def _snippet(text: str, terms: list[str], limit: int = 360) -> str:
    if len(text) <= limit:
        return text
    folded = text.lower()
    match = next((index for term in terms if (index := folded.find(term.lower())) >= 0), -1)
    start = max(0, match - limit // 4)
    return (
        ("…" if start else "")
        + text[start : start + limit]
        + ("…" if start + limit < len(text) else "")
    )


class AssistantPreferences(BaseModel):
    source: str = Field(default="", max_length=80)
    model: str = Field(default="", max_length=128)
    task_agent_id: uuid.UUID | None = None
    task_model: str = Field(default="", max_length=128)
    task_key_id: uuid.UUID | None = None
    running_message_strategy: Literal["queue", "soft_priority"] = "queue"


class AssistantCoordinator:
    def __init__(self, container: Container) -> None:
        self._container = container
        self._directory = Path(container.settings.dsh_home) / "assistant"
        self._plan_lock = asyncio.Lock()
        self._conversation_locks: WeakValueDictionary[uuid.UUID, asyncio.Lock] = (
            WeakValueDictionary()
        )

    def conversation_lock(self, task_id: uuid.UUID) -> asyncio.Lock:
        lock = self._conversation_locks.get(task_id)
        if lock is None:
            lock = asyncio.Lock()
            self._conversation_locks[task_id] = lock
        return lock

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
            modes = supported_permission_modes(
                runtime, sdk_only=sdk_enabled_for(container.settings, runtime)
            )
            if "normal" in modes:
                mode = "normal"
            elif "plan" in modes:
                mode = "plan"
            else:
                continue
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
                    "permission_mode": mode,
                    "model": model,
                    "key_id": key_id,
                    "source": source,
                }
        if not routes and (prefs.task_agent_id or prefs.task_model or prefs.task_key_id):
            raise BadRequestError("所选任务 Agent 或模型来源已不可用，请调整助理设置")
        return routes

    async def context(
        self, task: Task, prompt: str, routes: dict[str, dict[str, Any]], prior_tasks: list[str]
    ) -> dict[str, Any]:
        container = self._container
        repository = container.task_repo
        selected: dict[uuid.UUID, Task] = {}
        early = bool(
            re.search(r"最早|最初|一开始|起初|当初|早期|古早|earliest|originally", prompt, re.I)
        )
        terms = assistant_search_terms(re.sub(r"最早|最初|一开始|起初|当初|早期|古早", " ", prompt))
        explicit = list(islice(dict.fromkeys(_uuid_pattern.findall(prompt)), 4))
        for token in [*explicit, *prior_tasks]:
            try:
                found = await repository.get(uuid.UUID(token))
            except (NotFoundError, ValueError):
                continue
            if found.id != task.id:
                selected[found.id] = found
        if terms:
            for hit in await repository.list_conversations(
                search_terms=terms, search_messages=True, limit=8
            ):
                if hit.task.id != task.id:
                    selected.setdefault(hit.task.id, hit.task)
        scoped_ids = set(selected)
        for item in await repository.list_conversations(limit=10, include_assistant=False):
            if item.task.id != task.id:
                selected.setdefault(item.task.id, item.task)

        def scrub(text: str) -> str:
            return redact_text(container, redact_assistant_text(container, text))

        conversations = []
        wiki_requested = re.search(
            r"(?<![a-z])wiki(?![a-z])|项目记忆|知识库|历史经验", prompt, re.I
        )
        wiki_projects = set()
        for found in islice(selected.values(), 10):
            messages, has_more = await repository.list_messages(found.id, limit=6)
            matches = await repository.assistant_search_messages(
                found.id, terms, _ASSISTANT_HISTORY_KINDS
            )
            initial = []
            if early:
                initial = await repository.assistant_search_messages(
                    found.id, terms, _ASSISTANT_HISTORY_KINDS, earliest=True
                )
                if terms and not initial:
                    initial = await repository.assistant_search_messages(
                        found.id, [], _ASSISTANT_HISTORY_KINDS, earliest=True
                    )
            relevant = {
                msg.seq: msg
                for msg in [*initial, *matches, *messages]
                if msg.kind in _ASSISTANT_HISTORY_KINDS
            }
            conversations.append(
                {
                    "id": str(found.id),
                    "title": scrub(found.description)[:320],
                    "status": found.status,
                    "excerpt": has_more,
                    "messages": [
                        {
                            "seq": msg.seq,
                            "role": msg.role,
                            "text": _snippet(scrub(msg.content), terms),
                        }
                        for _, msg in sorted(relevant.items())
                    ],
                }
            )
            if (
                wiki_requested
                and found.id in scoped_ids
                and found.project_id
                and found.project_id not in wiki_projects
                and len(wiki_projects) < 2
            ):
                wiki_projects.add(found.project_id)
                notes = await container.memory_wiki.search_notes(
                    found.project_id, " ".join(terms), limit=3
                )
                conversations[-1]["project_notes"] = [
                    {
                        "topic": scrub(note["topic"])[:80],
                        "title": scrub(note["title"])[:100],
                        "status": note["status"],
                        "text": _snippet(scrub(note["content"]), terms),
                    }
                    for note in notes
                    if note["status"] in {"candidate", "verified"}
                ]
        return {
            "conversations": conversations,
            "task_routes": {
                route_id: {
                    key: route[key]
                    for key in ("name", "runtime", "model", "source", "permission_mode")
                }
                for route_id, route in islice(routes.items(), 160)
            },
        }
