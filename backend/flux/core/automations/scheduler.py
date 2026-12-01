"""进程内自动化调度器（R6）。

不借用 Supervisor 工单或旧调度器：一个 asyncio 循环按 ``next_run_at`` 找到到期自动化，
交给 ``AutomationService.run_due``；后端启动时先跑一次对账，过期的不补跑每一拍。
测试可直接调用 ``on_startup_reconcile()`` / ``tick()`` / ``compute_next_run()``。
"""

from __future__ import annotations

import asyncio
import contextlib
from datetime import datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# Windows 无系统 IANA 时区库，``zoneinfo`` 依赖 ``tzdata`` 包提供时区数据（含 UTC 等）。
# 显式引入让该运行时依赖不被视为未使用；有系统时区库的平台即使缺包也不影响解析。
try:  # pragma: no cover - 分支取决于运行平台是否自带系统时区库
    import tzdata  # noqa: F401
except ModuleNotFoundError:  # pragma: no cover
    tzdata = None

from flux.errors import ValidationError
from flux.logging import get_logger

logger = get_logger(__name__)

#: 每周几的合法取值：0-6（0=周一）或 mon-sun。
_WEEKDAY_NAMES = {
    "mon": 0,
    "tue": 1,
    "wed": 2,
    "thu": 3,
    "fri": 4,
    "sat": 5,
    "sun": 6,
}


def parse_timezone(name: str | None) -> ZoneInfo:
    value = str(name or "UTC").strip() or "UTC"
    try:
        return ZoneInfo(value)
    except ZoneInfoNotFoundError as exc:
        raise ValidationError(
            f"未知的时区：{value}（请使用 IANA 名称，例如 Asia/Shanghai）",
            details={"timezone": value},
        ) from exc


def local_timezone_name() -> str:
    """创建自动化时默认使用的本机 IANA 时区（拿不到时退回 UTC，不臆造偏移名）。"""
    import os
    from pathlib import Path

    candidate = os.environ.get("TZ", "").strip()
    if candidate:
        try:
            parse_timezone(candidate)
            return candidate
        except ValidationError:
            pass
    try:
        text = Path("/etc/timezone").read_text(encoding="utf-8").strip()
        if text:
            parse_timezone(text)
            return text
    except OSError:
        pass
    try:
        link = Path("/etc/localtime").resolve()
        marker = "zoneinfo/"
        if marker in str(link):
            value = str(link).split(marker, 1)[1]
            parse_timezone(value)
            return value
    except OSError:
        pass
    return "UTC"


def _parse_weekday(value: Any) -> int:
    if isinstance(value, bool):
        raise ValidationError("weekday 必须是 0-6 或 mon-sun", details={"weekday": value})
    if isinstance(value, int) and 0 <= value <= 6:
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if text in _WEEKDAY_NAMES:
            return _WEEKDAY_NAMES[text]
        if text.isdigit() and 0 <= int(text) <= 6:
            return int(text)
    raise ValidationError("weekday 必须是 0-6（0=周一）或 mon-sun", details={"weekday": value})


def normalize_schedule(raw: dict[str, Any] | None) -> dict[str, Any] | None:
    """校验并规整定时规则；manual 可为 None。"""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValidationError("schedule 必须是对象", details={"field": "schedule"})
    kind = str(raw.get("kind") or "").strip().lower()
    if kind not in {"daily", "weekdays", "weekly"}:
        raise ValidationError(
            "schedule.kind 必须是 daily / weekdays / weekly",
            details={"kind": raw.get("kind")},
        )
    text = str(raw.get("time") or "").strip()
    try:
        hour_text, minute_text = text.split(":", 1)
        hour, minute = int(hour_text), int(minute_text)
        if not (0 <= hour <= 23 and 0 <= minute <= 59):
            raise ValueError
    except (ValueError, AttributeError) as exc:
        raise ValidationError(
            "schedule.time 必须是 HH:MM（24 小时制）", details={"time": raw.get("time")}
        ) from exc
    schedule: dict[str, Any] = {
        "kind": kind,
        "time": f"{hour:02d}:{minute:02d}",
    }
    if kind == "weekly":
        if raw.get("weekday") is None:
            raise ValidationError("weekly 定时必须给出 weekday", details={"field": "weekday"})
        schedule["weekday"] = _parse_weekday(raw.get("weekday"))
    return schedule


def compute_next_run(
    schedule: dict[str, Any] | None,
    timezone_name: str,
    *,
    now: datetime | None = None,
) -> datetime | None:
    """算出下一次运行时间（严格晚于 ``now``）；manual / 空规则返回 None。

    时区按自动化记录上的 IANA 名称解释，不用服务进程的本地时区覆盖。
    """
    normalized = normalize_schedule(schedule)
    if normalized is None:
        return None
    tz = parse_timezone(timezone_name)
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    local_now = current.astimezone(tz)
    hour, minute = (int(part) for part in normalized["time"].split(":"))
    candidate_day = local_now.date()
    for _ in range(8):
        candidate = datetime.combine(candidate_day, time(hour=hour, minute=minute), tzinfo=tz)
        allowed = True
        if normalized["kind"] == "weekdays":
            allowed = candidate.weekday() < 5
        elif normalized["kind"] == "weekly":
            allowed = candidate.weekday() == int(normalized["weekday"])
        if allowed and candidate > current:
            return candidate.astimezone(timezone.utc)
        candidate_day += timedelta(days=1)
    return None


class AutomationScheduler:
    """把到期自动化交给 service；真正的执行与历史记录都在 service 里。"""

    def __init__(self, service: Any, *, interval_seconds: float = 30.0) -> None:
        self._service = service
        self._interval = max(1.0, float(interval_seconds))
        self._task: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop = asyncio.Event()
            self._task = asyncio.create_task(self._loop())

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._task
            self._task = None

    async def on_startup_reconcile(self) -> int:
        """后端启动对账：过期的不补跑，写一条「后端不在线，未执行」并推到下一个未来周期。"""
        return await self._service.reconcile_missed()

    async def tick(self) -> int:
        """跑一轮到期检查；返回本轮处理的自动化条数。"""
        return await self._service.run_due()

    async def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - 单轮失败不能停掉整个调度器
                logger.exception("自动化调度 tick 失败")
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self._interval)
            except asyncio.TimeoutError:
                continue


__all__ = [
    "AutomationScheduler",
    "compute_next_run",
    "local_timezone_name",
    "normalize_schedule",
    "parse_timezone",
]
