"""桌面输入注入把 type / key / scroll 也限制在分享范围内。

这里不碰真实显示器：平台定位、激活、指针移动与注入函数全部用 monkeypatch
替换，只验证「无法确认在范围内就不注入，确认后才注入」。
"""

from __future__ import annotations

import io
import json

import pytest

from flux import desktop_input as di


def _region(kind: str = "screen", **overrides):
    region = {
        "x": 0,
        "y": 0,
        "width": 800,
        "height": 600,
        "scale_factor": 1,
        "kind": kind,
        "label": "编辑器" if kind == "window" else "",
    }
    region.update(overrides)
    return region


def _run(monkeypatch, payload: dict, platform: str = "linux") -> None:
    monkeypatch.setattr(di.sys, "stdin", io.StringIO(json.dumps(payload)))
    monkeypatch.setattr(di.sys, "platform", platform)
    di.main()


def _failure(capsys) -> str:
    data = json.loads(capsys.readouterr().out.strip())
    assert data["ok"] is False
    return str(data["message"])


def test_type_without_confirmable_target_fails_before_injection(monkeypatch, capsys):
    calls: list[str] = []
    monkeypatch.setattr(di, "_focus_at_point", lambda *_args: True)
    monkeypatch.setattr(di, "_focused_window_rect", lambda *_args: None)
    monkeypatch.setattr(di, "_linux_type", lambda text: calls.append(text))

    with pytest.raises(SystemExit):
        _run(
            monkeypatch,
            {"action": "type", "text": "hello", "region": _region()},
        )

    message = _failure(capsys)
    assert "未执行" in message
    assert "分享范围" in message
    assert calls == []


def test_type_confirmed_inside_region_injects(monkeypatch, capsys):
    calls: list[str] = []

    def focus(_platform: str, x: int, y: int) -> bool:
        # 锚点被夹紧在 800x600 范围内。
        assert 0 <= x < 800 and 0 <= y < 600
        return True

    monkeypatch.setattr(di, "_focus_at_point", focus)
    monkeypatch.setattr(di, "_focused_window_rect", lambda *_args: (0, 0, 800, 600))
    monkeypatch.setattr(di, "_linux_type", lambda text: calls.append(text))

    _run(monkeypatch, {"action": "type", "text": "hello", "region": _region()})
    assert calls == ["hello"]
    assert json.loads(capsys.readouterr().out)["ok"] is True


def test_key_target_outside_region_fails_before_injection(monkeypatch, capsys):
    calls: list[str] = []
    monkeypatch.setattr(di, "_focus_at_point", lambda *_args: True)
    # 前台窗口完全在分享范围外。
    monkeypatch.setattr(di, "_focused_window_rect", lambda *_args: (900, 0, 1200, 400))
    monkeypatch.setattr(di, "_linux_key", lambda key: calls.append(key))

    with pytest.raises(SystemExit):
        _run(monkeypatch, {"action": "key", "key": "enter", "region": _region()})

    message = _failure(capsys)
    assert "不在你分享的范围内" in message
    assert calls == []


def test_scroll_moves_pointer_to_clamped_point_inside_region(monkeypatch, capsys):
    moved: list[tuple[int, int]] = []
    scrolled: list[tuple[int, int]] = []
    monkeypatch.setattr(di, "_move_pointer", lambda _platform, x, y: moved.append((x, y)) or True)
    monkeypatch.setattr(di, "_linux_scroll", lambda dx, dy: scrolled.append((dx, dy)))

    # 越界坐标必须夹到范围内再移动指针。
    _run(
        monkeypatch,
        {
            "action": "scroll",
            "delta_x": 0,
            "delta_y": -300,
            "x": 9999,
            "y": -50,
            "region": _region(),
        },
    )

    assert moved == [(799, 0)]
    assert scrolled == [(0, -300)]
    assert json.loads(capsys.readouterr().out)["ok"] is True


def test_scroll_without_coordinates_uses_region_center(monkeypatch, capsys):
    moved: list[tuple[int, int]] = []
    monkeypatch.setattr(di, "_move_pointer", lambda _platform, x, y: moved.append((x, y)) or True)
    monkeypatch.setattr(di, "_linux_scroll", lambda *_args: None)

    _run(
        monkeypatch,
        {"action": "scroll", "delta_x": 0, "delta_y": -120, "region": _region()},
    )

    assert moved == [(400, 300)]


def test_scroll_does_not_scroll_when_pointer_cannot_be_placed(monkeypatch, capsys):
    scrolled: list[tuple[int, int]] = []
    monkeypatch.setattr(di, "_move_pointer", lambda *_args: False)
    monkeypatch.setattr(di, "_linux_scroll", lambda dx, dy: scrolled.append((dx, dy)))

    with pytest.raises(SystemExit):
        _run(
            monkeypatch,
            {"action": "scroll", "delta_x": 0, "delta_y": -120, "region": _region()},
        )

    message = _failure(capsys)
    assert "滚轮操作未执行" in message
    assert scrolled == []


def test_window_kind_fails_on_macos_without_injection(monkeypatch, capsys):
    calls: list[str] = []
    monkeypatch.setattr(di, "_mac_type", lambda text: calls.append(text))

    with pytest.raises(SystemExit):
        _run(
            monkeypatch,
            {"action": "type", "text": "hello", "region": _region("window")},
            platform="darwin",
        )

    message = _failure(capsys)
    assert "macOS" in message
    assert "分享范围" in message
    assert calls == []


def test_window_kind_requires_locate_activate_and_reconfirm(monkeypatch, capsys):
    calls: list[str] = []
    monkeypatch.setattr(di, "_window_origin_for", lambda *_args: None)
    monkeypatch.setattr(di, "_linux_type", lambda text: calls.append(text))

    with pytest.raises(SystemExit):
        _run(monkeypatch, {"action": "type", "text": "hello", "region": _region("window")})
    assert "找不到被分享的窗口" in _failure(capsys)
    assert calls == []

    # 能定位但激活失败：仍然不能注入。
    monkeypatch.setattr(di, "_window_origin_for", lambda *_args: (100, 200))
    monkeypatch.setattr(di, "_activate_window", lambda *_args: False)
    with pytest.raises(SystemExit):
        _run(monkeypatch, {"action": "type", "text": "hello", "region": _region("window")})
    assert "无法激活" in _failure(capsys)
    assert calls == []

    # 定位、激活、再次确认都成功后才注入。
    monkeypatch.setattr(di, "_activate_window", lambda *_args: True)
    _run(monkeypatch, {"action": "type", "text": "hello", "region": _region("window")})
    assert calls == ["hello"]
    assert json.loads(capsys.readouterr().out)["ok"] is True


def test_click_window_is_clamped_then_translated_and_not_extra_activated(monkeypatch, capsys):
    clicked: list[tuple[int, int, str]] = []
    activated: list[str] = []
    monkeypatch.setattr(di, "_window_origin_for", lambda *_args: (100, 200))
    monkeypatch.setattr(
        di, "_activate_window", lambda _platform, label: activated.append(label) or True
    )
    monkeypatch.setattr(di, "_linux_click", lambda x, y, button: clicked.append((x, y, button)))

    _run(
        monkeypatch,
        {
            "action": "click",
            "x": 9999,
            "y": -10,
            "button": "left",
            "region": _region("window"),
        },
    )

    # 坐标先夹紧到 799/0，再按窗口原点换算；点击路径不做额外激活。
    assert clicked == [(899, 200, "left")]
    assert activated == []


def test_missing_region_fails_clearly(monkeypatch, capsys):
    with pytest.raises(SystemExit):
        _run(monkeypatch, {"action": "type", "text": "hello"})

    message = _failure(capsys)
    assert "没有可用的分享范围" in message
