"""队列对象的对外 JSON 形态。"""
from __future__ import annotations

import json
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import QueueBlob, QueueTask, QueueTaskBlob, QueueTaskEvent


def iso_z(value: datetime | None) -> str | None:
    """统一输出带 Z 的 UTC 时间。"""
    if value is None:
        return None
    return value.replace(microsecond=0).isoformat() + "Z"


def loads_json(raw: str | None, default=None):
    if not raw:
        return default
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default


def blob_dict(blob: QueueBlob) -> dict:
    return {
        "blob_id": blob.blob_id,
        "file_name": blob.file_name,
        "mime": blob.mime,
        "size_bytes": blob.size_bytes,
        "sha256": blob.sha256,
        "created_at": iso_z(blob.created_at),
        "expires_at": iso_z(blob.expires_at),
        "deleted": blob.deleted_at is not None,
    }


def event_dict(event: QueueTaskEvent) -> dict:
    return {
        "at": iso_z(event.at),
        "from_status": event.from_status,
        "to_status": event.to_status,
        "actor": event.actor,
        "note": event.note,
    }


def task_blobs(db: Session, task: QueueTask) -> list[QueueBlob]:
    """按上传顺序返回任务关联的素材。"""
    return list(
        db.scalars(
            select(QueueBlob)
            .join(QueueTaskBlob, QueueTaskBlob.blob_id == QueueBlob.blob_id)
            .where(QueueTaskBlob.task_id == task.task_id)
            .order_by(QueueTaskBlob.ord, QueueTaskBlob.id)
        )
    )


def task_events(db: Session, task: QueueTask) -> list[QueueTaskEvent]:
    return list(
        db.scalars(
            select(QueueTaskEvent)
            .where(QueueTaskEvent.task_id == task.task_id)
            .order_by(QueueTaskEvent.at, QueueTaskEvent.id)
        )
    )


def task_dict(db: Session, task: QueueTask, *, detail: bool = False) -> dict:
    data = {
        "task_id": task.task_id,
        "kind": task.kind,
        "title": task.title,
        "params": loads_json(task.params_json, {}),
        "target_device_id": task.target_device_id,
        "status": task.status,
        "attempt": task.attempt,
        "max_attempts": task.max_attempts,
        "stage": task.stage,
        "progress": task.progress,
        "result": loads_json(task.result_json),
        "error": (
            {"code": task.error_code, "message": task.error_message}
            if task.error_code
            else None
        ),
        "cancel_requested": task.cancel_requested_at is not None,
        "bytes_total": task.bytes_total,
        "created_at": iso_z(task.created_at),
        "updated_at": iso_z(task.updated_at),
        "claimed_at": iso_z(task.claimed_at),
        "started_at": iso_z(task.started_at),
        "finished_at": iso_z(task.finished_at),
        "expires_at": iso_z(task.expires_at),
    }
    if detail:
        data["blobs"] = [blob_dict(blob) for blob in task_blobs(db, task)]
        data["events"] = [event_dict(event) for event in task_events(db, task)]
    return data


__all__ = [
    "iso_z",
    "loads_json",
    "blob_dict",
    "event_dict",
    "task_blobs",
    "task_events",
    "task_dict",
]
