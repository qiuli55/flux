"""`/api/app` 的两类鉴权依赖。

- 手机 / App：用户 access token（Cookie 或 Bearer），复用 `app.deps.get_current_user`。
- 电脑 / 设备：路径里的 `device_id` + `Authorization: Bearer <device_token>`，
  复用 `app.routers.devices._device_from_token`，不改 devices.py 的现有逻辑。

账号隔离统一用 `ensure_owned()`：不匹配时返回 404，不暴露资源是否存在。
"""
from __future__ import annotations

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from ...db import get_db
from ...deps import get_current_user
from ...models import Device, User, utcnow
from ...routers.devices import _device_from_token
from .envelope import AppError

_UNLOGIN_MESSAGE = "未登录或登录已过期"
_DEVICE_TOKEN_MESSAGE = "设备令牌无效"


def _bearer_token(header: str) -> str:
    value = (header or "").strip()
    if value.lower().startswith("bearer "):
        return value[7:].strip()
    return ""


def current_user(
    request: Request,
    db: Session = Depends(get_db),
) -> User:
    """当前登录用户；失败统一返回 401 `unauthenticated`。"""
    try:
        return get_current_user(request, db)
    except HTTPException:
        raise AppError(
            401,
            "unauthenticated",
            _UNLOGIN_MESSAGE,
            headers={"WWW-Authenticate": "Bearer"},
        ) from None


def current_device(
    device_id: str,
    request: Request,
    db: Session = Depends(get_db),
) -> Device:
    """当前设备；令牌错误、设备已注销、令牌与 device_id 不匹配一律 401。"""
    token = _bearer_token(request.headers.get("authorization", ""))
    device = _device_from_token(db, device_id, token)
    if device is None:
        raise AppError(
            401,
            "unauthenticated",
            _DEVICE_TOKEN_MESSAGE,
            headers={"WWW-Authenticate": "Bearer"},
        )
    device.last_seen_at = utcnow()
    db.commit()
    return device


def ensure_owned(obj_user_id: int, user_id: int) -> None:
    """账号隔离：资源不属于当前用户时按不存在处理。"""
    if obj_user_id != user_id:
        raise AppError(404, "not_found", "内容不存在或已被删除")


__all__ = [
    "current_user",
    "current_device",
    "ensure_owned",
]
