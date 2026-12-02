"""队列状态机、租约与清理。

所有状态转换都用带状态（以及租约）条件的 UPDATE，行数为 0 时按当前状态
返回 404 / 409；终态进入后调用 `emit(db, "queue.task_terminal", ...)`。
"""
from __future__ import annotations

import hmac
import json
import secrets
from datetime import datetime, timedelta

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.orm import Session

from ....models import Device
from ....security import sha256_hex
from ...core.envelope import AppError
from ...core.events import emit
from ...core.models import DeviceProfile
from . import config, storage, timeutil
from .models import QueueBlob, QueueTask, QueueTaskBlob, QueueTaskEvent
from .serializers import loads_json, task_blobs

#: 入队类型白名单（方案 5.1）
QUEUE_KINDS = ("organize", "create_doc", "create_page", "create_design")
#: 终态：不再变化（failed 可由用户重试）
TERMINAL_STATUSES = frozenset({"succeeded", "failed", "cancelled", "expired"})
#: 持有租约中的状态
ACTIVE_STATUSES = frozenset({"claimed", "running"})
#: 用户重试时允许的失败原因
RETRYABLE_ERROR_CODES = frozenset(
    {
        "lease_lost",
        "model_unavailable",
        "provider_unavailable",
        "device_offline",
        "timeout",
        "network_error",
        "internal_error",
    }
)

_LEASE_INVALID_MESSAGE = "租约无效或已被新的领取替代"
_INVALID_TRANSITION_MESSAGE = "任务当前状态不支持这个操作"


def _reload(db: Session, task_id: int) -> QueueTask:
    db.expire_all()
    task = db.get(QueueTask, task_id)
    assert task is not None
    return task


def _event(
    db: Session,
    task: QueueTask,
    from_status: str | None,
    to_status: str,
    actor: str,
    *,
    now: datetime,
    note: str | None = None,
) -> None:
    db.add(
        QueueTaskEvent(
            task_id=task.task_id,
            at=now,
            from_status=from_status,
            to_status=to_status,
            actor=actor,
            note=(note or "")[:200] or None,
        )
    )


def terminal_payload(task: QueueTask) -> dict:
    """跨包事件 `queue.task_terminal` 的负载（通知包据此生成通知）。"""
    return {
        "user_id": task.user_id,
        "task_id": task.task_id,
        "kind": task.kind,
        "title": task.title,
        "status": task.status,
        "result": loads_json(task.result_json),
        "error_code": task.error_code,
        "error_message": task.error_message,
    }


def _emit_terminal(db: Session, task: QueueTask) -> None:
    emit(db, "queue.task_terminal", terminal_payload(task))


def _delete_task_blobs(db: Session, task: QueueTask, now: datetime) -> None:
    """删除任务关联素材的文件并标记 deleted_at（立即释放配额）。"""
    blobs = list(
        db.scalars(
            select(QueueBlob)
            .join(QueueTaskBlob, QueueTaskBlob.blob_id == QueueBlob.blob_id)
            .where(QueueTaskBlob.task_id == task.task_id)
        )
    )
    for blob in blobs:
        if blob.deleted_at is None:
            storage.delete_file(blob.storage_path)
            blob.deleted_at = now


def touch_profile(db: Session, device: Device, now: datetime) -> DeviceProfile:
    """更新设备最近一次拉取队列的时间；没有档案就补一行。"""
    profile = db.scalar(
        select(DeviceProfile).where(DeviceProfile.device_id == device.device_id)
    )
    if profile is None:
        profile = DeviceProfile(
            device_id=device.device_id,
            user_id=device.user_id,
            accepts_queue=False,
            queue_kinds="[]",
        )
        db.add(profile)
    else:
        profile.user_id = device.user_id
    profile.last_queue_poll_at = now
    profile.updated_at = now
    db.commit()
    return profile


def require_lease(
    task: QueueTask,
    device: Device,
    lease_token: str,
    now: datetime,
) -> None:
    """校验租约：设备、令牌哈希、有效期都必须匹配。"""
    if (
        not lease_token
        or task.lease_device_id != device.device_id
        or not task.lease_token_hash
        or not hmac.compare_digest(task.lease_token_hash, sha256_hex(lease_token))
    ):
        raise AppError(409, "lease_invalid", _LEASE_INVALID_MESSAGE)
    if task.lease_expires_at is None or task.lease_expires_at <= now:
        raise AppError(409, "lease_invalid", "租约已过期")


def user_task(db: Session, task_id: str, user_id: int) -> QueueTask:
    task = db.scalar(select(QueueTask).where(QueueTask.task_id == task_id))
    if task is None or task.user_id != user_id:
        raise AppError(404, "not_found", "内容不存在或已被删除")
    return task


def device_task(db: Session, task_id: str, device: Device) -> QueueTask:
    """设备侧取任务：别的账号一律 404，同账号不同设备交给租约校验。"""
    task = db.scalar(select(QueueTask).where(QueueTask.task_id == task_id))
    if task is None or task.user_id != device.user_id:
        raise AppError(404, "not_found", "内容不存在或已被删除")
    return task


def _claim_conditions(device: Device, requested: list[str], now: datetime) -> list:
    return [
        QueueTask.user_id == device.user_id,
        QueueTask.status == "queued",
        QueueTask.expires_at > now,
        or_(
            QueueTask.target_device_id.is_(None),
            QueueTask.target_device_id == device.device_id,
        ),
        QueueTask.kind.in_(requested),
    ]


def claimable_query(device: Device, requested: list[str], now: datetime):
    return (
        select(QueueTask)
        .where(*_claim_conditions(device, requested, now))
        .order_by(QueueTask.created_at, QueueTask.id)
        .limit(1)
    )


def pending_summary(db: Session, device: Device, now: datetime) -> dict:
    count, oldest = db.execute(
        select(func.count(), func.min(QueueTask.created_at)).where(
            *_claim_conditions(device, list(QUEUE_KINDS), now)
        )
    ).one()
    return {"count": int(count or 0), "oldest_created_at": oldest}


def claim_task(
    db: Session,
    device: Device,
    kinds: list[str] | None,
    now: datetime | None = None,
) -> tuple[QueueTask | None, str | None]:
    """领取最早一条可领任务；成功时返回 (任务, 明文租约令牌)。"""
    now = now or timeutil.now()
    touch_profile(db, device, now)

    busy = db.scalar(
        select(QueueTask.id).where(
            QueueTask.lease_device_id == device.device_id,
            QueueTask.status.in_(ACTIVE_STATUSES),
        )
    )
    if busy is not None:
        raise AppError(409, "lease_busy", "这台电脑还有未结束的排队任务")

    if kinds:
        requested = [kind for kind in kinds if kind in QUEUE_KINDS]
        if not requested:
            return None, None
    else:
        requested = list(QUEUE_KINDS)

    for _ in range(5):
        task = db.scalar(claimable_query(device, requested, now))
        if task is None:
            return None, None
        token = secrets.token_urlsafe(32)
        result = db.execute(
            update(QueueTask)
            .where(
                QueueTask.id == task.id,
                QueueTask.status == "queued",
                QueueTask.expires_at > now,
            )
            .values(
                status="claimed",
                attempt=QueueTask.attempt + 1,
                lease_device_id=device.device_id,
                lease_token_hash=sha256_hex(token),
                lease_expires_at=now + timedelta(seconds=config.lease_seconds()),
                claimed_at=now,
                started_at=None,
                stage=None,
                progress=0,
                cancel_requested_at=None,
                result_json=None,
                error_code=None,
                error_message=None,
                finished_at=None,
                purge_after=None,
                updated_at=now,
            )
        )
        if result.rowcount == 1:
            task = _reload(db, task.id)
            _event(
                db,
                task,
                "queued",
                "claimed",
                f"device:{device.device_id}",
                now=now,
                note=f"第 {task.attempt} 次领取",
            )
            db.commit()
            return task, token
        db.rollback()
    return None, None


def start_task(
    db: Session,
    task: QueueTask,
    device: Device,
    lease_token: str,
    now: datetime | None = None,
) -> QueueTask:
    now = now or timeutil.now()
    if task.status != "claimed":
        raise AppError(409, "invalid_state_transition", _INVALID_TRANSITION_MESSAGE)
    require_lease(task, device, lease_token, now)
    result = db.execute(
        update(QueueTask)
        .where(
            QueueTask.id == task.id,
            QueueTask.status == "claimed",
            QueueTask.lease_device_id == device.device_id,
            QueueTask.lease_token_hash == sha256_hex(lease_token),
            QueueTask.lease_expires_at > now,
        )
        .values(
            status="running",
            started_at=now,
            lease_expires_at=now + timedelta(seconds=config.lease_seconds()),
            updated_at=now,
        )
    )
    if result.rowcount != 1:
        db.rollback()
        raise AppError(409, "lease_invalid", _LEASE_INVALID_MESSAGE)
    task = _reload(db, task.id)
    _event(db, task, "claimed", "running", f"device:{device.device_id}", now=now)
    db.commit()
    return task


def heartbeat_task(
    db: Session,
    task: QueueTask,
    device: Device,
    lease_token: str,
    *,
    stage: str | None = None,
    progress: int | None = None,
    now: datetime | None = None,
) -> QueueTask:
    now = now or timeutil.now()
    if task.status not in ACTIVE_STATUSES:
        raise AppError(409, "invalid_state_transition", _INVALID_TRANSITION_MESSAGE)
    require_lease(task, device, lease_token, now)

    values: dict = {
        "lease_expires_at": now + timedelta(seconds=config.lease_seconds()),
        "updated_at": now,
    }
    if stage is not None:
        values["stage"] = stage[:16]
    if progress is not None:
        values["progress"] = max(0, min(100, int(progress)))

    result = db.execute(
        update(QueueTask)
        .where(
            QueueTask.id == task.id,
            QueueTask.status.in_(ACTIVE_STATUSES),
            QueueTask.lease_device_id == device.device_id,
            QueueTask.lease_token_hash == sha256_hex(lease_token),
            QueueTask.lease_expires_at > now,
        )
        .values(**values)
    )
    if result.rowcount != 1:
        db.rollback()
        raise AppError(409, "lease_invalid", _LEASE_INVALID_MESSAGE)
    task = _reload(db, task.id)
    db.commit()
    return task


def complete_task(
    db: Session,
    task: QueueTask,
    device: Device,
    lease_token: str,
    result_data: dict,
    now: datetime | None = None,
) -> QueueTask:
    now = now or timeutil.now()

    if task.status == "succeeded":
        if task.lease_device_id == device.device_id:
            return task  # 按 task_id 幂等：重复提交返回同一结果
        raise AppError(409, "invalid_state_transition", "任务已由其他电脑完成")
    if task.status not in ACTIVE_STATUSES:
        raise AppError(409, "invalid_state_transition", _INVALID_TRANSITION_MESSAGE)
    require_lease(task, device, lease_token, now)
    old_status = task.status

    payload = dict(result_data or {})
    payload["device_id"] = device.device_id
    result_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    if len(result_json.encode("utf-8")) > 8 * 1024:
        raise AppError(422, "validation_error", "结果内容超过 8 KiB")

    result = db.execute(
        update(QueueTask)
        .where(
            QueueTask.id == task.id,
            QueueTask.status.in_(ACTIVE_STATUSES),
            QueueTask.lease_device_id == device.device_id,
            QueueTask.lease_token_hash == sha256_hex(lease_token),
            QueueTask.lease_expires_at > now,
        )
        .values(
            status="succeeded",
            result_json=result_json,
            stage="done",
            progress=100,
            finished_at=now,
            purge_after=now + timedelta(days=config.terminal_retention_days()),
            lease_token_hash=None,
            lease_expires_at=None,
            updated_at=now,
        )
    )
    if result.rowcount != 1:
        db.rollback()
        current = _reload(db, task.id)
        if current.status == "succeeded" and current.lease_device_id == device.device_id:
            return current
        raise AppError(409, "lease_invalid", _LEASE_INVALID_MESSAGE)

    task = _reload(db, task.id)
    _event(db, task, old_status, "succeeded", f"device:{device.device_id}", now=now)
    _delete_task_blobs(db, task, now)
    db.commit()
    _emit_terminal(db, task)
    db.commit()
    return task


def fail_task(
    db: Session,
    task: QueueTask,
    device: Device,
    lease_token: str,
    *,
    error_code: str,
    error_message: str | None = None,
    retryable: bool = False,
    now: datetime | None = None,
) -> QueueTask:
    now = now or timeutil.now()
    if task.status not in ACTIVE_STATUSES:
        raise AppError(409, "invalid_state_transition", _INVALID_TRANSITION_MESSAGE)
    require_lease(task, device, lease_token, now)

    old_status = task.status
    code = (error_code or "task_failed")[:48]
    message = (error_message or "")[:200] or None

    if task.cancel_requested_at is not None:
        return _force_terminal(
            db,
            task,
            "cancelled",
            now,
            actor=f"device:{device.device_id}",
            note=message or "执行中取消",
            from_statuses=ACTIVE_STATUSES,
        )

    if retryable and task.attempt < task.max_attempts and task.expires_at > now:
        result = db.execute(
            update(QueueTask)
            .where(
                QueueTask.id == task.id,
                QueueTask.status.in_(ACTIVE_STATUSES),
                QueueTask.lease_device_id == device.device_id,
                QueueTask.lease_token_hash == sha256_hex(lease_token),
                QueueTask.lease_expires_at > now,
            )
            .values(
                status="queued",
                error_code=code,
                error_message=message,
                lease_device_id=None,
                lease_token_hash=None,
                lease_expires_at=None,
                updated_at=now,
            )
        )
        if result.rowcount != 1:
            db.rollback()
            raise AppError(409, "lease_invalid", _LEASE_INVALID_MESSAGE)
        task = _reload(db, task.id)
        _event(db, task, old_status, "queued", f"device:{device.device_id}", now=now, note=message)
        db.commit()
        return task

    return _force_terminal(
        db,
        task,
        "failed",
        now,
        actor=f"device:{device.device_id}",
        note=message,
        error_code=code,
        error_message=message,
        from_statuses=ACTIVE_STATUSES,
    )


def release_task(
    db: Session,
    task: QueueTask,
    device: Device,
    lease_token: str,
    now: datetime | None = None,
) -> QueueTask:
    now = now or timeutil.now()
    if task.status not in ACTIVE_STATUSES:
        raise AppError(409, "invalid_state_transition", _INVALID_TRANSITION_MESSAGE)
    require_lease(task, device, lease_token, now)

    old_status = task.status
    if task.cancel_requested_at is not None:
        return _force_terminal(
            db,
            task,
            "cancelled",
            now,
            actor=f"device:{device.device_id}",
            note="交还时取消",
            from_statuses=ACTIVE_STATUSES,
        )

    result = db.execute(
        update(QueueTask)
        .where(
            QueueTask.id == task.id,
            QueueTask.status.in_(ACTIVE_STATUSES),
            QueueTask.lease_device_id == device.device_id,
            QueueTask.lease_token_hash == sha256_hex(lease_token),
            QueueTask.lease_expires_at > now,
        )
        .values(
            status="queued",
            attempt=max(task.attempt - 1, 0),
            lease_device_id=None,
            lease_token_hash=None,
            lease_expires_at=None,
            updated_at=now,
        )
    )
    if result.rowcount != 1:
        db.rollback()
        raise AppError(409, "lease_invalid", _LEASE_INVALID_MESSAGE)
    task = _reload(db, task.id)
    _event(db, task, old_status, "queued", f"device:{device.device_id}", now=now, note="主动交还")
    db.commit()
    return task


def cancel_ack_task(
    db: Session,
    task: QueueTask,
    device: Device,
    lease_token: str,
    *,
    note: str | None = None,
    now: datetime | None = None,
) -> QueueTask:
    now = now or timeutil.now()
    if task.status == "cancelled":
        return task  # 幂等
    if task.status not in ACTIVE_STATUSES:
        raise AppError(409, "invalid_state_transition", _INVALID_TRANSITION_MESSAGE)
    require_lease(task, device, lease_token, now)
    if task.cancel_requested_at is None:
        raise AppError(409, "invalid_state_transition", "任务没有取消请求")

    return _force_terminal(
        db,
        task,
        "cancelled",
        now,
        actor=f"device:{device.device_id}",
        note=note or "已停止执行",
        from_statuses=ACTIVE_STATUSES,
    )


def _force_terminal(
    db: Session,
    task: QueueTask,
    status: str,
    now: datetime,
    *,
    actor: str,
    note: str | None = None,
    error_code: str | None = None,
    error_message: str | None = None,
    from_statuses=ACTIVE_STATUSES,
    extra_where=None,
) -> QueueTask:
    """把任务推进到终态；条件不满足时抛 409。"""
    old_status = task.status
    values: dict = {
        "status": status,
        "finished_at": now,
        "purge_after": now + timedelta(days=config.terminal_retention_days()),
        "lease_token_hash": None,
        "lease_expires_at": None,
        "updated_at": now,
    }
    if error_code is not None:
        values["error_code"] = error_code[:48]
        values["error_message"] = (error_message or "")[:200] or None

    stmt = update(QueueTask).where(
        QueueTask.id == task.id, QueueTask.status.in_(from_statuses)
    )
    if extra_where is not None:
        stmt = stmt.where(extra_where)
    result = db.execute(stmt.values(**values))
    if result.rowcount != 1:
        db.rollback()
        raise AppError(409, "invalid_state_transition", _INVALID_TRANSITION_MESSAGE)

    task = _reload(db, task.id)
    _event(db, task, old_status, status, actor, now=now, note=note)
    if status in {"succeeded", "cancelled", "expired"}:
        _delete_task_blobs(db, task, now)
    db.commit()
    _emit_terminal(db, task)
    db.commit()
    return task


# ---------------------------------------------------------------------------
# 手机端动作
# ---------------------------------------------------------------------------


def cancel_task(
    db: Session,
    task: QueueTask,
    now: datetime | None = None,
) -> QueueTask:
    """用户取消；终态直接返回当前状态（幂等）。"""
    now = now or timeutil.now()
    if task.status in TERMINAL_STATUSES:
        return task
    if task.status == "queued":
        return _force_terminal(
            db,
            task,
            "cancelled",
            now,
            actor="app",
            note="用户取消",
            from_statuses={"queued"},
        )
    if task.cancel_requested_at is None:
        result = db.execute(
            update(QueueTask)
            .where(
                QueueTask.id == task.id,
                QueueTask.status.in_(ACTIVE_STATUSES),
                QueueTask.cancel_requested_at.is_(None),
            )
            .values(cancel_requested_at=now, updated_at=now)
        )
        if result.rowcount == 1:
            task = _reload(db, task.id)
            _event(
                db,
                task,
                task.status,
                task.status,
                "app",
                now=now,
                note="用户请求取消，等待电脑停止",
            )
        db.commit()
        return _reload(db, task.id)
    return task


def retry_task(
    db: Session,
    task: QueueTask,
    now: datetime | None = None,
) -> QueueTask:
    """失败重试（方案 5.3 第 8 条）。"""
    now = now or timeutil.now()
    if task.status != "failed":
        raise AppError(409, "invalid_state_transition", "只有失败的任务可以重试")
    if task.expires_at <= now:
        raise AppError(410, "attachment_expired", "素材已过期，无法重试")
    if task.attempt >= task.max_attempts:
        raise AppError(409, "invalid_state_transition", "重试次数已用完")
    if task.error_code not in RETRYABLE_ERROR_CODES:
        raise AppError(409, "invalid_state_transition", "该失败原因不支持重试")
    if any(
        blob.deleted_at is not None or blob.expires_at <= now
        for blob in task_blobs(db, task)
    ):
        raise AppError(410, "attachment_expired", "素材已过期，无法重试")

    result = db.execute(
        update(QueueTask)
        .where(QueueTask.id == task.id, QueueTask.status == "failed")
        .values(
            status="queued",
            result_json=None,
            error_code=None,
            error_message=None,
            finished_at=None,
            purge_after=None,
            lease_device_id=None,
            lease_token_hash=None,
            lease_expires_at=None,
            cancel_requested_at=None,
            started_at=None,
            stage=None,
            progress=0,
            updated_at=now,
        )
    )
    if result.rowcount != 1:
        db.rollback()
        raise AppError(409, "invalid_state_transition", _INVALID_TRANSITION_MESSAGE)
    task = _reload(db, task.id)
    _event(db, task, "failed", "queued", "app", now=now, note="用户重试")
    db.commit()
    return task


# ---------------------------------------------------------------------------
# 后台清理（方案 5.5）
# ---------------------------------------------------------------------------


def process_lease_timeouts(db: Session, now: datetime | None = None) -> int:
    """第 1 步：租约到期的 claimed / running 按 5.3 第 3 条处理。"""
    now = now or timeutil.now()
    rows = list(
        db.scalars(
            select(QueueTask).where(
                QueueTask.status.in_(ACTIVE_STATUSES),
                QueueTask.lease_expires_at.is_not(None),
                QueueTask.lease_expires_at <= now,
            )
        )
    )
    handled = 0
    for task in rows:
        old_status = task.status
        if task.cancel_requested_at is not None:
            if _try_lease_timeout_terminal(db, task, "cancelled", now, note="租约到期时取消"):
                handled += 1
        elif task.attempt < task.max_attempts and task.expires_at > now:
            result = db.execute(
                update(QueueTask)
                .where(
                    QueueTask.id == task.id,
                    QueueTask.status.in_(ACTIVE_STATUSES),
                    QueueTask.lease_expires_at.is_not(None),
                    QueueTask.lease_expires_at <= now,
                )
                .values(
                    status="queued",
                    error_code="lease_lost",
                    error_message="租约超时，任务已退回排队",
                    lease_device_id=None,
                    lease_token_hash=None,
                    lease_expires_at=None,
                    updated_at=now,
                )
            )
            if result.rowcount == 1:
                task = _reload(db, task.id)
                _event(db, task, old_status, "queued", "system", now=now, note="租约超时退回排队")
                db.commit()
                handled += 1
            else:
                db.rollback()
        else:
            if _try_lease_timeout_terminal(
                db,
                task,
                "failed",
                now,
                note="租约超时且次数已用完",
                error_code="lease_lost",
                error_message="租约超时，任务失败",
            ):
                handled += 1
    return handled


def _try_lease_timeout_terminal(
    db: Session,
    task: QueueTask,
    status: str,
    now: datetime,
    *,
    note: str,
    error_code: str | None = None,
    error_message: str | None = None,
) -> bool:
    old_status = task.status
    values: dict = {
        "status": status,
        "finished_at": now,
        "purge_after": now + timedelta(days=config.terminal_retention_days()),
        "lease_token_hash": None,
        "lease_expires_at": None,
        "updated_at": now,
    }
    if error_code is not None:
        values["error_code"] = error_code
        values["error_message"] = error_message
    result = db.execute(
        update(QueueTask)
        .where(
            QueueTask.id == task.id,
            QueueTask.status.in_(ACTIVE_STATUSES),
            QueueTask.lease_expires_at.is_not(None),
            QueueTask.lease_expires_at <= now,
        )
        .values(**values)
    )
    if result.rowcount != 1:
        db.rollback()
        return False
    task = _reload(db, task.id)
    _event(db, task, old_status, status, "system", now=now, note=note)
    if status in {"succeeded", "cancelled", "expired"}:
        _delete_task_blobs(db, task, now)
    db.commit()
    _emit_terminal(db, task)
    db.commit()
    return True


def process_expirations(db: Session, now: datetime | None = None) -> int:
    """第 2 步：queued / claimed 到 expires_at 转 expired（running 不中断）。"""
    now = now or timeutil.now()
    rows = list(
        db.scalars(
            select(QueueTask).where(
                QueueTask.status.in_(("queued", "claimed")),
                QueueTask.expires_at <= now,
            )
        )
    )
    handled = 0
    for task in rows:
        old_status = task.status
        result = db.execute(
            update(QueueTask)
            .where(
                QueueTask.id == task.id,
                QueueTask.status.in_(("queued", "claimed")),
                QueueTask.expires_at <= now,
            )
            .values(
                status="expired",
                finished_at=now,
                purge_after=now + timedelta(days=config.terminal_retention_days()),
                lease_token_hash=None,
                lease_expires_at=None,
                updated_at=now,
            )
        )
        if result.rowcount != 1:
            db.rollback()
            continue
        task = _reload(db, task.id)
        _event(db, task, old_status, "expired", "system", now=now, note="任务已过期")
        _delete_task_blobs(db, task, now)
        db.commit()
        _emit_terminal(db, task)
        db.commit()
        handled += 1
    return handled


def purge_expired_blobs(db: Session, now: datetime | None = None) -> int:
    """第 3 步：过期素材，或所属任务已 succeeded / cancelled / expired 的素材。"""
    now = now or timeutil.now()
    terminal_blob_ids = select(QueueTaskBlob.blob_id).join(
        QueueTask, QueueTask.task_id == QueueTaskBlob.task_id
    ).where(QueueTask.status.in_(("succeeded", "cancelled", "expired")))
    rows = list(
        db.scalars(
            select(QueueBlob).where(
                QueueBlob.deleted_at.is_(None),
                or_(
                    QueueBlob.expires_at <= now,
                    QueueBlob.blob_id.in_(terminal_blob_ids),
                ),
            )
        )
    )
    for blob in rows:
        storage.delete_file(blob.storage_path)
        blob.deleted_at = now
    if rows:
        db.commit()
    return len(rows)


def purge_terminal_tasks(db: Session, now: datetime | None = None) -> int:
    """第 4 步：purge_after 已到的终态任务连同事件、关联一起删除。"""
    now = now or timeutil.now()
    rows = list(
        db.scalars(
            select(QueueTask).where(
                QueueTask.status.in_(TERMINAL_STATUSES),
                QueueTask.purge_after.is_not(None),
                QueueTask.purge_after <= now,
            )
        )
    )
    for task in rows:
        # 兜底：failed 任务的素材可能还没到 expires_at，但记录要随任务清掉
        for blob in task_blobs(db, task):
            storage.delete_file(blob.storage_path)
        db.execute(delete(QueueTaskEvent).where(QueueTaskEvent.task_id == task.task_id))
        db.execute(delete(QueueTaskBlob).where(QueueTaskBlob.task_id == task.task_id))
        db.delete(task)
    if rows:
        db.commit()
    return len(rows)


def purge_deleted_blob_rows(db: Session, now: datetime | None = None) -> int:
    """第 5 步：删除 7 天前已标记删除的素材记录。"""
    now = now or timeutil.now()
    cutoff = now - timedelta(days=config.deleted_blob_retention_days())
    rows = list(
        db.scalars(
            select(QueueBlob).where(
                QueueBlob.deleted_at.is_not(None), QueueBlob.deleted_at <= cutoff
            )
        )
    )
    for blob in rows:
        db.execute(delete(QueueTaskBlob).where(QueueTaskBlob.blob_id == blob.blob_id))
        db.delete(blob)
    if rows:
        db.commit()
    return len(rows)


def purge_orphan_records(db: Session, now: datetime | None = None) -> int:
    """注销账号后残留的记录（FK 级联未生效时兜底）。"""
    del now  # 保留统一签名
    existing = set(db.scalars(select(func.distinct(QueueTask.user_id))))
    existing |= set(db.scalars(select(func.distinct(QueueBlob.user_id))))
    from ....models import User

    known = set(db.scalars(select(User.id)))
    missing = existing - known
    if not missing:
        return 0
    removed = 0
    for task in list(
        db.scalars(select(QueueTask).where(QueueTask.user_id.in_(missing)))
    ):
        db.execute(delete(QueueTaskEvent).where(QueueTaskEvent.task_id == task.task_id))
        db.execute(delete(QueueTaskBlob).where(QueueTaskBlob.task_id == task.task_id))
        db.delete(task)
        removed += 1
    for blob in list(db.scalars(select(QueueBlob).where(QueueBlob.user_id.in_(missing)))):
        storage.delete_file(blob.storage_path)
        db.delete(blob)
        removed += 1
    db.commit()
    return removed


__all__ = [
    "QUEUE_KINDS",
    "TERMINAL_STATUSES",
    "ACTIVE_STATUSES",
    "RETRYABLE_ERROR_CODES",
    "terminal_payload",
    "touch_profile",
    "require_lease",
    "user_task",
    "device_task",
    "claimable_query",
    "pending_summary",
    "claim_task",
    "start_task",
    "heartbeat_task",
    "complete_task",
    "fail_task",
    "release_task",
    "cancel_ack_task",
    "cancel_task",
    "retry_task",
    "process_lease_timeouts",
    "process_expirations",
    "purge_expired_blobs",
    "purge_terminal_tasks",
    "purge_deleted_blob_rows",
    "purge_orphan_records",
]
