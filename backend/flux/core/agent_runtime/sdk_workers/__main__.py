"""Stdout is a JSON event pipe. SDK logs and exceptions stay out of Flux output."""

from __future__ import annotations

import asyncio
import importlib
import json
import os
import sys
from typing import Any

from flux.core.context.projection import redact_assistant_text


async def main() -> int:
    secret_literals: tuple[str, ...] = ()
    # Keep a separate descriptor for the protocol. Native SDKs may write to fd 1 directly.
    with os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8") as protocol:
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())

        def packet(kind: str, data: dict[str, Any]) -> None:
            protocol.write(json.dumps({"type": kind, "data": data}, ensure_ascii=True) + "\n")
            protocol.flush()

        async def emit(kind: str, data: dict[str, Any]) -> None:
            packet(kind, data)

        try:
            request = json.loads(sys.stdin.buffer.read(2_097_153))
            if not isinstance(request, dict):
                raise ValueError("SDK 执行请求格式无效")
            channel = request.get("channel") or {}
            secret_literals = tuple(
                token
                for token in (
                    channel.get("api_key"),
                    os.environ.get("CURSOR_API_KEY"),
                    os.environ.get("FLUX_COPILOT_GITHUB_TOKEN"),
                )
                if isinstance(token, str) and token
            )
            worker = importlib.import_module(f"{__package__}.{sys.argv[1]}")
            result = await worker.run(request, emit)
            packet("result", result)
        except (ValueError, RuntimeError) as exc:
            packet("error", {"message": redact_assistant_text(secret_literals, str(exc))[:240]})
            return 1
        except Exception:
            packet("error", {"message": "SDK 执行失败，请检查节点上的 SDK、模型与登录配置"})
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
