"""Relay user-funded New API runs through the authenticated account cloud."""

import asyncio
import hmac
import json
import re
import uuid

import httpx

from flux.cloud.memory_sync import load_device_credentials
from flux.core.commerce.local_adapter import LocalModelAdapter, _respond, _sse_head, _write_raw
from flux.errors import ConfigurationError, ProviderError

# 内置模型目录当前只开放国模；外部网关模型暂不进入 Flux。
DOMESTIC_MODEL_PREFIXES = (
    "deepseek-",
    "glm-",
    "kimi-",
    "mimo-",
    "minimax-",
    "qwen",
    "seed-",
    "step-",
)


def is_domestic_model(model: object) -> bool:
    return isinstance(model, str) and model.strip().lower().startswith(DOMESTIC_MODEL_PREFIXES)


def connection(settings):
    credentials = load_device_credentials(settings.device_credentials_path)
    cloud = str(settings.cloud_base_url).rstrip("/")
    if not credentials or not cloud.startswith("https://"):
        raise ConfigurationError("个人网关需要已绑定的 HTTPS 账号云")
    return (
        f"{cloud}/api/devices/{credentials.device_id}/newapi",
        {"Authorization": "Bearer " + credentials.token},
    )


async def personal_catalog(settings):
    url, headers = connection(settings)
    try:
        async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
            response = await client.get(url + "/models", headers=headers)
            response.raise_for_status()
            return [
                item
                for item in response.json()["items"]
                if isinstance(item, dict) and is_domestic_model(item.get("model_id"))
            ]
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise ProviderError("网关模型目录不可用，请检查账号绑定") from None


async def personal_permit(
    settings, *, model: str, price_version: str, client_message_id: str
) -> str:
    """Authorize a server-created team turn with the node-owned device credential."""
    url, headers = connection(settings)
    try:
        async with httpx.AsyncClient(timeout=15, trust_env=False) as client:
            response = await client.post(
                url + "/permit",
                headers=headers,
                json={
                    "model": model,
                    "price_version": price_version,
                    "client_message_id": client_message_id,
                },
            )
            response.raise_for_status()
            grant_id = response.json()["grant_id"]
            if not isinstance(grant_id, str) or not grant_id.startswith("na_"):
                raise ValueError("invalid grant")
            return grant_id
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        raise ProviderError("团队子任务授权失败，请检查个人网关绑定") from None


class PersonalAdapter(LocalModelAdapter):
    """Only the node sees the device credential. The SDK gets a disposable local bearer."""

    def __init__(self, *, settings, **kwargs):
        super().__init__(**kwargs)
        self._settings = settings

    async def open(self):
        binding = await super().open()
        if self._scope.wire_api in {"messages", "gemini"}:
            binding.base_url = binding.base_url.removesuffix("/v1")
            binding.provider = "anthropic" if self._scope.wire_api == "messages" else "gemini"
        return binding

    def _allowed_path(self, path):
        wire = self._scope.wire_api
        if path == "/healthz":
            return True
        if wire == "gemini":
            model = self._scope.model
            return bool(re.fullmatch(r"[a-zA-Z0-9_.-]+", model)) and path in {
                f"/{api}/models/{model}:streamGenerateContent" for api in ("v1beta", "v1")
            }
        return path == {
            "messages": "/v1/messages",
            "responses": "/v1/responses",
            "chat": "/v1/chat/completions",
        }.get(wire)

    def _authorized(self, headers):
        name = {"messages": "x-api-key", "gemini": "x-goog-api-key"}.get(self._scope.wire_api)
        if name and name in headers:
            return bool(self._token) and hmac.compare_digest(
                headers[name].encode(), self._token.encode()
            )
        return super()._authorized(headers)

    async def _relay(self, writer: asyncio.StreamWriter, payload: dict) -> None:
        wire = self._scope.wire_api
        if wire == "gemini":
            payload.setdefault("model", self._scope.model)
            payload.setdefault("stream", True)
        if payload.get("model") != self._scope.model or payload.get("stream") is not True:
            await _respond(writer, 400, {"error": "model_or_stream_mismatch"})
            return
        url, headers = connection(self._settings)
        headers.update(
            {
                "X-Flux-Wire": wire,
                "X-Flux-Permit": self._grant_ref,
                "X-Flux-Run": self._scope.run_id,
                "X-Flux-Message": self._scope.client_message_id,
            }
        )
        logical_id = "req_" + uuid.uuid4().hex
        self._step += 1
        if self._on_dispatch:
            await self._on_dispatch(logical_id, self._step)
        self._dispatched.add(logical_id)
        started = finished = False
        try:
            async with (
                httpx.AsyncClient(timeout=250, trust_env=False) as client,
                client.stream("POST", url + "/chat", headers=headers, json=payload) as response,
            ):
                if response.status_code != 200 or not response.headers.get(
                    "content-type", ""
                ).startswith("text/event-stream"):
                    status = (
                        response.status_code
                        if response.status_code in (401, 402, 403, 429)
                        else 502
                    )
                    detail = ""
                    try:
                        raw = await response.aread()
                        data = json.loads(raw.decode("utf-8", errors="replace"))
                        if isinstance(data, dict):
                            error = data.get("error")
                            if isinstance(error, dict):
                                detail = str(error.get("message") or "")
                            else:
                                detail = str(data.get("message") or data.get("detail") or "")
                    except (ValueError, TypeError):
                        detail = ""
                    await _respond(
                        writer,
                        status,
                        {
                            "error": {
                                "message": (
                                    f"网关请求失败（HTTP {response.status_code}）："
                                    f"{detail[:600] or '上游未提供错误说明'}"
                                )
                            }
                        },
                    )
                    return
                await _write_raw(writer, _sse_head())
                started = True
                async for line in response.aiter_lines():
                    if self._closed:
                        return
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        if finished:
                            await _write_raw(writer, b"data: [DONE]\n\n")
                            return
                        break
                    chunk = json.loads(data)
                    if not isinstance(chunk, dict) or chunk.get("error"):
                        break
                    if wire != "chat":
                        event = chunk.get("type", "")
                        if wire == "gemini":
                            terminal = any(
                                c.get("finishReason")
                                for c in chunk.get("candidates", [])
                                if isinstance(c, dict)
                            )
                            prefix = ""
                        else:
                            if (
                                not isinstance(event, str)
                                or not re.fullmatch("[a-zA-Z0-9_.-]+", event)
                                or event in {"error", "response.failed", "response.incomplete"}
                            ):
                                break
                            terminal = event == (
                                "message_stop" if wire == "messages" else "response.completed"
                            )
                            prefix = f"event: {event}\n"
                        await _write_raw(writer, (prefix + "data: " + data + "\n\n").encode())
                        if terminal:
                            return
                        continue
                    if any(
                        c.get("finish_reason") in ("stop", "tool_calls", "length", "content_filter")
                        for c in chunk.get("choices") or []
                    ):
                        finished = True
                    await _write_raw(writer, ("data: " + data + "\n\n").encode())
        except (httpx.HTTPError, ValueError):
            pass
        if started:
            await self._stream_error(writer, wire, "interrupted")
        else:
            await _respond(writer, 502, {"error": {"message": "网关连接失败"}})
