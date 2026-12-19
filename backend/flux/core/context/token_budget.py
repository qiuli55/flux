"""Count rendered input, reserving room for tools, runtime framing and output."""

import asyncio
import math
import re
from dataclasses import dataclass
from functools import lru_cache

from flux.errors import ValidationError
from flux.models.api_key import ApiKey


@lru_cache(maxsize=2)
def _encoding(name):
    import tiktoken

    return tiktoken.get_encoding(name)


@dataclass(frozen=True)
class TokenCounter:
    window: int
    encoding: object | None = None
    source: str = "default"

    def count(self, text):
        if self.encoding:
            return len(self.encoding.encode_ordinary(text))
        # Explicitly estimated. Count ASCII words in short groups, CJK separately.
        return sum(
            math.ceil(len(part) / 3) if part.isascii() else math.ceil(len(part.encode()) / 2)
            for part in re.findall(r"[A-Za-z0-9_]+|[^A-Za-z0-9_]", text)
        )

    def allowance(self, fixed):
        room = (
            self.window
            - min(16384, self.window // 4)
            - min(8192, self.window // 8)
            - self.count(fixed)
        )
        if not self.encoding:
            room = int(room * 0.8)
        if room <= 0:
            raise ValidationError(
                f"当前指令与预留空间超过 {self.window:,} Token，请缩短指令或调整模型上下文"
            )
        return room


async def for_task(container, task):
    if not getattr(task, "api_key_id", None):
        return TokenCounter(256_000)
    async with container.session_factory() as s:
        key = await s.get(ApiKey, task.api_key_id)
        if not key:
            return TokenCounter(256_000)
        model = task.model or next(iter(key.models or []), "")
        info = (key.model_catalog or {}).get(model, {})
        profile = (key.model_configurations or {}).get(model, {})
    window = profile.get("context_tokens") or info.get("max_tokens")
    source = "manual" if profile.get("context_tokens") else "provider" if window else "default"
    window = window or 256_000
    if info.get("max_tokens") and window > info["max_tokens"]:
        raise ValidationError(f"{model}：配置 {window:,} Token 超过模型上限 {info['max_tokens']:,}")
    name = profile.get("tokenizer", "auto")
    if name == "auto" and key.provider == "openai":
        if model.startswith(("gpt-4o", "gpt-4.1", "gpt-5", "o1", "o3", "o4")):
            name = "o200k_base"
        elif model.startswith(("gpt-4", "gpt-3.5")):
            name = "cl100k_base"
    encoding = None
    if name in ("o200k_base", "cl100k_base"):
        try:
            encoding = await asyncio.wait_for(asyncio.to_thread(_encoding, name), 5)
        except Exception:
            # Optional dictionary unavailable or offline. Never send text to a tokenizer API.
            encoding = None
    return TokenCounter(window, encoding, source)
