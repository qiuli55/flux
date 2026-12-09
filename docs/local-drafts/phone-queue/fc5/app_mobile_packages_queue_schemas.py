"""任务队列接口的请求体。"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class TaskCreateIn(BaseModel):
    """建任务；`client_operation_id` 也可以只放在 `Idempotency-Key` 头里。"""

    client_operation_id: str | None = None
    kind: str
    title: str
    params: dict[str, Any] | None = None
    blob_ids: list[str] = Field(default_factory=list)
    target_device_id: str | None = None


class ClaimIn(BaseModel):
    """电脑领取任务；首版只支持一次领一个。"""

    kinds: list[str] = Field(default_factory=list)
    max: int = 1


class HeartbeatIn(BaseModel):
    stage: str | None = None
    progress: int | None = None


class CompleteIn(BaseModel):
    result: dict[str, Any] = Field(default_factory=dict)


class FailIn(BaseModel):
    error_code: str
    error_message: str | None = None
    retryable: bool = False


class CancelAckIn(BaseModel):
    note: str | None = None


__all__ = [
    "TaskCreateIn",
    "ClaimIn",
    "HeartbeatIn",
    "CompleteIn",
    "FailIn",
    "CancelAckIn",
]
