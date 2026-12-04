"""ChatGPT plan inference through the public Responses API, without runtime tools."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx

from flux.core.agent_runtime.platforms import is_private_file, protect_private_file
from flux.core.model_gateway.base import ChatMessage, ChatResult, ModelProviderBase, TokenUsage
from flux.enums import ModelProvider
from flux.errors import ProviderAuthError, ProviderRateLimitedError, ProviderUnavailableError

RESOURCE = "https://api.openai.com/v1"
TOKEN_URL = "https://auth.openai.com/api/accounts/oauth/token"
PLAN_SCOPE = "chatgpt.tokens.use.direct"


def write_private_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temporary = Path(handle.name)
    try:
        if not protect_private_file(temporary):
            raise PermissionError("Cannot protect the ChatGPT subscription credential file")
        with temporary.open("w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False)
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def read_plan(path: Path) -> dict[str, Any]:
    try:
        if not is_private_file(path):
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {}
        if not str(data.get("client_id", "")).startswith("oaiapp_"):
            return {}
        if PLAN_SCOPE not in str(data.get("scope", "")).split():
            return {}
        if not isinstance(data.get("access_token"), str) or not data["access_token"]:
            return {}
        if not isinstance(data.get("expires_at"), (int, float)):
            return {}
        return data
    except (OSError, ValueError):
        return {}


class ChatGPTPlanProvider(ModelProviderBase):
    provider = ModelProvider.OPENAI

    def __init__(self, model: str, path: Path, lock: asyncio.Lock, timeout: float) -> None:
        super().__init__(model)
        self._path = path
        self._lock = lock
        self._timeout = timeout

    def is_configured(self) -> bool:
        return bool(read_plan(self._path))

    async def _access_token(self, client: httpx.AsyncClient, rejected: str = "") -> str:
        async with self._lock:
            data = read_plan(self._path)
            if not data:
                raise ProviderAuthError("请先为 Flux 助理授权 ChatGPT 订阅")
            token = data["access_token"]
            if token != rejected and data["expires_at"] > time.time() + 60:
                return token
            if not data.get("refresh_token"):
                raise ProviderAuthError("ChatGPT 订阅授权已过期，请重新授权")
            response = await client.post(
                TOKEN_URL,
                data={
                    "grant_type": "refresh_token",
                    "client_id": data["client_id"],
                    "refresh_token": data["refresh_token"],
                    "resource": RESOURCE,
                },
            )
            if response.status_code in (400, 401, 403):
                raise ProviderAuthError("ChatGPT 订阅授权已失效，请重新授权")
            if response.is_error:
                raise ProviderUnavailableError("暂时无法刷新 ChatGPT 订阅授权")
            updated = response.json()
            token = updated.get("access_token")
            scope = updated.get("scope", data["scope"])
            expires_in = updated.get("expires_in")
            if (
                not token
                or PLAN_SCOPE not in scope.split()
                or not isinstance(expires_in, (int, float))
                or expires_in <= 0
            ):
                raise ProviderAuthError("ChatGPT 未授予订阅模型的使用权限")
            data.update(access_token=token, expires_at=time.time() + expires_in, scope=scope)
            data["refresh_token"] = updated.get("refresh_token") or data["refresh_token"]
            write_private_json(self._path, data)
            return token

    async def _deltas(self, messages: list[ChatMessage]) -> AsyncIterator[str]:
        payload = {
            "model": self.model_name,
            "store": False,
            "stream": True,
            "instructions": "\n\n".join(m.content for m in messages if m.role == "system"),
            "input": [
                {"role": m.role, "content": m.content}
                for m in messages
                if m.role in {"user", "assistant"}
            ],
            "tools": [],
        }
        rejected = ""
        try:
            async with httpx.AsyncClient(timeout=self._timeout, trust_env=False) as client:
                for _ in range(2):
                    token = await self._access_token(client, rejected)
                    headers = {"Authorization": f"Bearer {token}", "User-Agent": "Flux/1.0"}
                    async with client.stream(
                        "POST", f"{RESOURCE}/responses", headers=headers, json=payload
                    ) as response:
                        if response.status_code == 401:
                            rejected = token
                            continue
                        if response.status_code == 403:
                            raise ProviderAuthError("ChatGPT 订阅没有该模型的访问权限")
                        if response.status_code == 429:
                            raise ProviderRateLimitedError("ChatGPT 订阅额度或请求频率已达上限")
                        if response.is_error:
                            raise ProviderUnavailableError(
                                f"ChatGPT 订阅请求失败（HTTP {response.status_code}）"
                            )
                        async for line in response.aiter_lines():
                            if not line.startswith("data: "):
                                continue
                            if line[6:] == "[DONE]":
                                break
                            event = json.loads(line[6:])
                            kind = event.get("type")
                            if kind == "response.output_text.delta" and event.get("delta"):
                                yield event["delta"]
                            elif kind == "response.completed":
                                if event.get("response", {}).get("status") == "completed":
                                    return
                                break
                            elif kind in {"response.failed", "response.incomplete", "error"}:
                                break
                        raise ProviderUnavailableError("ChatGPT 订阅回复在完成前中断")
        except (httpx.HTTPError, ValueError) as exc:
            raise ProviderUnavailableError("无法连接 ChatGPT 订阅推理服务") from exc
        raise ProviderAuthError("ChatGPT 订阅授权已失效，请重新授权")

    async def stream(self, messages: list[ChatMessage], **kwargs: Any) -> AsyncIterator[str]:
        async for delta in self._deltas(messages):
            yield delta

    async def chat(self, messages: list[ChatMessage], **kwargs: Any) -> ChatResult:
        started = time.monotonic()
        content = "".join([delta async for delta in self._deltas(messages)])
        return ChatResult(
            content,
            self.provider,
            self.model_name,
            TokenUsage(),
            int((time.monotonic() - started) * 1000),
        )
