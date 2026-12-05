"""The desktop loop retries an aborted accept and still supports Windows pipes."""

from __future__ import annotations

import asyncio
import socket
import sys
from unittest.mock import patch

import pytest


@pytest.mark.skipif(sys.platform != "win32", reason="requires Windows IOCP")
def test_desktop_listener_survives_aborted_accept() -> None:
    from asyncio.windows_events import IocpProactor

    from flux.core.windows_asyncio import desktop_event_loop

    native_accept = IocpProactor.accept
    attempts = 0

    def accept_once(proactor, listener):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            failed = asyncio.get_running_loop().create_future()
            error = OSError("disconnected during accept")
            error.winerror = 64
            failed.set_exception(error)
            return failed
        return native_accept(proactor, listener)

    async def exchange(reader, writer):
        writer.write(await reader.read(32))
        await writer.drain()
        writer.close()

    async def verify():
        listener = await asyncio.start_server(exchange, "127.0.0.1", 0, family=socket.AF_INET)
        async with listener:
            address = listener.sockets[0].getsockname()
            reader, writer = await asyncio.open_connection(*address)
            try:
                writer.write(b"still listening")
                await writer.drain()
                assert await reader.read() == b"still listening"
            finally:
                writer.close()
                await writer.wait_closed()
            child = await asyncio.create_subprocess_exec(
                sys.executable, "-c", "print('pipe works')", stdout=asyncio.subprocess.PIPE
            )
            output, _ = await child.communicate()
            assert output.strip() == b"pipe works"

    loop = desktop_event_loop()
    with patch.object(IocpProactor, "accept", accept_once):
        try:
            loop.run_until_complete(asyncio.wait_for(verify(), timeout=10))
        finally:
            loop.close()
    assert attempts >= 2
