"""Optional model metadata. Unknown capabilities remain unknown; never guess from an ID."""

import json
import re
from typing import Literal

import httpx
from pydantic import BaseModel, Field

from flux.errors import BadRequestError


class Profile(BaseModel):
    context_tokens: int | None = Field(None, ge=1, le=100_000_000)
    thinking: Literal["", "none", "low", "medium", "high"] = ""
    inputs: list[Literal["text", "image", "audio", "video", "file"]] = Field(
        default_factory=list, max_length=5
    )
    tokenizer: Literal["auto", "o200k_base", "cl100k_base"] = "auto"


def parse_catalog(data):
    if not isinstance(data, dict):
        raise ValueError
    rows = data.get("data", data.get("models"))
    if not isinstance(rows, list):
        raise ValueError
    result = {}
    for row in rows[:1000]:
        if not isinstance(row, dict):
            continue
        name = row.get("id") or row.get("name")
        if not isinstance(name, str) or not re.fullmatch(r"[\w./:@+-]{1,180}", name):
            continue
        name = name.removeprefix("models/")
        limit = next(
            (
                row.get(k)
                for k in (
                    "context_length",
                    "context_window",
                    "max_context_tokens",
                    "max_input_tokens",
                    "inputTokenLimit",
                    "max_input_length",
                )
                if type(row.get(k)) is int and 0 < row[k] <= 100_000_000
            ),
            None,
        )
        arch = row.get("architecture")
        inputs = (
            row.get("input_modalities")
            or row.get("inputModalities")
            or (arch.get("input_modalities") if isinstance(arch, dict) else None)
        )
        modes = [
            v
            for v in ("text", "image", "audio", "video", "file")
            if isinstance(inputs, list) and v in inputs
        ]
        levels = row.get("reasoning_efforts")
        supported = row.get("supports_reasoning", row.get("thinking"))
        if isinstance(supported, dict):
            supported = supported.get("supported")
        params = row.get("supported_parameters")
        if isinstance(params, list) and ("reasoning" in params or "reasoning_effort" in params):
            supported = True
        result[name] = dict(
            max_tokens=limit,
            inputs=modes,
            thinking=supported if type(supported) is bool else None,
            levels=[
                v for v in ("low", "medium", "high") if isinstance(levels, list) and v in levels
            ],
        )
    return result


def validate_profiles(models, profiles, catalog):
    errors = []
    for model, profile in profiles.items():
        if model not in models:
            errors.append(f"{model}：未加入模型列表")
            continue
        info = catalog.get(model, {})
        limit = info.get("max_tokens")
        if limit and (profile.get("context_tokens") or 0) > limit:
            errors.append(f"{model}：上下文 {profile['context_tokens']:,} 超过上限 {limit:,} Token")
        modes = info.get("inputs")
        for mode in profile.get("inputs", []):
            if modes and mode not in modes:
                label = {
                    "image": "图片",
                    "video": "视频",
                    "audio": "音频",
                    "file": "文件",
                    "text": "文本",
                }[mode]
                errors.append(f"{model}：不支持{label}输入")
        level = profile.get("thinking")
        if level and level != "none":
            if info.get("thinking") is False:
                errors.append(f"{model}：不支持思考模式")
            elif info.get("levels") and level not in info["levels"]:
                errors.append(f"{model}：不支持 {level} 思考档位")
    if errors:
        raise BadRequestError("；".join(errors), details={"issues": errors})


async def discover(channel, transport=None):
    base = channel.base_url or channel.anthropic_base_url
    url = httpx.URL(base.rstrip("/"))
    if url.scheme != "https" or not url.host or url.userinfo or url.query or url.fragment:
        raise BadRequestError("自动读取模型需要已配置的 HTTPS 端点，不能含凭据、查询或片段")
    headers = {"Authorization": "Bearer " + channel.api_key}
    if channel.provider == "anthropic" or not channel.base_url:
        headers = {"x-api-key": channel.api_key, "anthropic-version": "2023-06-01"}
    if channel.provider == "gemini":
        headers = {"x-goog-api-key": channel.api_key}
    suffix = "/models"
    if not url.path.rstrip("/") and channel.provider in ("anthropic", "gemini", "openai"):
        suffix = ("/v1beta" if channel.provider == "gemini" else "/v1") + suffix
    try:
        async with (
            httpx.AsyncClient(
                timeout=12, follow_redirects=False, trust_env=False, transport=transport
            ) as client,
            client.stream("GET", base.rstrip("/") + suffix, headers=headers) as response,
        ):
            status = response.status_code
            if status != 200:
                reason = {
                    401: "密钥认证失败，请检查 Key",
                    403: "访问被拒绝，请检查账号和模型目录权限",
                    404: "模型目录端点不存在，请核对地址和 API 版本",
                    429: "请求受到限流，请稍后重试",
                }.get(status, "模型目录端点异常")
                raise BadRequestError(f"{reason}（HTTP {status}）")
            raw = bytearray()
            async for part in response.aiter_bytes():
                if len(raw) + len(part) > 2_000_000:
                    raise BadRequestError("模型目录过大，请手动配置")
                raw.extend(part)
            return parse_catalog(json.loads(raw))
    except httpx.TimeoutException:
        raise BadRequestError("模型目录端点请求超时") from None
    except httpx.HTTPError:
        raise BadRequestError("无法连接模型端点，请检查地址、网络和 TLS 证书") from None
    except (ValueError, UnicodeError):
        raise BadRequestError("模型目录返回格式无效，请检查端点路径或手动配置") from None
