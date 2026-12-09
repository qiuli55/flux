"""`/api/app` 统一五段式信封与路由错误转换。

信封格式（规格 04 第 1.3 节）：
    {"success": bool, "code": str, "message": str, "data": any, "metadata": {}}

只在 `AppRoute` 上做转换，**不注册全局异常处理器**：`/api/auth/*` 等现有接口
的响应格式保持原样。
"""
from __future__ import annotations

from collections.abc import Awaitable, Callable

from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request
from starlette.responses import Response

#: HTTP 状态 → 默认错误码（规格 04 第 1.5 节）
_STATUS_CODES: dict[int, str] = {
    400: "bad_request",
    401: "unauthenticated",
    403: "permission_denied",
    404: "not_found",
    409: "conflict",
    413: "payload_too_large",
    422: "validation_error",
    429: "rate_limited",
    503: "service_unavailable",
    507: "insufficient_storage",
}

#: HTTPException 的 detail 不是字符串时的兜底中文说明
_STATUS_MESSAGES: dict[int, str] = {
    400: "请求有误",
    401: "未登录或登录已过期",
    403: "没有权限执行这个操作",
    404: "内容不存在或已被删除",
    409: "状态已变化，请重新查看",
    413: "请求内容过大",
    422: "请求参数有误",
    429: "请求过于频繁，请稍后再试",
    503: "服务暂时不可用",
    507: "云端存储空间不足",
}


class AppError(Exception):
    """业务错误：由路由层统一转成五段式信封。"""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        data=None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.data = data
        self.headers = headers


def _payload(
    success: bool,
    code: str,
    message: str,
    data,
    metadata,
) -> dict:
    return {
        "success": success,
        "code": code,
        "message": message,
        "data": jsonable_encoder(data),
        "metadata": jsonable_encoder(metadata) if metadata is not None else {},
    }


def ok(data=None, metadata=None, status_code: int = 200) -> JSONResponse:
    """成功响应：`code=ok`、`message` 为空。"""
    return JSONResponse(
        status_code=status_code,
        content=_payload(True, "ok", "", data, metadata),
    )


def _error_response(
    status_code: int,
    code: str,
    message: str,
    data=None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content=_payload(False, code, message, data, {}),
        headers=headers,
    )


def _code_for_status(status_code: int) -> str:
    return _STATUS_CODES.get(status_code, f"http_{status_code}")


def _message_for_status(status_code: int) -> str:
    return _STATUS_MESSAGES.get(status_code, "请求失败")


class AppRoute(APIRoute):
    """把 `/api/app` 下的异常统一转成信封的路由类。"""

    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        original = super().get_route_handler()

        async def app_route_handler(request: Request) -> Response:
            try:
                return await original(request)
            except AppError as exc:
                return _error_response(
                    exc.status_code,
                    exc.code,
                    exc.message,
                    exc.data,
                    exc.headers,
                )
            except RequestValidationError as exc:
                return _error_response(
                    422,
                    "validation_error",
                    "请求参数有误",
                    jsonable_encoder(exc.errors()),
                )
            except StarletteHTTPException as exc:
                detail = exc.detail
                if isinstance(detail, str):
                    message = detail
                    data = None
                else:
                    message = _message_for_status(exc.status_code)
                    data = detail
                return _error_response(
                    exc.status_code,
                    _code_for_status(exc.status_code),
                    message,
                    data,
                    exc.headers,
                )

        return app_route_handler


__all__ = [
    "AppError",
    "AppRoute",
    "ok",
]
