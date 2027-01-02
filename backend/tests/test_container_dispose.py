"""Container.dispose：自动化服务关闭失败也必须完成其余清理。

aclose 可能因后台任务忽略取消而超时、或在收尾写库时抛错。dispose 用 try/finally
保证 Human PTY、终端、CLI 进程池与数据库引擎仍然被释放。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from flux.container import Container


def _recorder(calls: list[str], name: str):
    async def _call(*args, **kwargs):  # noqa: ANN002, ANN003, ANN202
        calls.append(name)

    return _call


async def test_dispose_cleans_up_even_if_automations_aclose_raises(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    async def failing_aclose(timeout: float = 5.0) -> None:  # noqa: ARG001
        calls.append("automations")
        raise RuntimeError("aclose boom")

    fake = SimpleNamespace(
        automations=SimpleNamespace(aclose=failing_aclose),
        human_pty=SimpleNamespace(shutdown=_recorder(calls, "human_pty")),
        terminal=SimpleNamespace(shutdown=_recorder(calls, "terminal")),
        code_intel=SimpleNamespace(shutdown=_recorder(calls, "code_intel")),
        completion=SimpleNamespace(shutdown=_recorder(calls, "completion")),
        supervisor_channels={},
        knowledge_embedder=SimpleNamespace(aclose=_recorder(calls, "knowledge_embedder")),
        dsh=SimpleNamespace(shutdown=_recorder(calls, "dsh")),
        github=SimpleNamespace(aclose=_recorder(calls, "github")),
        engine=SimpleNamespace(dispose=_recorder(calls, "engine")),
    )

    import flux.core.agent_runtime.runtimes.cli as cli

    monkeypatch.setattr(cli, "shutdown_cli_process_pool", _recorder(calls, "cli_process_pool"))

    # aclose 的异常继续向上抛（调用方需要知道关闭未完全成功），但清理必须全部执行。
    with pytest.raises(RuntimeError, match="aclose boom"):
        await Container.dispose(fake)  # type: ignore[arg-type]

    assert calls == [
        "automations",
        "human_pty",
        "terminal",
        "code_intel",
        "completion",
        "cli_process_pool",
        "knowledge_embedder",
        "dsh",
        "github",
        "engine",
    ]
