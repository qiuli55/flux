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
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        # 422 的 `input` 是请求原文：正文、安全输入的密钥、api_key / token / 密码
        # 都可能整段出现在里面。错误响应只保留 loc / type / msg，一律不回传 input，
        # 不再按字段名逐个判断（漏一个字段就漏一次明文）。
        errors = []
        for error in exc.errors():
            cleaned = {key: value for key, value in error.items() if key != "input"}
            # ctx 里可能带原始异常对象（不可 JSON 序列化，且异常文本可能含输入值）。
            ctx = cleaned.get("ctx")
            if isinstance(ctx, dict):
                cleaned["ctx"] = {key: value for key, value in ctx.items() if key != "error"}
            errors.append(cleaned)
        return JSONResponse(
            status_code=422,
            content=fail(
                "validation_error",
                "请求参数校验失败",
                details=errors,
            ),
        )
