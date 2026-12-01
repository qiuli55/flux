"""异常 → HTTP 响应映射（主规格 §12.10 所有 API 必须有错误码）。

只注册可预期异常的处理器。未预期异常交给 FastAPI 默认的 500 处理，
让真正的 bug 在测试中暴露出来，而不是被包装成"友好的"错误响应。
"""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from flux.api.response import fail
from flux.errors import AIOSError
from flux.logging import get_logger

logger = get_logger(__name__)

#: loc 里出现这些字段名时整条错误的 input 都不回显（值本身就是敏感原文）。
#: 大小写不敏感；`auth` 命中时其下所有层级（字符串/列表/其它非 dict）都不回显。
_SENSITIVE_LOC_PARTS = frozenset(
    {
        "password",
        "refresh_token",
        "code",
        "secret",
        "api_key",
        "token",
        "access_token",
        "authorization",
        "auth",
    }
)
#: input 是嵌套结构（例如整个请求体）时，按键名递归脱敏；`code` 不在此列，保持原行为。
_SENSITIVE_INPUT_KEYS = frozenset(
    {
        "secret",
        "password",
        "refresh_token",
        "api_key",
        "token",
        "access_token",
        "authorization",
        "auth",
    }
)
_REDACTED = "[REDACTED]"


def _loc_has_sensitive_part(loc: object) -> bool:
    """loc 中的字段名按大小写不敏感匹配。"""
    if not isinstance(loc, (list, tuple)):
        return False
    return any(str(part).lower() in _SENSITIVE_LOC_PARTS for part in loc)


def _redact_input(value: object) -> object:
    """递归把请求体里敏感键的值替换为占位符，保持其余字段原样回显。"""
    if isinstance(value, dict):
        return {
            key: _REDACTED if str(key).lower() in _SENSITIVE_INPUT_KEYS else _redact_input(item)
            for key, item in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_redact_input(item) for item in value]
    return value


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AIOSError)
    async def _domain_error(_: Request, exc: AIOSError) -> JSONResponse:
        if exc.http_status >= 500:
            logger.error("领域异常 code=%s message=%s", exc.code, exc.message)
        return JSONResponse(
            status_code=exc.http_status,
            content=fail(exc.code, exc.message, details=exc.details),
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = exc.errors()
        for error in errors:
            if request.url.path.endswith("/cloud/login") or _loc_has_sensitive_part(
                error.get("loc", ())
            ):
                error.pop("input", None)
                continue
            # 漏传字段时 pydantic 会把整个请求体塞进 input，里面可能嵌套着 auth.secret。
            if "input" in error:
                error["input"] = _redact_input(error["input"])
        return JSONResponse(
            status_code=422,
            content=fail(
                "validation_error",
                "请求参数校验失败",
                details=errors,
            ),
        )
