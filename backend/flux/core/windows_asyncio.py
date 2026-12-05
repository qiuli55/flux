"""Keep the Windows desktop listener open when a pending client disconnects."""

from __future__ import annotations

import asyncio
from asyncio.windows_events import IocpProactor
from collections.abc import Awaitable, Callable
from socket import socket
from typing import Any

# AcceptEx can complete with ERROR_NETNAME_DELETED if the peer resets early.
# CPython 3.12 closes the listening socket when that error reaches _start_serving.
_DISCONNECTED_PEER = {64, 10053, 10054}


async def _accept(
    listener: socket,
    accept_once: Callable[[socket], Awaitable[tuple[socket, tuple]]],
) -> tuple[socket, tuple]:
    while True:
        try:
            return await accept_once(listener)
        except OSError as exc:
            if listener.fileno() < 0 or getattr(exc, "winerror", None) not in _DISCONNECTED_PEER:
                raise
            exc._flux_retried_desktop_accept = True
            await asyncio.sleep(0)


def _handle_loop_exception(loop: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
    # CPython's AcceptEx cleanup task can report the same exception as the
    # retried future. Preserve errors from every other task or failed accept.
    task = context.get("future")
    if (
        context.get("message") == "Task exception was never retrieved"
        and getattr(context.get("exception"), "_flux_retried_desktop_accept", False)
        and isinstance(task, asyncio.Task)
        and getattr(task.get_coro(), "__qualname__", None)
        == "IocpProactor.accept.<locals>.accept_coro"
    ):
        return
    loop.default_exception_handler(context)


class DesktopIocpProactor(IocpProactor):
    def accept(self, listener):
        # Keep Proactor pipe and subprocess support for Agent and IDE integrations.
        return self._loop.create_task(_accept(listener, super().accept))


def desktop_event_loop() -> asyncio.AbstractEventLoop:
    loop = asyncio.ProactorEventLoop(DesktopIocpProactor())
    loop.set_exception_handler(_handle_loop_exception)
    return loop
