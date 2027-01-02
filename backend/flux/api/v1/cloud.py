"""账号云接入 API（Flux 本体 ↔ B 机 `flux.qiuli55.top` 账号系统）。

登录入口与令牌换取端点不挂在全局 `require_rest_auth` 路由组下（见 flux.main 的挂载方式）：
浏览器在未登录时也要能读到登录入口，并用密码或一次性 code 换取会话——
这正是"先有鸡还是先有蛋"的那一步。

但免 REST 鉴权**绝不**意味着任何公网请求都可以改写服务器状态。这里严格把两种状态分开：

- **客户端登录态**：当前浏览器 / 手机 / 桌面自己持有的令牌（Web 由后端下发 HttpOnly
  cookie，手机 / 桌面仍读响应里的 Bearer），只影响它自己；
- **服务器单例会话（`~/.flux/cloud.json`）与本机主人绑定（`~/.flux/cloud-owner.json`）**：
  只有通过本机主人鉴权（回环直连或有效 `FLUX_AUTH_TOKEN`）的写操作（`POST`）才能写 / 清它，
  并把当前账号绑成这台机器的主人（见 `flux.cloud.owner`）。`GET /session` 绝不改写主人绑定，
  且仅向本机可信回环请求返回已绑定主人的令牌凭据；
- **代理本机会话的 `/builtin-models/status` 与 `/newapi/permit`**：明确受 `require_rest_auth` 保护。

未鉴权的公网请求因此不能清掉服务器会话，也不能用攻击者自己的登录码把后台同步
绑到攻击者账号上。
"""

from __future__ import annotations

import contextlib
import hmac
import json
import os
import tempfile
import time
from pathlib import Path
from threading import Lock
from urllib.parse import quote

import httpx
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field, SecretStr, field_validator

from flux.api.auth import (
    cloud_access_claims,
    is_cloud_user_allowed,
    is_local_owner_request,
    is_trusted_local,
    request_token,
    require_rest_auth,
    same_origin_request,
)
from flux.api.deps import get_settings_dep
from flux.api.response import ok
from flux.cloud.owner import CloudOwner, clear_owner, load_owner, save_owner
from flux.cloud.session import (
    CloudClient,
    CloudError,
    CloudSession,
    clear_session,
    load_session,
    save_session,
)
from flux.config import Settings
from flux.errors import AIOSError, AuthenticationError, PermissionDeniedError
from flux.logging import get_logger

logger = get_logger(__name__)
router = APIRouter(prefix="/cloud", tags=["cloud"])

#: access token 放在整站路径上：REST 与同源 WebSocket 都要读它。
_ACCESS_COOKIE = "flux_auth_token"
#: refresh token 只发给 /api/v1/cloud 下的端点，收窄泄露面。
_REFRESH_COOKIE = "flux_refresh_token"
_REFRESH_COOKIE_PATH = "/api/v1/cloud"
#: refresh token 的 cookie 寿命（秒）：账号云侧才是权威，这里给 30 天足够。
_REFRESH_COOKIE_MAX_AGE = 30 * 24 * 3600


async def _refresh_if_expired(settings: Settings) -> None:
    """本机存有 refresh token 时，access token 一过期就先续期再代理内置模型接口。

    续期失败（凭据失效 / 账号云不可达）则保持原样，让下游按 401 处理；
    不改写本机主人绑定。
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
    def trim_identifier(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class CloudExchangeIn(BaseModel):
    code: str = Field(
        min_length=8,
        max_length=256,
        description="账号云登录页回跳时携带的一次性登录码",
    )


class CloudRefreshIn(BaseModel):
    refresh_token: str | None = Field(
        default=None,
        min_length=8,
        max_length=2048,
        description="账号云下发的 refresh token；不传则从 HttpOnly cookie 读取",
    )


def _login_url(settings: Settings) -> str:
    base = (settings.cloud_base_url or "").rstrip("/")
    next_url = (settings.cloud_return_url or "").strip()
    if not next_url:
        return f"{base}/login"
    return f"{base}/login?next={quote(next_url, safe='')}"


def _token_payload(session: CloudSession) -> dict[str, object]:
    """回给客户端的令牌信封（手机 / 桌面仍用 Bearer，Web 走 HttpOnly cookie）。"""
    return {
        "authenticated": True,
        "access_token": session.access_token,
        "refresh_token": session.refresh_token,
        "expires_in": max(0, int(session.expires_at - time.time())),
        "user": {"id": session.user_id, "username": session.username},
    }


def _request_is_https(request: Request) -> bool:
    """按实际协议决定是否加 `Secure`：本地 http 开发不能设，否则 cookie 写不上。"""
    forwarded = request.headers.get("x-forwarded-proto", "")
    if forwarded:
        return forwarded.split(",", 1)[0].strip().lower() == "https"
    return request.url.scheme == "https"


def _set_auth_cookies(response: Response, request: Request, session: CloudSession) -> None:
    """由后端统一下发 HttpOnly cookie；浏览器不再把令牌写进 JS 可读存储。"""
    secure = _request_is_https(request)
    max_age = max(0, int(session.expires_at - time.time()))
    response.set_cookie(
        _ACCESS_COOKIE,
        session.access_token,
        max_age=max_age,
        httponly=True,
        samesite="lax",
        secure=secure,
        path="/",
    )
    response.set_cookie(
        _REFRESH_COOKIE,
        session.refresh_token,
        max_age=_REFRESH_COOKIE_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=secure,
        path=_REFRESH_COOKIE_PATH,
    )


def _clear_auth_cookies(response: Response, request: Request) -> None:
    secure = _request_is_https(request)
    response.delete_cookie(_ACCESS_COOKIE, path="/", secure=secure, samesite="lax")
    response.delete_cookie(
        _REFRESH_COOKIE,
        path=_REFRESH_COOKIE_PATH,
        secure=secure,
        samesite="lax",
    )


# On Windows, two simultaneous replacements of the same destination can fail
# with ERROR_ACCESS_DENIED even when both temporary files are unique and closed.
# Keep the lock around the final filesystem operation only, never network I/O.
_logout_marker_lock = Lock()


def _logged_out_path(settings: Settings) -> Path:
    return settings.cloud_session_path.with_name("cloud-logged-out.json")


def _has_logged_out(settings: Settings) -> bool:
    """退出标记存在即阻止恢复；内容损坏也按已退出处理（fail-closed）。"""
    return _logged_out_path(settings).exists()


def _mark_logged_out(settings: Settings) -> None:
    """记录本机主人主动退出，避免无凭据的桌面端状态查询立即恢复登录。"""
    path = _logged_out_path(settings)
    tmp_path: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(json.dumps({"logged_out_at": time.time()}))
        os.chmod(tmp_path, 0o600)
        with _logout_marker_lock:
            os.replace(tmp_path, path)
    except OSError as exc:
        if tmp_path is not None:
            with contextlib.suppress(OSError):
                tmp_path.unlink()
        logger.warning("写入账号云退出标记失败 %s: %s", path, exc)
        raise AIOSError(
            "退出标记写入失败，退出未生效，请重试",
            http_status=500,
            code="logout_marker_write_failed",
        ) from exc


def _clear_logged_out(settings: Settings) -> None:
    path = _logged_out_path(settings)
    try:
        with _logout_marker_lock:
            path.unlink()
    except FileNotFoundError:
        return
    except OSError as exc:  # pragma: no cover - 权限异常等，记账即可
        logger.warning("删除账号云退出标记失败 %s: %s", path, exc)


def _remember_server_session(settings: Settings, session: CloudSession) -> None:
    """写服务器单例并同步绑定主人；退出标记仅在主动登录或解绑时清除。"""
    save_session(settings.cloud_session_path, session)
    user_id = (session.user_id or "").strip()
    if user_id:
        save_owner(
            settings.cloud_owner_path,
            CloudOwner(user_id=user_id, username=session.username),
        )


def _validated_cloud_claims(settings: Settings, session: CloudSession) -> dict[str, object] | None:
    if not (settings.cloud_secret_key or "").strip():
        if not settings.cloud_login_required:
            return None
        user_id = (session.user_id or "").strip()
        if not user_id or not session.access_token.strip():
            return None
        # 桌面包不带共享密钥（随包分发等于泄露签名密钥），无法本地验签。
        # 这里的身份来自向配置的账号云地址兑换 code / login / refresh 的响应，而非客户端自报；
        # 下游 trusted 绑定主人、允许名单与 cookie 逻辑不变。REST 鉴权仍不认无密钥的
        # 云令牌，继续只靠回环 / FLUX_AUTH_TOKEN。
        return {"sub": user_id}

    claims = cloud_access_claims(settings, session.access_token)
    if claims is None:
        return None
    user_id = (session.user_id or "").strip()
    sub = str(claims.get("sub") or "").strip()
    # 账号云返回的 user.id 只是响应中的声明，不能代替本地验签；两者不一致时
    # 直接信任 user.id 会绑错本机主人，或用可信令牌携带另一身份绕过允许名单。
    if not user_id or user_id != sub:
        return None
    return claims


def _keyless_access_claims(
    settings: Settings, access: str, *, trusted: bool
) -> tuple[dict[str, object], str] | None:
    """无共享密钥的桌面登录模式：用本机已保存的受信任会话校验显式携带的 access token。

    桌面包不携带 `FLUX_CLOUD_SECRET_KEY`，无法本地验签 JWT。本机主人通过
    `/cloud/login`、`/cloud/exchange` 或 `/cloud/refresh` 登录后，账号云返回的会话已落盘到
    `cloud.json`。这里仅对本机主人请求，以常量时间比对显式携带的 access token 是否等于
    未过期的已保存会话令牌，避免无密钥桌面端在每次 `GET /cloud/session` 时因
    `cloud_access_claims()` 返回 None 而拒绝合法 Bearer 或反复打上游 `/refresh`。
    """
    if (settings.cloud_secret_key or "").strip() or not settings.cloud_login_required:
        return None
    if not trusted or not access:
        return None
    saved = load_session(settings.cloud_session_path)
    if saved is None or saved.expired or not saved.access_token:
        return None
    if not hmac.compare_digest(access, saved.access_token):
        return None
    claims = _validated_cloud_claims(settings, saved)
    if claims is None:
        return None
    return claims, saved.username


#: 账号云可能用来携带展示名的常见 claim；只用于回填**当前客户端自己**的用户名。
_USERNAME_CLAIMS = ("username", "name", "preferred_username")


def _claims_username(claims: dict[str, object]) -> str:
    """从 JWT claims 里取展示名；没有就返回空串（不猜、不查服务器单例）。"""
    for key in _USERNAME_CLAIMS:
        value = claims.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _client_user(
    settings: Settings, claims: dict[str, object], *, username: str = ""
) -> dict[str, str]:
    """客户端自己的用户展示信息。

    username 的来源优先级：本机主人文件（仅当 sub 就是主人）→ 本次会话返回值
    （`CloudSession.username`，允许名单用户靠它才有展示名）→ JWT claims。
    绝不把服务器单例里的主人 username 回填给别的 sub——那会把主人身份泄露出去。
    """
    sub = str(claims.get("sub") or "").strip()
    owner = load_owner(settings.cloud_owner_path)
    if owner is not None and owner.user_id == sub:
        name = owner.username
    else:
        name = (username or "").strip() or _claims_username(claims)
    return {"id": sub, "username": name}


def _configured(settings: Settings) -> bool:
    return bool((settings.cloud_secret_key or "").strip()) or settings.cloud_login_required


def _session_payload(
    settings: Settings, *, authenticated: bool, user: dict[str, str] | None
) -> dict[str, object]:
    return {
        "authenticated": authenticated,
        "user": user,
        "configured": _configured(settings),
        "login_url": _login_url(settings),
    }


@router.get("/session", summary="查询当前客户端的账号云登录状态与登录入口")
async def cloud_session(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, object]:
    """只反映**发起请求的这个客户端**的登录态，绝不改写本机主人绑定。

    公网不读服务器单例里的用户（否则陌生人会拿到本机主人 username），也不拿单例去续期。
    唯一例外是回环直连、未携带任何客户端凭据的本机主人请求：可从已绑定主人的
    单例恢复桌面端重启后的登录态，过期时用其中 refresh token 续期（只刷新会话文件，
    不改写主人绑定），并在本机可信回环请求上附带令牌凭据供桌面端恢复本地存储。
    本机主人退出后，落盘的退出标记会禁止上述无凭据恢复，直到本机主人主动重新登录
    （login / exchange）或解绑；显式 access / refresh 凭据的校验和续期不受此标记影响。
    客户端 access token（Authorization 头或 HttpOnly cookie）过期时，用客户端自己的
    refresh cookie 续一次——续期结果仍只回给该客户端；若该账号属于已绑定主人且请求通过
    本机主人鉴权，可顺带刷新会话文件，但绝不在 GET 路由里新建或覆盖主人绑定。
    """
    if not same_origin_request(request):
        raise AuthenticationError("跨站请求被拒绝")

    local = is_trusted_local(request)
    trusted = is_local_owner_request(settings, request)
    # 浏览器只靠 HttpOnly cookie；手机 / 桌面仍可把 access token 放在
    # `Authorization: Bearer` 里（request_token 优先取头，其次 cookie）。
    access = request_token(request)
    refresh = request.cookies.get(_REFRESH_COOKIE)

    claims = cloud_access_claims(settings, access) if access else None
    keyless_username = ""
    if claims is None and access:
        keyless = _keyless_access_claims(settings, access, trusted=trusted)
        if keyless is not None:
            claims, keyless_username = keyless

    user: dict[str, str] | None = None
    authenticated = False
    refreshed: CloudSession | None = None
    restored: CloudSession | None = None

    if claims is not None:
        sub = str(claims.get("sub") or "").strip()
        if is_cloud_user_allowed(settings, sub):
            authenticated = True
            user = _client_user(settings, claims, username=keyless_username)
    elif refresh:
        # 只续"这个客户端"的会话（refresh 来自它自己的 HttpOnly cookie）。
        try:
            refreshed = await CloudClient(settings.cloud_base_url).refresh(refresh)
        except (CloudError, httpx.HTTPError):
            refreshed = None
        if refreshed is not None:
            claims = _validated_cloud_claims(settings, refreshed)
            sub = str((claims or {}).get("sub") or "").strip()
            if claims is not None and is_cloud_user_allowed(settings, sub):
                authenticated = True
                user = _client_user(settings, claims, username=refreshed.username)
                if trusted:
                    # GET 路由绝不新建或覆盖本机主人绑定；仅当已绑定主人与续期账号一致时
                    # 顺带更新本机会话令牌，避免轮换后的旧 refresh token 滞留。
                    owner = load_owner(settings.cloud_owner_path)
                    if owner is not None and owner.user_id.strip() == sub:
                        save_session(settings.cloud_session_path, refreshed)
    elif trusted and not access and not refresh and not _has_logged_out(settings):
        saved = load_session(settings.cloud_session_path)
        owner = load_owner(settings.cloud_owner_path)
        saved_user_id = ((saved.user_id if saved is not None else "") or "").strip()
        # 旧版本的公网请求也可能留下 cloud.json；只有它明确绑定当前主人时才允许恢复，
        # 防止升级后的遗留会话被自动提升为本机主人。
        if (
            saved is not None
            and owner is not None
            and saved_user_id
            and saved_user_id == owner.user_id.strip()
        ):
            restored = saved
            if saved.expired:
                try:
                    restored = await CloudClient(settings.cloud_base_url).refresh(
                        saved.refresh_token
                    )
                except (CloudError, httpx.HTTPError):
                    restored = None
                # 续期不能改变已保存会话的身份，否则不能沿用本机主人绑定。
                if restored is not None and restored.user_id.strip() != saved_user_id:
                    restored = None
            if restored is not None:
                claims = _validated_cloud_claims(settings, restored)
                sub = str((claims or {}).get("sub") or "").strip()
                if (
                    claims is not None
                    and sub == owner.user_id.strip()
                    and is_cloud_user_allowed(settings, sub)
                ):
                    authenticated = True
                    user = _client_user(settings, claims, username=restored.username)
                    if restored is not saved:
                        # 只更新会话文件，不改写 cloud_owner_path。
                        save_session(settings.cloud_session_path, restored)
                else:
                    restored = None

    payload = _session_payload(settings, authenticated=authenticated, user=user)
    # 只有账号通过校验且属于本实例（authenticated）时才下发 cookie。
    if refreshed is not None and authenticated:
        _set_auth_cookies(response, request, refreshed)
    elif restored is not None and authenticated:
        _set_auth_cookies(response, request, restored)
        if local:
            payload.update(_token_payload(restored))
            payload["user"] = user
    return ok(payload)


@router.post("/login", summary="通过既有账号云使用邮箱或用户名登录")
async def cloud_login(
    request: Request,
    body: CloudLoginIn,
    response: Response,
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, object]:
    if not same_origin_request(request):
        raise AuthenticationError("跨站请求被拒绝")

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

    claims = _validated_cloud_claims(settings, session)
    if claims is None:
        raise AuthenticationError("账号云返回的令牌无效或身份不一致")

    if is_local_owner_request(settings, request):
        _remember_server_session(settings, session)
        _clear_logged_out(settings)
    elif not is_cloud_user_allowed(settings, str(claims["sub"]).strip()):
        raise PermissionDeniedError(_not_allowed_message(settings))

    _set_auth_cookies(response, request, session)
    return ok(_token_payload(session))


@router.post("/exchange", summary="用一次性登录码换取本机账号云会话")
async def cloud_exchange(
    request: Request,
    body: CloudExchangeIn,
    response: Response,
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, object]:
    if not same_origin_request(request):
        raise AuthenticationError("跨站请求被拒绝")

    client = CloudClient(settings.cloud_base_url)
    try:
        session = await client.exchange_code(body.code)
    except (CloudError, httpx.HTTPError) as exc:
        raise AuthenticationError(f"登录码兑换失败：{exc}") from exc

    claims = _validated_cloud_claims(settings, session)
    if claims is None:
        raise AuthenticationError("账号云返回的令牌无效或身份不一致")

    # 只有本机主人（回环直连 / 有效 FLUX_AUTH_TOKEN）能写服务器单例与绑定主人。
    if is_local_owner_request(settings, request):
        _remember_server_session(settings, session)
        _clear_logged_out(settings)
    elif not is_cloud_user_allowed(settings, str(claims["sub"]).strip()):
        # 验签通过但用户不属于本实例：不能假装登录成功。
        # 不种 cookie、不写服务器单例，返回可读错误让前端直接展示——否则前端会
        # 因为随后 GET /session 仍是未登录而把用户送回登录页，形成循环跳转。
        raise PermissionDeniedError(_not_allowed_message(settings))

    _set_auth_cookies(response, request, session)
    return ok(_token_payload(session))


@router.post("/refresh", summary="用 refresh token 续期当前客户端的账号云会话")
async def cloud_refresh(
    request: Request,
    response: Response,
    body: CloudRefreshIn | None = None,
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, object]:
    if not same_origin_request(request):
        raise AuthenticationError("跨站请求被拒绝")

    # Web 不再把 refresh 放进 JS 可读存储：body 缺省时从 HttpOnly cookie 取。
    refresh_token = (body.refresh_token if body is not None else None) or request.cookies.get(
        _REFRESH_COOKIE
    )
    if not refresh_token:
        raise AuthenticationError("缺少 refresh token")

    client = CloudClient(settings.cloud_base_url)
    try:
        session = await client.refresh(refresh_token)
    except CloudError as exc:
        status = exc.status_code if exc.status_code in {401, 403, 429} else 503
        raise AIOSError(str(exc), code="cloud_refresh_failed", http_status=status) from exc
    except httpx.HTTPError as exc:
        raise AIOSError(
            "暂时无法连接账号云，请稍后重试", code="cloud_unavailable", http_status=503
        ) from exc

    claims = _validated_cloud_claims(settings, session)
    if claims is None:
        raise AuthenticationError("账号云返回的令牌无效或身份不一致")

    if is_local_owner_request(settings, request):
        _remember_server_session(settings, session)
    elif not is_cloud_user_allowed(settings, str(claims["sub"]).strip()):
        # 与 exchange 对称：续期回来的用户也必须属于本实例，否则不种登录 cookie。
        raise PermissionDeniedError(_not_allowed_message(settings))

    _set_auth_cookies(response, request, session)
    return ok(_token_payload(session))


@router.post("/logout", summary="退出当前客户端（只清本客户端 cookie，不解绑本机）")
async def cloud_logout(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, object]:
    """只清**这个浏览器 / 客户端**的登录 cookie。

    即使用户是同机直连的本机主人，也不在这里清服务器单例或解绑主人——那会影响
    其它设备与后台同步。解除本机绑定是独立且需要显式确认的操作（`POST /cloud/unbind`）。
    本机主人退出时额外持久化退出标记，阻止无凭据查询自动恢复登录；公网未鉴权退出
    只清自己的 cookie，不写此标记。
    """
    if not same_origin_request(request):
        raise AuthenticationError("跨站请求被拒绝")

    if is_local_owner_request(settings, request):
        _mark_logged_out(settings)
    _clear_auth_cookies(response, request)
    return ok({"authenticated": False})


@router.post("/unbind", summary="解除本机账号云绑定（清除服务器会话，需本机主人鉴权）")
async def cloud_unbind(
    request: Request,
    response: Response,
    settings: Settings = Depends(get_settings_dep),
) -> dict[str, object]:
    """清除服务器单例会话并解绑本机主人。

    这是会波及其它设备与后台同步的高影响操作，因此仍由本机主人鉴权把关：
    回环直连（无转发头）或有效 `FLUX_AUTH_TOKEN`。未鉴权的公网请求不能解绑。
    """
    if not same_origin_request(request):
        raise AuthenticationError("跨站请求被拒绝")

    if not is_local_owner_request(settings, request):
        raise AuthenticationError("只有本机主人可以解除本机绑定")

    clear_session(settings.cloud_session_path)
    clear_owner(settings.cloud_owner_path)
    _clear_logged_out(settings)
    _clear_auth_cookies(response, request)
    return ok({"bound": False})


def _not_allowed_message(settings: Settings) -> str:
    """账号验签通过但不属于本实例时的可展示错误（前端会原样显示）。"""
    if settings.cloud_allowed_user_ids:
        return (
            "当前账号不是本实例允许的用户。请让运维把该账号加入 FLUX_CLOUD_ALLOWED_USERS，"
            "或在本机完成主人绑定后重试。"
        )
    return (
        "当前账号不是本实例允许的用户：本实例还没有绑定主人。"
        "请先在本机（回环直连或带 FLUX_AUTH_TOKEN）完成一次登录绑定主人，"
        "或由运维配置 FLUX_CLOUD_ALLOWED_USERS 后再试。"
    )
