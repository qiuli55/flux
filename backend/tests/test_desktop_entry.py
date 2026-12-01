"""desktop_entry 的两种模式：服务模式与 --desktop-input 注入模式。"""

from __future__ import annotations

import pytest

import desktop_entry


def test_desktop_input_mode_does_not_require_a_port() -> None:
    args = desktop_entry.parse_args(["--desktop-input"])
    assert args.desktop_input is True
    assert args.port is None


def test_service_mode_still_requires_a_port() -> None:
    with pytest.raises(SystemExit):
        desktop_entry.main([])
    with pytest.raises(SystemExit):
        desktop_entry.main(["--port", "70000"])


def test_desktop_input_skips_migration_and_server(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []

    monkeypatch.setattr(desktop_entry, "run_desktop_input", lambda: calls.append("input"))

    def fail_serve(_port: int) -> None:
        raise AssertionError("--desktop-input 不能启动 uvicorn / 迁移数据库")

    monkeypatch.setattr(desktop_entry, "serve", fail_serve)
    desktop_entry.main(["--desktop-input"])
    assert calls == ["input"]


def test_service_mode_does_not_run_desktop_input(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[int] = []

    def fail_input() -> None:
        raise AssertionError("服务模式不能执行桌面输入注入")

    monkeypatch.setattr(desktop_entry, "run_desktop_input", fail_input)
    monkeypatch.setattr(desktop_entry, "serve", lambda port: calls.append(port))
    desktop_entry.main(["--port", "8123"])
    assert calls == [8123]
