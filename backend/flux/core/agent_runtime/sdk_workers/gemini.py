"""Gemini conversation worker. Google Gen AI SDK only, no shell or host tools."""

from __future__ import annotations

import os
from urllib.parse import urlsplit

from flux.errors import ConfigurationError


async def run(request, emit):
    if request.get("permission_mode") not in {"normal", "plan"}:
        raise ConfigurationError("Gemini 对话仅支持正常和只读模式")
    channel = request.get("channel")
    model = str(request.get("model") or "").strip()
    if not model:
        raise ConfigurationError("请选择 Gemini 模型")
    if channel is not None:
        url = str(channel.get("base_url") or "").rstrip("/")
        parsed = urlsplit(url)
        if (
            channel.get("provider") != "gemini"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
            or not (
                parsed.scheme == "https"
                or parsed.scheme == "http"
                and parsed.hostname == "127.0.0.1"
            )
        ):
            raise ConfigurationError("Gemini 需要兼容的安全端点")
        key = channel.get("api_key")
    else:
        url = "https://generativelanguage.googleapis.com"
        key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not key:
        raise ConfigurationError("Gemini 需要内置模型或本人 API 密钥")
    from google import genai

    parts = []
    done = False
    try:
        async with genai.Client(
            api_key=key,
            vertexai=False,
            http_options={
                "base_url": url,
                "api_version": "v1beta",
                "retry_options": {"attempts": 1},
            },
        ).aio as client:
            stream = await client.models.generate_content_stream(
                model=model, contents=request["instruction"]
            )
            async for chunk in stream:
                if chunk.text:
                    parts.append(chunk.text)
                    await emit("message", {"delta": chunk.text})
                for choice in chunk.candidates or []:
                    if choice.finish_reason:
                        if choice.finish_reason != "STOP":
                            raise ConfigurationError("Gemini 输出被中止")
                        done = True
    except ConfigurationError:
        raise
    except Exception:
        raise ConfigurationError("Gemini 请求失败，请检查模型协议与额度") from None
    if not done or not parts:
        raise ConfigurationError("Gemini 未返回完整正文")
    return {"session_id": "", "text": "".join(parts)}
