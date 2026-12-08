"""Stdout is a bidirectional NDJSON event pipe. SDK logs stay out of Flux output."""

from __future__ import annotations

import asyncio
import importlib
import inspect
import json
import os
import sys
import uuid
from collections.abc import Awaitable, Callable
from contextlib import suppress
from typing import Any

from flux.core.context.projection import redact_assistant_text

ApprovalRequester = Callable[[dict[str, Any]], Awaitable[tuple[bool, str]]]


def _extract_secrets(request: dict[str, Any]) -> tuple[str, ...]:
    channel = request.get("channel") or {}
    mcp = request.get("mcp") or {}
    flux_mcp = mcp.get("flux") if isinstance(mcp, dict) else None
    headers = flux_mcp.get("headers") if isinstance(flux_mcp, dict) else None
    auth_header = headers.get("Authorization") if isinstance(headers, dict) else ""
    mcp_token = auth_header.removeprefix("Bearer ").strip() if isinstance(auth_header, str) else ""
    return tuple(
        token
        for token in (
            channel.get("api_key") if isinstance(channel, dict) else None,
            mcp_token,
            os.environ.get("CURSOR_API_KEY"),
            os.environ.get("FLUX_COPILOT_GITHUB_TOKEN"),
            os.environ.get("FLUX_OPENCODE_GO_API_KEY"),
        )
        if isinstance(token, str) and token
    )


async def _read_line_async(stream: Any) -> bytes:
    return await asyncio.to_thread(stream.readline)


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

        pending_approvals: dict[str, asyncio.Future[tuple[bool, str]]] = {}
        reader_task: asyncio.Task[None] | None = None
        worker_task: asyncio.Task[Any] | None = None

        async def request_approval(
            payload: dict[str, Any], *, timeout: float = 300.0
        ) -> tuple[bool, str]:
            req_id = uuid.uuid4().hex[:12]
            loop = asyncio.get_running_loop()
            future: asyncio.Future[tuple[bool, str]] = loop.create_future()
            pending_approvals[req_id] = future
            packet("approval_request", {**payload, "id": req_id})
            try:
                return await asyncio.wait_for(future, timeout=timeout)
            except TimeoutError:
                return False, "审批等待超时，已按安全策略拒绝"
            finally:
                pending_approvals.pop(req_id, None)

        async def stdin_pump() -> None:
            nonlocal worker_task
            while True:
                raw = await _read_line_async(sys.stdin.buffer)
                if not raw:
                    # 宿主关闭管道时，所有未决审批一律 fail-closed 拒绝
                    for fut in list(pending_approvals.values()):
                        if not fut.done():
                            fut.set_result((False, "宿主连接已关闭"))
                    break
                try:
                    msg = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(msg, dict):
                    continue
                msg_type = msg.get("type")
                data = msg.get("data") if isinstance(msg.get("data"), dict) else {}
                if msg_type == "approval_response":
                    req_id = str(data.get("id") or "")
                    fut = pending_approvals.get(req_id)
                    if fut is not None and not fut.done():
                        fut.set_result((bool(data.get("allow")), str(data.get("reason") or "")))
                elif msg_type == "cancel" and worker_task is not None and not worker_task.done():
                    worker_task.cancel()

        try:
            first_line = await _read_line_async(sys.stdin.buffer)
            if not first_line:
                raise ValueError("SDK 执行请求为空")
            parsed = json.loads(first_line)
            if not isinstance(parsed, dict):
                raise ValueError("SDK 执行请求格式无效")
            # 兼容新协议 {"type":"start","data":{...}} 与旧协议裸请求对象
            if parsed.get("type") == "start" and isinstance(parsed.get("data"), dict):
                request = parsed["data"]
            else:
                request = parsed

            secret_literals = _extract_secrets(request)
            worker = importlib.import_module(f"{__package__}.{sys.argv[1]}")
            reader_task = asyncio.create_task(stdin_pump(), name="sdk-worker-stdin")

            sig = inspect.signature(worker.run)
            if "request_approval" in sig.parameters:
                coro = worker.run(request, emit, request_approval=request_approval)
            else:
                coro = worker.run(request, emit)
            worker_task = asyncio.create_task(coro, name="sdk-worker-run")
            result = await worker_task
            packet("result", result)
        except asyncio.CancelledError:
            packet("error", {"message": "本轮执行已取消"})
            return 1
        except (ValueError, RuntimeError) as exc:
            packet("error", {"message": redact_assistant_text(secret_literals, str(exc))[:240]})
            return 1
        except Exception:
            packet("error", {"message": "SDK 执行失败，请检查节点上的 SDK、模型与登录配置"})
            return 1
        finally:
            if reader_task is not None and not reader_task.done():
                reader_task.cancel()
                with suppress(asyncio.CancelledError):
                    await reader_task
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
