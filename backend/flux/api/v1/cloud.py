"""账号云接入 API（Flux 本体 ↔ B 机 `flux.qiuli55.top` 账号系统）。

登录入口与令牌换取端点不挂在全局 `require_rest_auth` 路由组下（见 flux.main 的挂载方式）：
浏览器在未登录时也要能读到登录入口，并用一次性 code 换取本机会话——
这正是"先有鸡还是先有蛋"的那一步。但 `/session` 只向本机可信回环请求返回令牌凭据，
且代理本机会话的 `/builtin-models/status` 与 `/newapi/permit` 明确受 `require_rest_auth` 保护。
"""

from __future__ import annotations

import time
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field, SecretStr, field_validator

from flux.api.auth import is_trusted_local, require_rest_auth
from flux.api.deps import get_settings_dep
from flux.api.response import ok
from flux.cloud.session import (
    CloudClient,
    CloudError,
    CloudSession,
    clear_session,
    load_session,
    save_session,
)
from flux.config import Settings
from flux.errors import AIOSError, AuthenticationError

router = APIRouter(prefix="/cloud", tags=["cloud"])


@router.get(
    "/builtin-models/status",
    summary="通过本机会话读取内置模型状态",
    dependencies=[Depends(require_rest_auth)],
)
async def builtin_models_status(
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, object]:
    session = load_session(settings.cloud_session_path)
    if session is None or session.expired:
        await _refresh_if_expired(settings)
        session = load_session(settings.cloud_session_path)
    if session is None or session.expired:
        raise AuthenticationError("Flux 登录已过期，请重新登录")
    if settings.cloud_base_url.split("://", 1)[0] != "https":
        raise AIOSError("账号云地址必须使用 HTTPS", code="cloud_unavailable", http_status=503)
    try:
        async with httpx.AsyncClient(timeout=20.0, trust_env=False) as client:
            response = await client.get(
                f"{settings.cloud_base_url.rstrip('/')}/api/me/builtin-models/status",
                headers={"Authorization": f"Bearer {session.access_token}"},
            )
    except httpx.HTTPError as exc:
        raise AIOSError(
            "暂时无法读取内置模型状态，请稍后重试", code="cloud_unavailable", http_status=503
        ) from exc
    if response.status_code == 401:
        raise AuthenticationError("Flux 登录已过期，请重新登录")
    if response.status_code in (404, 405, 501):
        raise AIOSError(
            "当前账号云暂未提供内置模型服务",
            code="builtin_models_unavailable",
            http_status=response.status_code,
        )
    if not response.is_success:
        raise AIOSError(
            "内置模型状态暂时不可用，请稍后重试", code="cloud_unavailable", http_status=502
        )
    try:
        return response.json()
    except ValueError as exc:
        raise AIOSError(
            "账号云返回了无法解析的内置模型状态", code="cloud_invalid_response", http_status=502
        ) from exc


class BuiltinPermitIn(BaseModel):
    device_id: str = Field(min_length=1, max_length=64)
    model: str = Field(min_length=1, max_length=128)
    price_version: str = Field(min_length=1, max_length=64)
    client_message_id: str = Field(min_length=1, max_length=64)


@router.post(
    "/newapi/permit",
    summary="通过本机会话受理一条内置模型消息",
    dependencies=[Depends(require_rest_auth)],
)
async def builtin_permit(
    payload: BuiltinPermitIn, settings: Settings = Depends(get_settings_dep)
) -> dict[str, object]:
    session = load_session(settings.cloud_session_path)
    if session is None or session.expired:
        await _refresh_if_expired(settings)
        session = load_session(settings.cloud_session_path)
    if session is None or session.expired:
        raise AuthenticationError("Flux 登录已过期，请重新登录")
    if settings.cloud_base_url.split("://", 1)[0] != "https":
        raise AIOSError("账号云地址必须使用 HTTPS", code="cloud_unavailable", http_status=503)
    try:
        async with httpx.AsyncClient(timeout=20.0, trust_env=False) as client:
            response = await client.post(
                f"{settings.cloud_base_url.rstrip('/')}/api/me/newapi/permit",
                headers={"Authorization": f"Bearer {session.access_token}"},
                json=payload.model_dump(),
            )
    except httpx.HTTPError as exc:
        raise AIOSError(
            "暂时无法受理内置模型消息，请稍后重试", code="cloud_unavailable", http_status=503
        ) from exc
    if response.status_code == 401:
        raise AuthenticationError("Flux 登录已过期，请重新登录")
    if not response.is_success:
        raise AIOSError(
            "内置模型授权未完成，请检查设备和模型权限", code="grant_denied", http_status=403
        )
    try:
        body = response.json()
        if not isinstance(body.get("grant_id"), str) or not body["grant_id"].startswith("na_"):
            raise ValueError
        return body
    except (ValueError, TypeError, AttributeError) as exc:
        raise AIOSError(
            "账号云返回了无法解析的内置模型授权", code="cloud_invalid_response", http_status=502
        ) from exc


class CloudLoginIn(BaseModel):
    identifier: str = Field(min_length=3, max_length=255)
    # Login accepts existing passwords; registration complexity rules do not apply.
    password: SecretStr = Field(min_length=1, max_length=128)

    @field_validator("identifier", mode="before")
    @classmethod
    def trim_identifier(cls, value):
        return value.strip() if isinstance(value, str) else value


class CloudExchangeIn(BaseModel):
    code: str = Field(
        min_length=8,
        max_length=256,
        description="账号云登录页回跳时携带的一次性登录码",
    )


class CloudRefreshIn(BaseModel):
    refresh_token: str = Field(
        min_length=8,
        max_length=2048,
        description="账号云下发的 refresh token",
    )


def _login_url(settings: Settings) -> str:
    base = (settings.cloud_base_url or "").rstrip("/")
    next_url = (settings.cloud_return_url or "").strip()
    if not next_url:
        return f"{base}/login"
    return f"{base}/login?next={quote(next_url, safe='')}"


def _user_payload(settings: Settings) -> dict[str, object]:
    session = load_session(settings.cloud_session_path)
    if session is None:
        return {"authenticated": False, "user": None}
    return {
        "authenticated": not session.expired,
        "user": {"id": session.user_id, "username": session.username},
    }


def _token_payload(session: CloudSession) -> dict[str, object]:
    """回给浏览器的令牌信封。

    浏览器把 access token 存在本地，后续请求用 `Authorization: Bearer` 打到
    `/api/v1`——那边的 `require_rest_auth` 用同一份共享密钥本地验签，不每次回源。
    本机落盘的那份会话照旧保留，给"启动时自动上传日志"的后台任务用。
    """
    return {
        "authenticated": True,
        "access_token": session.access_token,
        "refresh_token": session.refresh_token,
        "expires_in": max(0, int(session.expires_at - time.time())),
        "user": {"id": session.user_id, "username": session.username},
    }


@router.get("/session", summary="查询本机账号云登录状态与登录入口")
async def cloud_session(
    request: Request,
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, object]:
    local = is_trusted_local(request)
    if local:
        await _refresh_if_expired(settings)
    payload = _user_payload(settings)
    if local:
        session = load_session(settings.cloud_session_path)
        if session is not None and not session.expired:
            payload.update(_token_payload(session))
    secret_ok = bool((settings.cloud_secret_key or "").strip())
    payload["configured"] = secret_ok or settings.cloud_login_required
    payload["login_url"] = _login_url(settings)
    return ok(payload)


async def _refresh_if_expired(settings: Settings) -> None:
    """本机存有 refresh token 时，access token 一过期就先续期再回报状态。

    账号云的 access token 只有 30 分钟有效期；不续期的话，用户每半小时就会被
    桌面端踢回登录闸门。refresh token 是本机持有的一次性凭据，续期不改变
    /cloud/exchange 的语义。续期失败（凭据失效 / 账号云不可达）则保持原样，
    让前端走重新登录。
    """
    session = load_session(settings.cloud_session_path)
    if session is None or not session.expired or not session.refresh_token:
        return

    try:
        client = CloudClient(settings.cloud_base_url)
        refreshed = await client.refresh(session.refresh_token)
    except (CloudError, httpx.HTTPError):
        return

    save_session(settings.cloud_session_path, refreshed)


@router.post("/login", summary="通过既有账号云使用邮箱或用户名登录")
async def cloud_login(
    body: CloudLoginIn,
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, object]:
    try:
        session = await CloudClient(settings.cloud_base_url).login(
            body.identifier,
            body.password.get_secret_value(),
        )
    except CloudError as exc:
        status = exc.status_code if exc.status_code in {401, 403, 429} else 503
        raise AIOSError(str(exc), code="cloud_login_failed", http_status=status) from exc
    except httpx.HTTPError as exc:
        raise AIOSError(
            "暂时无法连接账号云，请稍后重试或使用浏览器登录",
            code="cloud_unavailable",
            http_status=503,
        ) from exc
    save_session(settings.cloud_session_path, session)
    return ok(_token_payload(session))


@router.post("/exchange", summary="用一次性登录码换取本机账号云会话")
async def cloud_exchange(
    body: CloudExchangeIn,
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, object]:
    client = CloudClient(settings.cloud_base_url)
    try:
        session = await client.exchange_code(body.code)
    except (CloudError, httpx.HTTPError) as exc:
        raise AuthenticationError(f"登录码兑换失败：{exc}") from exc
    save_session(settings.cloud_session_path, session)
    return ok(_token_payload(session))


@router.post("/refresh", summary="用 refresh token 续期本机账号云会话")
async def cloud_refresh(
    body: CloudRefreshIn,
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, object]:
    client = CloudClient(settings.cloud_base_url)
    try:
        session = await client.refresh(body.refresh_token)
    except CloudError as exc:
        status = exc.status_code if exc.status_code in {401, 403, 429} else 503
        raise AIOSError(str(exc), code="cloud_refresh_failed", http_status=status) from exc
    except httpx.HTTPError as exc:
        raise AIOSError(
            "暂时无法连接账号云，请稍后重试", code="cloud_unavailable", http_status=503
        ) from exc
    save_session(settings.cloud_session_path, session)
    return ok(_token_payload(session))


@router.post("/logout", summary="清除本机保存的账号云会话")
async def cloud_logout(settings: Settings = Depends(get_settings_dep)) -> dict[str, object]:
    clear_session(settings.cloud_session_path)
    return ok({"authenticated": False})
