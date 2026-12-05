"""Keep the Windows desktop listener open when a pending client disconnects."""

from __future__ import annotations

import asyncio
from asyncio.windows_events import IocpProactor
from collections.abc import Awaitable, Callable
from socket import socket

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
            await asyncio.sleep(0)


class DesktopIocpProactor(IocpProactor):
    def accept(self, listener):
        # Keep Proactor pipe and subprocess support for Agent and IDE integrations.
        return self._loop.create_task(_accept(listener, super().accept))


def desktop_event_loop() -> asyncio.AbstractEventLoop:
    return asyncio.ProactorEventLoop(DesktopIocpProactor())
