"""Stdout is a bidirectional NDJSON event pipe. SDK logs stay out of Flux output."""

from __future__ import annotations

import asyncio
import contextlib
import importlib
import inspect
import json
import os
import sys
import threading
import uuid
from collections.abc import Awaitable, Callable
from contextlib import suppress
from typing import Any

from flux.core.context.projection import redact_assistant_text
from flux.errors import AIOSError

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
            os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"),
            os.environ.get("CURSOR_API_KEY"),
            os.environ.get("FLUX_COPILOT_GITHUB_TOKEN"),
            os.environ.get("FLUX_OPENCODE_GO_API_KEY"),
        )
        if isinstance(token, str) and token
    )


class _StdinReader:
    """Daemon-thread line reader for the host pipe.

    Two problems make the obvious implementations unusable here:

    - `asyncio.to_thread(sys.stdin.buffer.readline)` is not interruptible. When
      the host keeps stdin open the executor thread stays blocked and
      `concurrent.futures` joins it at interpreter shutdown, so the worker never
      exits after sending its terminal packet (observed as a 600s idle timeout).
    - blocking `sys.stdin.buffer.readline()` on a daemon thread holds the
      buffered reader's lock; CPython then aborts at shutdown with
      `Fatal Python error: _enter_buffered_busy` while the buffer is finalized.

    Reading the raw descriptor with `os.read` keeps the pipe off the executor
    and holds no Python IO lock, so the worker can exit immediately after a
    result/error packet without hanging or aborting.
    """

    def __init__(self, stream: Any) -> None:
        self._loop = asyncio.get_running_loop()
        self._fd = stream.fileno()
        self._queue: asyncio.Queue[bytes | None] = asyncio.Queue()
        threading.Thread(target=self._pump, name="sdk-worker-stdin", daemon=True).start()

    def _deliver(self, item: bytes | None) -> None:
        # 宿主已收尾、事件循环已关闭时无需再投递
        with contextlib.suppress(RuntimeError):
            self._loop.call_soon_threadsafe(self._queue.put_nowait, item)

    def _pump(self) -> None:
        pending = b""
        try:
            while chunk := os.read(self._fd, 65536):
                pending += chunk
                while (index := pending.find(b"\n")) >= 0:
                    line, pending = pending[: index + 1], pending[index + 1 :]
                    self._deliver(line)
        except Exception:  # noqa: BLE001 - 管道异常按 EOF 处理
            pass
        finally:
            if pending:
                self._deliver(pending)
            self._deliver(None)

    async def readline(self) -> bytes:
        line = await self._queue.get()
        return line or b""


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

        stdin = _StdinReader(sys.stdin.buffer)
        pending_approvals: dict[str, asyncio.Future[tuple[bool, str]]] = {}
        reader_task: asyncio.Task[None] | None = None
        worker_task: asyncio.Task[Any] | None = None
        yield_to_followup = threading.Event()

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
            except (asyncio.TimeoutError, TimeoutError):
                return False, "审批等待超时，已按安全策略拒绝"
            finally:
                pending_approvals.pop(req_id, None)

        async def stdin_pump() -> None:
            nonlocal worker_task
            while True:
                raw = await stdin.readline()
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
                elif msg_type == "yield_to_followup":
                    yield_to_followup.set()
                elif msg_type == "cancel" and worker_task is not None and not worker_task.done():
                    worker_task.cancel()

        try:
            first_line = await stdin.readline()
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
            options = {}
            if "request_approval" in sig.parameters:
                options["request_approval"] = request_approval
            if "yield_to_followup" in sig.parameters:
                options["yield_to_followup"] = yield_to_followup
            coro = worker.run(request, emit, **options)
            worker_task = asyncio.create_task(coro, name="sdk-worker-run")
            result = await worker_task
            packet("result", result)
        except asyncio.CancelledError:
            packet("error", {"message": "本轮执行已取消"})
            return 1
        except (ValueError, RuntimeError, AIOSError) as exc:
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
