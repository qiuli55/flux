"""`/api/app/queue/*` 与 `/api/app/device/{device_id}/queue/*` 路由。

手机端用用户令牌，电脑端用设备令牌；全部返回五段式信封。唯一的例外是
素材下载，直接返回解密后的二进制流。
"""
from __future__ import annotations

import base64
import binascii
import json
import uuid
from datetime import timedelta
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ....db import get_db
from ....models import Device, User
from ....routers.memory import _SECRET_PATTERNS
from ...core.auth import current_device, current_user
from ...core.envelope import AppError, ok
from . import config, serializers, service, storage, timeutil
from .models import QueueBlob, QueueTask, QueueTaskBlob, QueueTaskEvent
from .schemas import (
    CancelAckIn,
    ClaimIn,
    CompleteIn,
    FailIn,
    HeartbeatIn,
    TaskCreateIn,
)

router = APIRouter(tags=["app-queue"])

#: 任务参数上限（方案 5.2）
MAX_PARAMS_BYTES = 16 * 1024
#: 单个任务的素材上限
MAX_TASK_BLOBS = 5
#: 标题长度上限（字符）
MAX_TITLE_CHARS = 120
#: 幂等键长度上限
MAX_OPERATION_ID_CHARS = 64


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------


def _usage_bytes(db: Session, user_id: int | None = None) -> int:
    stmt = select(func.coalesce(func.sum(QueueBlob.size_bytes), 0)).where(
        QueueBlob.deleted_at.is_(None)
    )
    if user_id is not None:
        stmt = stmt.where(QueueBlob.user_id == user_id)
    return int(db.scalar(stmt) or 0)


def _safe_filename(name: str | None) -> str:
    value = (name or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    return value[:255] or "attachment"


def _reject_secret(*texts: str) -> None:
    for text in texts:
        if not text:
            continue
        for pattern in _SECRET_PATTERNS:
            if pattern.search(text):
                raise AppError(
                    400, "secret_detected", "疑似密钥/令牌的内容不允许提交"
                )


def _params_json(params: dict | None) -> str:
    return json.dumps(
        params or {}, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )


def _normalize_blob_ids(blob_ids: list[str]) -> list[str]:
    unique: list[str] = []
    for blob_id in blob_ids or []:
        value = (blob_id or "").strip()
        if value and value not in unique:
            unique.append(value)
    if len(unique) > MAX_TASK_BLOBS:
        raise AppError(422, "validation_error", f"一个任务最多 {MAX_TASK_BLOBS} 份素材")
    return unique


def _operation_id(request: Request, body_value: str | None) -> str:
    header = (request.headers.get("idempotency-key") or "").strip()
    body_op = (body_value or "").strip()
    if header and body_op and header != body_op:
        raise AppError(409, "idempotency_conflict", "幂等键与请求体中的 client_operation_id 不一致")
    value = body_op or header
    if not value:
        raise AppError(422, "validation_error", "缺少 client_operation_id 或 Idempotency-Key")
    if len(value) > MAX_OPERATION_ID_CHARS:
        raise AppError(422, "validation_error", "幂等键过长")
    return value


def _lease_token(request: Request) -> str:
    return (request.headers.get("x-flux-lease") or "").strip()


def _encode_page_token(offset: int) -> str:
    return base64.urlsafe_b64encode(f"o:{offset}".encode()).decode().rstrip("=")


def _decode_page_token(token: str | None) -> int:
    if not token:
        return 0
    try:
        padded = token + "=" * (-len(token) % 4)
        raw = base64.urlsafe_b64decode(padded.encode()).decode()
        if not raw.startswith("o:"):
            raise ValueError
        return max(0, int(raw[2:]))
    except (ValueError, binascii.Error, UnicodeDecodeError):
        raise AppError(422, "validation_error", "page_token 无效") from None


def _task_response(db: Session, task: QueueTask) -> dict:
    return {"task": serializers.task_dict(db, task)}


def _same_task_request(
    db: Session,
    task: QueueTask,
    *,
    kind: str,
    title: str,
    params_json: str,
    target_device_id: str | None,
    blob_ids: list[str],
) -> bool:
    return (
        task.kind == kind
        and task.title == title
        and task.params_json == params_json
        and task.target_device_id == target_device_id
        and [blob.blob_id for blob in serializers.task_blobs(db, task)] == blob_ids
    )


# ---------------------------------------------------------------------------
# 手机端：素材
# ---------------------------------------------------------------------------


@router.post("/queue/blobs", summary="上传一份排队素材")
def upload_blob(
    file: UploadFile = File(...),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    now = timeutil.now()
    blob_id = str(uuid.uuid4())
    saved = storage.save_upload(
        file.file,
        user_id=user.id,
        blob_id=blob_id,
        user_used_bytes=_usage_bytes(db, user.id),
        total_used_bytes=_usage_bytes(db),
    )
    blob = QueueBlob(
        blob_id=blob_id,
        user_id=user.id,
        file_name=_safe_filename(file.filename),
        mime=(file.content_type or "application/octet-stream")[:255],
        size_bytes=saved.size_bytes,
        sha256=saved.sha256,
        storage_path=saved.storage_path,
        enc_nonce=saved.enc_nonce,
        created_at=now,
        expires_at=now + timedelta(hours=config.ttl_hours()),
    )
    try:
        db.add(blob)
        db.commit()
    except Exception:
        db.rollback()
        storage.delete_file(saved.storage_path)
        raise AppError(500, "upload_failed", "素材保存失败，请重试") from None

    return ok(
        {
            "blob_id": blob.blob_id,
            "file_name": blob.file_name,
            "mime": blob.mime,
            "size_bytes": blob.size_bytes,
            "sha256": blob.sha256,
            "expires_at": serializers.iso_z(blob.expires_at),
        },
    )


@router.delete("/queue/blobs/{blob_id}", summary="删除未被任务引用的素材")
def delete_blob(
    blob_id: str,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    now = timeutil.now()
    blob = db.scalar(
        select(QueueBlob).where(
            QueueBlob.blob_id == blob_id, QueueBlob.user_id == user.id
        )
    )
    if blob is None or blob.deleted_at is not None:
        raise AppError(404, "not_found", "内容不存在或已被删除")
    linked = db.scalar(
        select(QueueTaskBlob.id).where(QueueTaskBlob.blob_id == blob_id)
    )
    if linked is not None:
        raise AppError(409, "blob_in_use", "素材已被任务引用，请先取消任务")

    storage.delete_file(blob.storage_path)
    blob.deleted_at = now
    db.commit()
    return ok({"blob_id": blob.blob_id, "deleted": True})


# ---------------------------------------------------------------------------
# 手机端：任务
# ---------------------------------------------------------------------------


@router.post("/queue/tasks", summary="创建排队任务")
def create_task(
    body: TaskCreateIn,
    request: Request,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    now = timeutil.now()
    operation_id = _operation_id(request, body.client_operation_id)

    kind = (body.kind or "").strip()
    if kind not in service.QUEUE_KINDS:
        raise AppError(422, "unsupported_kind", "不支持的任务类型")

    title = (body.title or "").strip()
    if not title:
        raise AppError(422, "validation_error", "任务标题不能为空")
    if len(title) > MAX_TITLE_CHARS:
        raise AppError(422, "validation_error", f"任务标题不能超过 {MAX_TITLE_CHARS} 字")

    params_json = _params_json(body.params)
    if len(params_json.encode("utf-8")) > MAX_PARAMS_BYTES:
        raise AppError(422, "validation_error", "任务参数超过 16 KiB")
    _reject_secret(title, params_json)

    blob_ids = _normalize_blob_ids(body.blob_ids)
    target_device_id = (body.target_device_id or "").strip() or None

    # 幂等：先看同一 (user_id, client_operation_id) 是否已经建过
    existing = db.scalar(
        select(QueueTask).where(
            QueueTask.user_id == user.id,
            QueueTask.client_operation_id == operation_id,
        )
    )
    if existing is not None:
        if not _same_task_request(
            db,
            existing,
            kind=kind,
            title=title,
            params_json=params_json,
            target_device_id=target_device_id,
            blob_ids=blob_ids,
        ):
            raise AppError(
                409, "idempotency_conflict", "同一幂等键提交了不同的任务内容"
            )
        return ok(serializers.task_dict(db, existing), status_code=200)

    if target_device_id is not None:
        target = db.scalar(
            select(Device).where(
                Device.device_id == target_device_id,
                Device.user_id == user.id,
                Device.revoked_at.is_(None),
            )
        )
        if target is None:
            raise AppError(404, "not_found", "设备不存在")

    blobs: list[QueueBlob] = []
    for blob_id in blob_ids:
        blob = db.scalar(select(QueueBlob).where(QueueBlob.blob_id == blob_id))
        if blob is None or blob.user_id != user.id:
            raise AppError(404, "not_found", "内容不存在或已被删除")
        if blob.deleted_at is not None or blob.expires_at <= now:
            raise AppError(410, "attachment_expired", "素材已过期，请重新上传")
        blobs.append(blob)

    task = QueueTask(
        task_id=str(uuid.uuid4()),
        user_id=user.id,
        client_operation_id=operation_id,
        kind=kind,
        title=title,
        params_json=params_json,
        target_device_id=target_device_id,
        status="queued",
        attempt=0,
        max_attempts=config.DEFAULT_MAX_ATTEMPTS,
        bytes_total=sum(blob.size_bytes for blob in blobs),
        created_at=now,
        updated_at=now,
        expires_at=now + timedelta(hours=config.ttl_hours()),
    )
    try:
        db.add(task)
        db.flush()
        for index, blob in enumerate(blobs):
            db.add(
                QueueTaskBlob(task_id=task.task_id, blob_id=blob.blob_id, ord=index)
            )
        db.add(
            QueueTaskEvent(
                task_id=task.task_id,
                at=now,
                from_status=None,
                to_status="queued",
                actor="app",
                note="创建任务",
            )
        )
        db.commit()
    except IntegrityError:
        # 并发重复提交：回滚后按幂等规则返回已存在的那条
        db.rollback()
        existing = db.scalar(
            select(QueueTask).where(
                QueueTask.user_id == user.id,
                QueueTask.client_operation_id == operation_id,
            )
        )
        if existing is None or not _same_task_request(
            db,
            existing,
            kind=kind,
            title=title,
            params_json=params_json,
            target_device_id=target_device_id,
            blob_ids=blob_ids,
        ):
            raise AppError(409, "idempotency_conflict", "任务创建冲突，请重试") from None
        return ok(serializers.task_dict(db, existing), status_code=200)
    except Exception:
        db.rollback()
        raise AppError(500, "create_failed", "任务创建失败，请重试") from None

    return ok(serializers.task_dict(db, task))


@router.get("/queue/tasks", summary="任务列表")
def list_tasks(
    status: str | None = None,
    limit: int = Query(20, ge=1, le=100),
    page_token: str | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    statuses: list[str] = []
    if status:
        statuses = [item.strip() for item in status.split(",") if item.strip()]
        if any(item not in service.TERMINAL_STATUSES | service.ACTIVE_STATUSES | {"queued"} for item in statuses):
            raise AppError(422, "validation_error", "status 取值不正确")

    offset = _decode_page_token(page_token)
    stmt = select(QueueTask).where(QueueTask.user_id == user.id)
    if statuses:
        stmt = stmt.where(QueueTask.status.in_(statuses))
    stmt = (
        stmt.order_by(QueueTask.created_at.desc(), QueueTask.id.desc())
        .offset(offset)
        .limit(limit + 1)
    )
    rows = list(db.scalars(stmt))
    has_more = len(rows) > limit
    rows = rows[:limit]
    return ok(
        [serializers.task_dict(db, task) for task in rows],
        {
            "count": len(rows),
            "next_page_token": _encode_page_token(offset + limit) if has_more else None,
        },
    )


@router.get("/queue/tasks/{task_id}", summary="任务详情")
def get_task(
    task_id: str,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    task = service.user_task(db, task_id, user.id)
    return ok(serializers.task_dict(db, task, detail=True))


@router.post("/queue/tasks/{task_id}/cancel", summary="取消任务（幂等）")
def cancel_task(
    task_id: str,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    task = service.user_task(db, task_id, user.id)
    task = service.cancel_task(db, task)
    return ok(serializers.task_dict(db, task))


@router.post("/queue/tasks/{task_id}/retry", summary="重试失败的任务")
def retry_task(
    task_id: str,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    task = service.user_task(db, task_id, user.id)
    task = service.retry_task(db, task)
    return ok(serializers.task_dict(db, task))


@router.get("/queue/usage", summary="排队素材用量")
def usage(
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
):
    used = _usage_bytes(db, user.id)
    earliest = db.scalar(
        select(func.min(QueueBlob.expires_at)).where(
            QueueBlob.user_id == user.id, QueueBlob.deleted_at.is_(None)
        )
    )
    queued_count = int(
        db.scalar(
            select(func.count())
            .select_from(QueueTask)
            .where(QueueTask.user_id == user.id, QueueTask.status == "queued")
        )
        or 0
    )
    return ok(
        {
            "used_bytes": used,
            "limit_bytes": config.user_quota_bytes(),
            "earliest_expiry_at": serializers.iso_z(earliest),
            "queued_count": queued_count,
        }
    )


# ---------------------------------------------------------------------------
# 电脑端
# ---------------------------------------------------------------------------


@router.get("/device/{device_id}/queue/pending", summary="轻量轮询可领取任务")
def device_pending(
    device: Device = Depends(current_device),
    db: Session = Depends(get_db),
):
    now = timeutil.now()
    service.touch_profile(db, device, now)
    summary = service.pending_summary(db, device, now)
    return ok(
        {
            "count": summary["count"],
            "oldest_created_at": serializers.iso_z(summary["oldest_created_at"]),
        }
    )


@router.post("/device/{device_id}/queue/claim", summary="领取任务")
def device_claim(
    body: ClaimIn | None = None,
    device: Device = Depends(current_device),
    db: Session = Depends(get_db),
):
    now = timeutil.now()
    if body is not None and body.max < 1:
        raise AppError(422, "validation_error", "max 至少为 1")
    task, lease_token = service.claim_task(
        db, device, body.kinds if body else [], now
    )
    if task is None:
        return ok({"task": None, "lease_token": None, "lease_expires_at": None, "blobs": []})

    blobs = [
        {
            "blob_id": blob.blob_id,
            "file_name": blob.file_name,
            "mime": blob.mime,
            "size": blob.size_bytes,
            "size_bytes": blob.size_bytes,
            "sha256": blob.sha256,
        }
        for blob in serializers.task_blobs(db, task)
        if blob.deleted_at is None and blob.expires_at > now
    ]
    return ok(
        {
            "task": serializers.task_dict(db, task),
            "lease_token": lease_token,
            "lease_expires_at": serializers.iso_z(task.lease_expires_at),
            "blobs": blobs,
        }
    )


@router.get(
    "/device/{device_id}/queue/tasks/{task_id}/blobs/{blob_id}",
    summary="下载素材（解密流）",
)
def device_download_blob(
    task_id: str,
    blob_id: str,
    request: Request,
    device: Device = Depends(current_device),
    db: Session = Depends(get_db),
):
    now = timeutil.now()
    task = service.device_task(db, task_id, device)
    if task.status not in service.ACTIVE_STATUSES:
        raise AppError(409, "invalid_state_transition", "任务当前状态不支持下载素材")
    service.require_lease(task, device, _lease_token(request), now)

    link = db.scalar(
        select(QueueTaskBlob.id).where(
            QueueTaskBlob.task_id == task_id, QueueTaskBlob.blob_id == blob_id
        )
    )
    blob = db.scalar(
        select(QueueBlob).where(
            QueueBlob.blob_id == blob_id, QueueBlob.user_id == device.user_id
        )
    )
    if link is None or blob is None:
        raise AppError(404, "not_found", "内容不存在或已被删除")
    if blob.deleted_at is not None or blob.expires_at <= now:
        raise AppError(410, "attachment_expired", "素材已过期，请重新上传")
    if not storage.verify_sha256(blob.storage_path, blob.sha256):
        raise AppError(500, "blob_corrupt", "素材文件损坏，请重新上传")

    return StreamingResponse(
        storage.iter_plaintext(blob.storage_path),
        media_type=blob.mime or "application/octet-stream",
        headers={
            "Content-Length": str(blob.size_bytes),
            "X-Blob-Sha256": blob.sha256,
            "Content-Disposition": (
                "attachment; filename*=UTF-8''" + quote(blob.file_name)
            ),
        },
    )


@router.post("/device/{device_id}/queue/tasks/{task_id}/start", summary="开始执行")
def device_start(
    task_id: str,
    request: Request,
    device: Device = Depends(current_device),
    db: Session = Depends(get_db),
):
    task = service.device_task(db, task_id, device)
    task = service.start_task(db, task, device, _lease_token(request))
    return ok(_task_response(db, task))


@router.post("/device/{device_id}/queue/tasks/{task_id}/heartbeat", summary="心跳续租")
def device_heartbeat(
    task_id: str,
    request: Request,
    body: HeartbeatIn | None = None,
    device: Device = Depends(current_device),
    db: Session = Depends(get_db),
):
    task = service.device_task(db, task_id, device)
    task = service.heartbeat_task(
        db,
        task,
        device,
        _lease_token(request),
        stage=body.stage if body else None,
        progress=body.progress if body else None,
    )
    return ok(
        {
            "task": serializers.task_dict(db, task),
            "lease_expires_at": serializers.iso_z(task.lease_expires_at),
            "cancel_requested": task.cancel_requested_at is not None,
        }
    )


@router.post("/device/{device_id}/queue/tasks/{task_id}/complete", summary="完成并提交结果")
def device_complete(
    task_id: str,
    body: CompleteIn,
    request: Request,
    device: Device = Depends(current_device),
    db: Session = Depends(get_db),
):
    task = service.device_task(db, task_id, device)
    task = service.complete_task(
        db, task, device, _lease_token(request), body.result
    )
    return ok(
        {
            "task": serializers.task_dict(db, task),
            "result": serializers.loads_json(task.result_json),
        }
    )


@router.post("/device/{device_id}/queue/tasks/{task_id}/fail", summary="上报失败")
def device_fail(
    task_id: str,
    body: FailIn,
    request: Request,
    device: Device = Depends(current_device),
    db: Session = Depends(get_db),
):
    task = service.device_task(db, task_id, device)
    task = service.fail_task(
        db,
        task,
        device,
        _lease_token(request),
        error_code=body.error_code,
        error_message=body.error_message,
        retryable=body.retryable,
    )
    return ok(_task_response(db, task))


@router.post("/device/{device_id}/queue/tasks/{task_id}/release", summary="主动交还任务")
def device_release(
    task_id: str,
    request: Request,
    device: Device = Depends(current_device),
    db: Session = Depends(get_db),
):
    task = service.device_task(db, task_id, device)
    task = service.release_task(db, task, device, _lease_token(request))
    return ok(_task_response(db, task))


@router.post(
    "/device/{device_id}/queue/tasks/{task_id}/cancel-ack",
    summary="确认已停止执行",
)
def device_cancel_ack(
    task_id: str,
    request: Request,
    body: CancelAckIn | None = None,
    device: Device = Depends(current_device),
    db: Session = Depends(get_db),
):
    task = service.device_task(db, task_id, device)
    task = service.cancel_ack_task(
        db,
        task,
        device,
        _lease_token(request),
        note=body.note if body else None,
    )
    return ok(_task_response(db, task))


__all__ = ["router"]
