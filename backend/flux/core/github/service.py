"""GitHub 账号与仓库访问。

主路径是 OAuth App 的 Authorization Code（带 PKCE）：App 打开系统浏览器跳到 GitHub
授权页，GitHub 回跳 `FLUX_GITHUB_REDIRECT_URI`（默认是 Flux 后端的统一 HTTPS 回调
`https://flux.qiuli55.top/mobile/api/v1/github/oauth/callback`），服务端用
state + verifier + client_secret 换 access_token。配置了账号云时，state 与 verifier
会登记到云端、token 也托管到云端（一端授权，全端生效）；没有云会话则保持本地加密
落盘。历史上还有设备码流程（无需回调地址与 client_secret）和手工令牌回退，二者
保留以免打断旧脚本，但 App 主 UI 只走授权码。

令牌用密钥库主密钥（`SecretBox`）信封加密后落盘（0600），`status()` 只回登录名 /
头像 / scope 这类展示字段，绝不下发令牌本身。仓库读写都走 REST，私有仓库只要
scope 里有 `repo` 就能看到。
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

import httpx

from flux.cloud.github_connector import CloudConnectorError, GitHubConnectorCloud
from flux.cloud.session import CloudClient, CloudError, load_session, save_session, verify_hs256
from flux.config import Settings
from flux.core.agent_runtime.platforms import secure_file
from flux.core.key_vault.service import KeyVaultService
from flux.errors import ConfigurationError, NotFoundError, ProviderError, ValidationError
from flux.logging import get_logger

logger = get_logger(__name__)

_AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
_DEVICE_CODE_URL = "https://github.com/login/device/code"
_ACCESS_TOKEN_URL = "https://github.com/login/oauth/access_token"
_DEVICE_GRANT = "urn:ietf:params:oauth:grant-type:device_code"
_AUTHORIZATION_GRANT = "authorization_code"

#: 一次设备码登录的最长寿命（GitHub 侧 900 秒），留一点余量兜底
_DEVICE_MAX_SECONDS = 15 * 60.0
#: 已结束的登录会话在内存里保留多久（够前端轮询到终态即可）
_LOGIN_KEEP_SECONDS = 10 * 60.0
#: 授权码回调的 state / PKCE verifier 保留多久（GitHub 授权码 10 分钟有效）
_OAUTH_STATE_SECONDS = 10 * 60.0
#: 列仓库单页上限（GitHub 允许 100）
_MAX_PER_PAGE = 100
#: 令牌密文文件上限：正常只有几百字节
_MAX_ACCOUNT_BYTES = 1 << 20
#: 从账号云读取的 GitHub token 在本机缓存多久（秒）；logout / 权威未连接会立即失效。
_CLOUD_TOKEN_TTL_SECONDS = 60.0
#: 云端暂时不可用（网络错误 / 超时 / 5xx）时允许离线回退本地密文的最长时间（秒）。
#: 以本地登录态的 `updated_at` 为准；超过这个窗口就不再回退，避免无限期使用旧令牌。
_OFFLINE_FALLBACK_SECONDS = 15 * 60.0
#: 授权来源端；未知值一律按桌面端处理（只影响结果页文案）。
_CLIENT_KINDS = frozenset({"mobile", "desktop", "web"})

_PENDING = "pending"

#: 账号云查询结果的三种语义。区分「权威未连接」与「暂时不可用」是本模块的核心：
#: 前者必须清本地缓存并拒绝请求，后者才允许短时离线回退本地密文。
_CLOUD_CONNECTED = "connected"
_CLOUD_DISCONNECTED = "disconnected"
_CLOUD_UNAVAILABLE = "unavailable"


@dataclass
class _OAuthFlow:
    """一次 Authorization Code 授权：state 与 PKCE verifier 只留在服务端。

    `cloud_only` 表示该 state 已成功登记到账号云：此后只能由账号云 `consume-state`
    兑换，本地内存 flow 不再作为成功路径（云端失败时如实报错，而不是偷偷再换一次票）。
    """

    state: str
    code_verifier: str
    redirect_uri: str
    created_at: float
    expires_at: float
    client_kind: str = "desktop"
    cloud_only: bool = False


@dataclass
class _CloudUser:
    """一次请求解析出的账号云身份。

    - `token`：可用的账号云 access token（请求 JWT 或本机会话）；
    - `request_scoped`：token 来自本次请求已验签的 JWT（绝不读写全局本地文件）；
    - `invalidated`：曾有本机会话但已过期且刷新失败（会话已失效）。
    """

    token: str | None = None
    request_scoped: bool = False
    invalidated: bool = False


@dataclass
class _DeviceLogin:
    flow_id: str
    device_code: str
    user_code: str
    verification_uri: str
    interval: float
    created_at: float
    expires_at: float
    status: str = _PENDING
    message: str = ""
    next_poll_at: float = 0.0

    def public(self) -> dict[str, Any]:
        return {
            "flow_id": self.flow_id,
            "status": self.status,
            "user_code": self.user_code,
            "verification_uri": self.verification_uri,
            "message": self.message,
            "expires_in": max(0, int(self.expires_at - time.monotonic())),
        }


class GitHubService:
    """GitHub 登录态、仓库浏览与提交。登录会话只存内存，进程重启即失效。"""

    def __init__(self, settings: Settings, key_vault: KeyVaultService) -> None:
        self._settings = settings
        self._vault = key_vault
        self._logins: dict[str, _DeviceLogin] = {}
        self._oauth_flows: dict[str, _OAuthFlow] = {}
        self._client: httpx.AsyncClient | None = None
        self._cloud = GitHubConnectorCloud(settings)
        #: 账号云 token 缓存：按用户身份（access token）分区，避免进程级单一缓存
        #: 让不同账号互相命中（D1 跨账号隔离）。值为 (过期时刻, token)。
        self._cloud_token_cache: dict[str, tuple[float, str]] = {}
        self._account: dict[str, Any] | None = None
        self._loaded = False

    # --- 路径与连接 ---

    @property
    def account_path(self) -> Path:
        return self._settings.github_account_path

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self._settings.github_api_base,
                timeout=self._settings.github_http_timeout_seconds,
                headers={
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                    "User-Agent": "flux-agent",
                },
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
        await self._cloud.aclose()

    # --- 登录态落盘 ---

    def _load(self) -> dict[str, Any] | None:
        if self._loaded:
            return self._account
        self._loaded = True
        path = self.account_path
        try:
            if not path.is_file() or path.stat().st_size > _MAX_ACCOUNT_BYTES:
                self._account = None
                return None
            data = json.loads(path.read_text(encoding="utf-8"))
            sealed = str(data.get("token") or "")
            secret = self._vault.open_text(base64.b64decode(sealed)) if sealed else ""
        except (OSError, ValueError, KeyError):
            logger.warning("GitHub 登录态不可读 path=%s", path)
            self._account = None
            return None
        if not secret:
            self._account = None
            return None
        self._account = {**data, "secret": secret}
        return self._account

    def _persist(
        self,
        token: str,
        profile: dict[str, Any],
        *,
        kind: str,
        scopes: str,
    ) -> None:
        path = self.account_path
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            os.chmod(path.parent, 0o700)
        except OSError:
            pass
        record = {
            "token": base64.b64encode(self._vault.seal_text(token)).decode("ascii"),
            "login": profile.get("login"),
            "name": profile.get("name"),
            "avatar_url": profile.get("avatar_url"),
            "token_kind": kind,
            "scopes": scopes,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        tmp = path.with_name(path.name + ".tmp")
        try:
            tmp.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
            secure_file(tmp)
            tmp.replace(path)
        except OSError as exc:
            raise ConfigurationError(
                "GitHub 登录态写入失败",
                details={"path": str(path), "error": str(exc)},
            ) from exc
        if not secure_file(path):
            logger.warning("GitHub 登录态文件权限弱化 path=%s", path)
        self._account = {**record, "secret": token}
        self._loaded = True
        logger.info("GitHub 账号已保存 login=%s kind=%s", record.get("login"), kind)

    async def _token(self, cloud_access_token: str | None = None) -> str:
        """解析本次请求应使用的 GitHub token。

        优先级：

        1. 请求携带已验签的账号云 JWT：严格以该账号的云端为准；绝不读取 / 写入本机
           全局 `account.json`（可能属于另一个账号），token 缓存按用户分区。
        2. 本机有账号云会话：以本机会话用户为准走账号云。
        3. 都没有：回退本机手工 PAT / 设备码登录态（只写本机的产品边界）。

        云端明确「未连接」（404 / connected=false）是权威结论，必须拒绝。只有网络
        错误 / 超时 / 5xx 才允许短时离线回退本地密文，且受 `_OFFLINE_FALLBACK_SECONDS`
        上限约束；401 / 403 / 其它 4xx / 非 JSON / 200 无 token 一律不得回退。
        """
        if self._cloud_configured() or self._is_cloud_token(cloud_access_token or ""):
            user = await self._resolve_cloud_user(cloud_access_token)
            if user.token:
                state, cloud_token = await self._cloud_token_state(user.token)
                if state == _CLOUD_CONNECTED and cloud_token:
                    return cloud_token
                if state == _CLOUD_DISCONNECTED:
                    self._mark_disconnected(user.token, scoped=user.request_scoped)
                    raise ConfigurationError(
                        "尚未连接 GitHub 账号",
                        details={
                            "hint": (
                                "请重新连接 GitHub"
                                if user.request_scoped
                                else "账号云显示 GitHub 已断开，请重新连接"
                            )
                        },
                    )
                # _CLOUD_UNAVAILABLE：网络错误 / 超时 / 5xx
                self._cloud_token_cache.pop(user.token, None)
                if user.request_scoped:
                    # 请求 JWT 时没有（也不允许使用）全局本地密文可回退。
                    raise ConfigurationError(
                        "账号云暂时不可用，请稍后重试",
                        details={"hint": "本次请求携带账号云令牌，不能回退本机令牌"},
                    )
                if not self._offline_fallback_allowed():
                    raise ConfigurationError(
                        "账号云暂时不可用，且本地缓存已超过离线可用时限，请稍后重试",
                        details={"hint": "请保持网络畅通后重新连接 GitHub"},
                    )
            elif user.invalidated:
                self._reject_invalid_session_cache()
        account = self._load()
        if account is None:
            raise ConfigurationError(
                "尚未连接 GitHub 账号",
                details={"hint": "先在 App 里登录 GitHub，或粘贴 Personal Access Token"},
            )
        return str(account.get("secret") or "")

    async def _cloud_token_state(self, user_token: str) -> tuple[str, str | None]:
        """读取账号云托管 token，返回 (状态, token)。

        - 404 / 200 无 token：账号云确认未连接或会话失效（权威，不得回退）；
        - 网络错误 / 超时 / 5xx：暂时不可用，调用方可以短时离线回退；
        - 401 / 403 / 其它 4xx / 非 JSON：会话失效或云端异常，不得回退；
        - 已返回 token：已连接。
        """
        now = time.monotonic()
        cached = self._cloud_token_cache.get(user_token)
        if cached is not None and now < cached[0]:
            return (_CLOUD_CONNECTED, cached[1])
        try:
            data = await self._cloud.get_token(user_token)
        except CloudConnectorError as exc:
            if exc.retryable:
                logger.warning("账号云 GitHub 令牌读取暂时失败，允许短时离线回退：%s", exc)
                return (_CLOUD_UNAVAILABLE, None)
            logger.warning("账号云 GitHub 令牌读取被拒，不回退本地缓存：%s", exc)
            return (_CLOUD_DISCONNECTED, None)
        if data is None:
            return (_CLOUD_DISCONNECTED, None)
        token = str(data.get("access_token") or "")
        if not token:
            # 云端声称已连接却没给令牌：按会话失效处理，绝不回退本地密文。
            logger.warning("账号云声称已连接却未返回 GitHub token，按会话失效处理")
            return (_CLOUD_DISCONNECTED, None)
        self._cloud_token_cache[user_token] = (now + _CLOUD_TOKEN_TTL_SECONDS, token)
        return (_CLOUD_CONNECTED, token)

    def _mark_disconnected(self, cache_key: str, *, scoped: bool) -> None:
        """把某个用户的云端缓存标记为未连接。

        请求 JWT 时绝不触碰本机全局登录态（它可能属于另一个账号）；只有本机会话
        路径才清理全局 `account.json`。
        """
        self._cloud_token_cache.pop(cache_key, None)
        if scoped:
            return
        self._clear_local_account()

    def _invalid_cloud_cache(self) -> bool:
        """本机登录态是否来自云端 OAuth（云会话失效后必须拒绝使用）。"""
        account = self._load()
        return account is not None and str(account.get("token_kind") or "") == "oauth"

    def _reject_invalid_session_cache(self) -> None:
        """云会话已过期且刷新失败：不得把本地云端 OAuth 密文当成本地登录用。

        纯手工 PAT（token_kind=pat）与从未有过云会话的本地路径不受影响。
        """
        if not self._invalid_cloud_cache():
            return
        self._cloud_token_cache.clear()
        raise ConfigurationError(
            "账号云会话已失效，请重新登录账号云后再使用 GitHub",
            details={"hint": "本机缓存的云端 GitHub 授权已不可信，请重新连接"},
        )

    def _offline_fallback_allowed(self) -> bool:
        """本地密文是否仍在允许离线回退的时限内（以登录态 updated_at 为准）。"""
        account = self._load()
        if account is None:
            return False
        raw = str(account.get("updated_at") or "").strip()
        if not raw:
            return False
        try:
            updated = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return False
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - updated).total_seconds()
        return abs(age) <= _OFFLINE_FALLBACK_SECONDS

    def _clear_local_account(self) -> bool:
        """清掉本机登录态（文件 + 内存 + 云端 token 缓存），返回是否删除了文件。

        删除失败必须显式报错，不能静默留下可用的本地密文。错误 details 只回文件名，
        不暴露完整绝对路径。
        """
        path = self.account_path
        removed = False
        try:
            if path.exists():
                path.unlink()
                removed = True
        except OSError as exc:
            raise ConfigurationError(
                "清理本机 GitHub 登录态失败",
                details={"file": path.name, "error": str(exc)},
            ) from exc
        self._account = None
        self._loaded = True
        self._cloud_token_cache.clear()
        return removed

    # --- 状态 ---

    def status(self) -> dict[str, Any]:
        account = self._load()
        if account is None:
            return {
                "logged_in": False,
                "login": None,
                "name": None,
                "avatar_url": None,
                "token_kind": None,
                "scopes": None,
                "updated_at": None,
                "device_flow_ready": bool((self._settings.github_client_id or "").strip()),
                "oauth_ready": self.oauth_ready,
                "oauth_redirect_uri": self.oauth_redirect_uri,
                "pending_login": self._latest_pending(),
            }
        return {
            "logged_in": True,
            "login": account.get("login"),
            "name": account.get("name"),
            "avatar_url": account.get("avatar_url"),
            "token_kind": account.get("token_kind"),
            "scopes": account.get("scopes"),
            "updated_at": account.get("updated_at"),
            "device_flow_ready": bool((self._settings.github_client_id or "").strip()),
            "oauth_ready": self.oauth_ready,
            "oauth_redirect_uri": self.oauth_redirect_uri,
            "pending_login": self._latest_pending(),
        }

    async def current_status(self, cloud_access_token: str | None = None) -> dict[str, Any]:
        """返回当前请求视角的 GitHub 登录态。

        请求携带已验签的账号云 JWT 时，严格以该账号的云端状态为准：不读取、也不写入
        本机全局 `account.json`（它可能属于另一个账号）。无 JWT、只有本机云会话时，
        以本机会话用户为准；云端「未连接」（404 / connected=false）仍是权威结论。
        只有网络错误 / 超时 / 5xx 且本地缓存未超过离线时限时，才回退本地展示。
        """
        if self._cloud_configured() or self._is_cloud_token(cloud_access_token or ""):
            user = await self._resolve_cloud_user(cloud_access_token)
            if user.token:
                try:
                    data = await self._cloud.get_status(user.token)
                except CloudConnectorError as exc:
                    if exc.retryable:
                        self._cloud_token_cache.pop(user.token, None)
                        if not user.request_scoped and self._offline_fallback_allowed():
                            logger.warning("账号云 GitHub 状态暂时不可用，短时回退本地缓存")
                            return self.status()
                        logger.warning("账号云 GitHub 状态暂时不可用且不能回退，返回未连接")
                        return self._status_from_cloud({"connected": False})
                    logger.warning("账号云 GitHub 状态读取被拒，按会话失效处理：%s", exc)
                    self._mark_disconnected(user.token, scoped=user.request_scoped)
                    return self._status_from_cloud({"connected": False})
                if data is None:
                    # 404：账号云确认没有连接，不能回显本地残留登录态。
                    self._mark_disconnected(user.token, scoped=user.request_scoped)
                    return self._status_from_cloud({"connected": False})
                if not bool(data.get("connected")):
                    self._mark_disconnected(user.token, scoped=user.request_scoped)
                return self._status_from_cloud(data)
            if user.invalidated:
                # 曾有本机云会话但已过期且刷新失败：不得回显云端 OAuth 本地缓存。
                self._cloud_token_cache.clear()
                if self._invalid_cloud_cache():
                    return self._status_from_cloud({"connected": False})
                return self.status()
            if user.request_scoped:  # pragma: no cover - 合法 JWT 一定带 token
                return self._status_from_cloud({"connected": False})
        return self.status()

    def _status_from_cloud(self, data: dict[str, Any]) -> dict[str, Any]:
        """把账号云的状态字段映射成前端现有的 status 形状；永不下发 token。"""
        connected = bool(data.get("connected"))
        return {
            "logged_in": connected,
            "login": data.get("github_login") if connected else None,
            "name": data.get("github_name") if connected else None,
            "avatar_url": data.get("github_avatar_url") if connected else None,
            "token_kind": "oauth" if connected else None,
            "scopes": data.get("scope") if connected else None,
            "updated_at": data.get("updated_at"),
            "device_flow_ready": bool((self._settings.github_client_id or "").strip()),
            "oauth_ready": self.oauth_ready,
            "oauth_redirect_uri": self.oauth_redirect_uri,
            "pending_login": self._latest_pending(),
        }

    def _cloud_configured(self) -> bool:
        return self._cloud.configured()

    def _is_cloud_token(self, token: str) -> bool:
        secret = (self._settings.cloud_secret_key or "").strip()
        if not secret or not token:
            return False
        payload = verify_hs256(token, secret)
        return payload is not None and payload.get("typ") == "access"

    async def _resolve_cloud_user(self, provided: str | None = None) -> _CloudUser:
        """解析本次请求的账号云身份：先用请求里已验证的 JWT，再读本机会话。

        请求 JWT 直接标记为 `request_scoped`（调用方不得触碰全局本地文件）。
        本机会话过期时用 refresh token 续期；续期失败标记 `invalidated`，让调用方
        拒绝使用本地云端 OAuth 缓存（而不是当成「无云会话」回退）。
        """
        if provided and self._is_cloud_token(provided):
            return _CloudUser(token=provided, request_scoped=True)
        session = load_session(self._settings.cloud_session_path)
        if session is None:
            return _CloudUser()
        if session.expired:
            if not session.refresh_token:
                return _CloudUser(invalidated=True)
            try:
                refreshed = await CloudClient(self._cloud.base_url).refresh(session.refresh_token)
            except (CloudError, httpx.HTTPError):
                return _CloudUser(invalidated=True)
            save_session(self._settings.cloud_session_path, refreshed)
            session = refreshed
        return _CloudUser(token=session.access_token or None)

    async def _cloud_user_token(self, provided: str | None = None) -> str | None:
        """兼容包装：只取 access token，不关心来源标记。"""
        return (await self._resolve_cloud_user(provided)).token

    @property
    def oauth_redirect_uri(self) -> str:
        """授权回跳地址；未配置时回落到手机端的自定义 scheme。"""
        return (self._settings.github_redirect_uri or "").strip() or "flux://github-link"

    @property
    def oauth_ready(self) -> bool:
        """授权码换票需要 client_id + client_secret 都配置齐全。"""
        return bool(
            (self._settings.github_client_id or "").strip()
            and (self._settings.github_client_secret or "").strip()
        )

    # --- Authorization Code 登录（浏览器跳转 + PKCE） ---

    async def start_oauth(
        self,
        client_kind: str = "desktop",
        cloud_access_token: str | None = None,
    ) -> dict[str, Any]:
        """创建 state + PKCE verifier，返回 GitHub 授权页地址。

        verifier 只留在服务端；客户端拿到的 state 是一次性凭据，兑换时
        必须原样带回。配置了账号云且有云会话时，state + verifier 会登记到
        账号云，GitHub 回跳后由统一 HTTPS 回调消费（一端授权，全端生效）。
        """
        client_id = (self._settings.github_client_id or "").strip()
        if not client_id:
            raise ConfigurationError(
                "未配置 GitHub OAuth App 的 client_id",
                details={"setting": "FLUX_GITHUB_CLIENT_ID"},
            )
        self._reap_oauth()
        kind = _normalize_client_kind(client_kind)
        verifier = _pkce_verifier()
        state = secrets.token_urlsafe(32)
        redirect_uri = self.oauth_redirect_uri
        now = time.monotonic()
        self._oauth_flows[state] = _OAuthFlow(
            state=state,
            code_verifier=verifier,
            redirect_uri=redirect_uri,
            created_at=now,
            expires_at=now + _OAUTH_STATE_SECONDS,
            client_kind=kind,
        )
        if self._cloud_configured():
            user_token = await self._cloud_user_token(cloud_access_token)
            if user_token:
                try:
                    await self._cloud.register_state(
                        user_token,
                        state=state,
                        code_verifier=verifier,
                        client_kind=kind,
                    )
                except CloudConnectorError as exc:
                    self._oauth_flows.pop(state, None)
                    raise ConfigurationError(
                        "GitHub 授权状态登记到账号云失败，请检查账号云登录状态后重试",
                        details={"reason": str(exc)},
                    ) from exc
                # 已登记到账号云的 state 只允许云端消费：本地 flow 不再作为成功兑换路径。
                flow = self._oauth_flows.get(state)
                if flow is not None:
                    flow.cloud_only = True
                logger.info("GitHub 授权状态已登记到账号云 kind=%s", kind)
        params = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": self._settings.github_scopes,
            "state": state,
            "code_challenge": _pkce_challenge(verifier),
            "code_challenge_method": "S256",
            "allow_signup": "true",
        }
        logger.info("GitHub 授权码登录开始 redirect=%s", redirect_uri)
        return {
            "state": state,
            "authorize_url": f"{_AUTHORIZE_URL}?{urlencode(params)}",
            "redirect_uri": redirect_uri,
            "expires_in": int(_OAUTH_STATE_SECONDS),
            "oauth_ready": self.oauth_ready,
        }

    async def complete_oauth(self, code: str, state: str) -> dict[str, Any]:
        """用浏览器带回的 code + state 换 access_token。

        先尝试账号云的 HMAC `consume-state`（一次性）；云端没有该 state 时回退
        本地内存。state 来自云端则把 token 托管回账号云，成功响应里附
        `client_kind` 供结果页决定是否拉起 App，但永远不下发 token。
        """
        value = (code or "").strip()
        if not value:
            raise ValidationError("缺少 GitHub 授权码", details={"param": "code"})
        clean_state = (state or "").strip()
        flow: _OAuthFlow | None = None
        cloud_context: dict[str, Any] | None = None
        cloud_failure: CloudConnectorError | None = None
        if self._cloud_configured():
            try:
                cloud_context = await self._cloud.consume_state(clean_state)
            except CloudConnectorError as exc:
                cloud_failure = exc
        if cloud_context is not None:
            # 云端已成功消费 state：本机内存里的同一 state 必须立即作废，杜绝重放。
            self._oauth_flows.pop(clean_state, None)
            verifier = str(cloud_context.get("code_verifier") or "")
            if not verifier:
                raise ProviderError("账号云未返回 GitHub PKCE verifier，请重新连接 GitHub")
            user_id = _positive_int(cloud_context.get("user_id"))
            if user_id is None:
                raise ProviderError("账号云授权状态缺少有效的用户标识，请重新连接 GitHub")
            client_kind = _normalize_client_kind(str(cloud_context.get("client_kind") or ""))
            redirect_uri = self.oauth_redirect_uri
        else:
            flow = self._oauth_flows.pop(clean_state, None)
            if flow is None:
                if cloud_failure is not None:
                    raise ConfigurationError(
                        "无法从账号云读取 GitHub 授权状态，请稍后重试",
                        details={"reason": str(cloud_failure)},
                    ) from cloud_failure
                raise ValidationError(
                    "授权状态已失效，请重新连接 GitHub",
                    details={"param": "state"},
                )
            if flow.cloud_only:
                # 登记到账号云的 state 只允许云端消费：云端失败时如实报错，
                # 不能回退本地再换一次票（否则重放 / 跨端行为不一致）。
                raise ConfigurationError(
                    "无法从账号云读取 GitHub 授权状态，请稍后重试",
                    details={
                        "reason": (str(cloud_failure) if cloud_failure else "云端未找到授权状态")
                    },
                )
            if time.monotonic() > flow.expires_at:
                raise ValidationError("授权已过期，请重新连接 GitHub", details={"param": "state"})
            verifier = flow.code_verifier
            redirect_uri = flow.redirect_uri
            client_kind = flow.client_kind
            user_id = 0
        client_id = (self._settings.github_client_id or "").strip()
        client_secret = (self._settings.github_client_secret or "").strip()
        if not client_secret:
            raise ConfigurationError(
                "未配置 GitHub OAuth App 的 client_secret，无法用授权码换取令牌",
                details={"setting": "FLUX_GITHUB_CLIENT_SECRET"},
            )
        data = await self._post_form(
            _ACCESS_TOKEN_URL,
            {
                "client_id": client_id,
                "client_secret": client_secret,
                "code": value,
                "redirect_uri": redirect_uri,
                "grant_type": _AUTHORIZATION_GRANT,
                "code_verifier": verifier,
            },
        )
        error = str(data.get("error") or "")
        if error:
            raise ProviderError(
                _oauth_error_message(error, str(data.get("error_description") or "")),
                details={"error": error},
            )
        token = str(data.get("access_token") or "")
        if not token:
            raise ProviderError("GitHub 未返回 access_token", details={"response": data})
        profile, scopes = await self._fetch_user(token)
        scope_value = scopes or str(data.get("scope") or "")
        if cloud_context is not None:
            try:
                await self._cloud.put_connection(
                    user_id=user_id,
                    github_token=token,
                    token_type=str(data.get("token_type") or "bearer"),
                    scope=scope_value,
                    github_login=str(profile.get("login") or ""),
                    github_name=str(profile.get("name") or ""),
                    github_avatar_url=str(profile.get("avatar_url") or ""),
                )
            except CloudConnectorError as exc:
                # 云端托管失败时不写入本机全局 account.json：那份缓存无法撤销、会串账号，
                # 且下次云端 404 会被立刻清掉，声称「本机已保留」具有误导性。
                self._cloud_token_cache.clear()
                raise ConfigurationError(
                    "GitHub 已授权，但托管到账号云失败，请稍后重试或重新连接 GitHub",
                    details={"reason": str(exc)},
                ) from exc
            # 云端托管成功：不在本机全局 account.json 留副本（有请求 JWT 的路径同样不得
            # 读取它），避免不同账号互相串用。
            self._cloud_token_cache.clear()
            result = self._status_from_cloud(
                {
                    "connected": True,
                    "github_login": profile.get("login"),
                    "github_name": profile.get("name"),
                    "github_avatar_url": profile.get("avatar_url"),
                    "scope": scope_value,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }
            )
        else:
            self._persist(token, profile, kind="oauth", scopes=scope_value)
            result = self.status()
        logger.info(
            "GitHub 授权码登录成功 login=%s cloud=%s",
            profile.get("login"),
            cloud_context is not None,
        )
        return {**result, "client_kind": client_kind}

    def _reap_oauth(self) -> None:
        now = time.monotonic()
        for state, flow in list(self._oauth_flows.items()):
            if now - flow.created_at > _OAUTH_STATE_SECONDS:
                self._oauth_flows.pop(state, None)

    # --- 设备码登录 ---

    async def start_device_login(self) -> dict[str, Any]:
        """申请设备码；返回授权地址与用户码，前端引导用户去浏览器授权。"""
        self._reap()
        existing = self._latest_pending()
        if existing is not None:
            return existing
        client_id = (self._settings.github_client_id or "").strip()
        if not client_id:
            raise ConfigurationError(
                "未配置 GitHub OAuth App 的 client_id",
                details={"setting": "FLUX_GITHUB_CLIENT_ID"},
            )
        data = await self._post_form(
            _DEVICE_CODE_URL,
            {
                "client_id": client_id,
                "scope": self._settings.github_scopes,
            },
        )
        if data.get("error"):
            raise ProviderError(
                _device_error_message(str(data.get("error"))),
                details={"error": data.get("error")},
            )
        device_code = str(data.get("device_code") or "")
        user_code = str(data.get("user_code") or "")
        verification_uri = str(data.get("verification_uri") or "")
        if not device_code or not user_code:
            raise ProviderError("GitHub 未返回设备码", details={"response": data})
        interval = float(data.get("interval") or 5)
        now = time.monotonic()
        login = _DeviceLogin(
            flow_id=uuid.uuid4().hex[:12],
            device_code=device_code,
            user_code=user_code,
            verification_uri=verification_uri,
            interval=max(1.0, interval),
            created_at=now,
            expires_at=now
            + min(float(data.get("expires_in") or _DEVICE_MAX_SECONDS), _DEVICE_MAX_SECONDS),
        )
        self._logins[login.flow_id] = login
        logger.info("GitHub 设备码登录开始 flow=%s", login.flow_id)
        return login.public()

    async def device_login_state(self, flow_id: str) -> dict[str, Any] | None:
        login = self._logins.get((flow_id or "").strip())
        if login is None:
            return None
        now = time.monotonic()
        if login.status == _PENDING and now >= login.expires_at:
            login.status = "expired"
            login.message = "授权码已过期，请重新发起登录"
        if login.status == _PENDING and now >= login.next_poll_at:
            await self._poll_device(login)
        return login.public()

    async def _poll_device(self, login: _DeviceLogin) -> None:
        login.next_poll_at = time.monotonic() + login.interval
        client_id = (self._settings.github_client_id or "").strip()
        try:
            data = await self._post_form(
                _ACCESS_TOKEN_URL,
                {
                    "client_id": client_id,
                    "device_code": login.device_code,
                    "grant_type": _DEVICE_GRANT,
                },
            )
        except ProviderError as exc:
            login.message = exc.message
            return
        error = str(data.get("error") or "")
        if error == "authorization_pending":
            return
        if error == "slow_down":
            login.interval += 5
            return
        if error:
            login.status = "expired" if error == "expired_token" else "failed"
            login.message = _device_error_message(error)
            return
        token = str(data.get("access_token") or "")
        if not token:
            login.status = "failed"
            login.message = "GitHub 未返回 access_token"
            return
        try:
            profile, scopes = await self._fetch_user(token)
        except ProviderError as exc:
            login.status = "failed"
            login.message = exc.message
            return
        self._persist(token, profile, kind="oauth", scopes=scopes or str(data.get("scope") or ""))
        login.status = "success"
        login.message = ""
        logger.info("GitHub 设备码登录成功 flow=%s", login.flow_id)

    def _latest_pending(self) -> dict[str, Any] | None:
        pending = [item for item in self._logins.values() if item.status == _PENDING]
        if not pending:
            return None
        return max(pending, key=lambda item: item.created_at).public()

    def _reap(self) -> None:
        now = time.monotonic()
        for flow_id, login in list(self._logins.items()):
            finished = login.status != _PENDING
            if finished and now - login.created_at > _LOGIN_KEEP_SECONDS:
                self._logins.pop(flow_id, None)

    # --- 令牌 ---

    async def save_token(self, token: str, *, kind: str = "pat") -> dict[str, Any]:
        """校验并保存手工提供的令牌（Personal Access Token / 其他 OAuth 令牌）。"""
        value = (token or "").strip()
        if not value:
            raise ValidationError("令牌不能为空", details={"param": "token"})
        profile, scopes = await self._fetch_user(value)
        self._persist(value, profile, kind=kind, scopes=scopes)
        return self.status()

    async def logout(self, *, cloud_access_token: str | None = None) -> dict[str, Any]:
        """断开 GitHub：有云凭据时先删云端托管连接，再清本地缓存。

        云端暂时不可用（网络错误 / 超时 / 5xx）时不能假装成功：保留本地状态并抛出
        中文领域错误，便于稍后重试。云端明确拒绝（401 / 403 等）时，本机令牌已经无法
        再撤销：先清掉本机凭据，再明确告诉用户账号云未能解绑、请稍后在账号云侧确认。
        404 视为云端本来就没连接（`allow_404=True` 已返回 None）。

        请求携带账号云 JWT 时只清理该账号的缓存，绝不读写本机全局 `account.json`。
        """
        cloud_removed = False
        scoped = False
        cache_key: str | None = None
        if self._cloud_configured() or self._is_cloud_token(cloud_access_token or ""):
            user = await self._resolve_cloud_user(cloud_access_token)
            scoped = user.request_scoped
            if user.token:
                cache_key = user.token
                try:
                    await self._cloud.delete_connection(user.token)
                    cloud_removed = True
                except CloudConnectorError as exc:
                    if exc.retryable:
                        # 5xx / 网络：保留本地以便重试，不要清掉唯一能撤销的凭据。
                        logger.warning("账号云 GitHub 解绑暂时失败：%s", exc)
                        raise ProviderError(
                            "无法从账号云断开 GitHub，请稍后重试",
                            details={"reason": str(exc)},
                        ) from exc
                    # 401 / 403 等：继续保留本机令牌也无法撤销，先清理再如实报错。
                    logger.warning("账号云 GitHub 解绑被拒（%s），先清本机凭据", exc)
                    self._cloud_token_cache.pop(cache_key, None)
                    if not scoped:
                        self._clear_local_account()
                    message = (
                        "账号云未能解绑 GitHub，请稍后在账号云侧确认连接是否已断开"
                        if scoped
                        else "账号云未能解绑 GitHub，本机登录态已清除；"
                        "请稍后在账号云侧确认连接是否已断开"
                    )
                    raise ProviderError(message, details={"reason": str(exc)}) from exc
        if cache_key is not None:
            self._cloud_token_cache.pop(cache_key, None)
        removed = False if scoped else self._clear_local_account()
        for login in self._logins.values():
            if login.status == _PENDING:
                login.status = "cancelled"
                login.message = "已退出登录"
        logger.info("GitHub 账号已退出 removed=%s cloud=%s", removed, cloud_removed)
        return {
            "removed": removed or cloud_removed,
            "status": await self.current_status(cloud_access_token=cloud_access_token),
        }

    # --- 仓库 ---

    async def list_repos(
        self,
        *,
        page: int = 1,
        per_page: int = 50,
        cloud_access_token: str | None = None,
    ) -> dict[str, Any]:
        page = max(1, int(page))
        per_page = min(max(1, int(per_page)), _MAX_PER_PAGE)
        rows = await self._request(
            "GET",
            "/user/repos",
            cloud_access_token=cloud_access_token,
            params={
                "affiliation": "owner,collaborator,organization_member",
                "sort": "updated",
                "direction": "desc",
                "per_page": per_page,
                "page": page,
            },
        )
        repos = [_repo_view(item) for item in (rows or []) if isinstance(item, dict)]
        return {"repos": repos, "page": page, "per_page": per_page, "count": len(repos)}

    async def get_repo(
        self, owner: str, repo: str, *, cloud_access_token: str | None = None
    ) -> dict[str, Any]:
        data = await self._request(
            "GET",
            f"/repos/{_seg(owner)}/{_seg(repo)}",
            cloud_access_token=cloud_access_token,
        )
        return _repo_view(data if isinstance(data, dict) else {})

    async def list_branches(
        self, owner: str, repo: str, *, cloud_access_token: str | None = None
    ) -> list[dict[str, Any]]:
        rows = await self._request(
            "GET",
            f"/repos/{_seg(owner)}/{_seg(repo)}/branches",
            cloud_access_token=cloud_access_token,
            params={"per_page": _MAX_PER_PAGE},
        )
        return [
            {"name": item.get("name"), "sha": (item.get("commit") or {}).get("sha")}
            for item in (rows or [])
            if isinstance(item, dict)
        ]

    async def read_file(
        self,
        owner: str,
        repo: str,
        path: str,
        *,
        ref: str | None = None,
        cloud_access_token: str | None = None,
    ) -> dict[str, Any]:
        target = _clean_path(path)
        params = {"ref": ref} if ref else None
        try:
            data = await self._request(
                "GET",
                f"/repos/{_seg(owner)}/{_seg(repo)}/contents/{_quote_path(target)}",
                cloud_access_token=cloud_access_token,
                params=params,
            )
        except NotFoundError as exc:
            raise NotFoundError(f"仓库里没有这个文件：{target}", details={"path": target}) from exc
        if isinstance(data, list):
            raise ValidationError("目标路径是目录，请指定具体文件", details={"path": target})
        if not isinstance(data, dict):
            raise ProviderError("GitHub 返回了无法识别的文件内容", details={"path": target})
        content = str(data.get("content") or "")
        encoding = str(data.get("encoding") or "base64")
        if encoding == "base64":
            raw = base64.b64decode(content.encode("ascii"))
            text = raw.decode("utf-8", errors="replace")
        else:
            text = content
        return {
            "path": data.get("path") or target,
            "ref": ref,
            "sha": data.get("sha"),
            "size": data.get("size"),
            "content": text,
            "html_url": data.get("html_url"),
        }

    async def commit_files(
        self,
        owner: str,
        repo: str,
        *,
        branch: str,
        message: str,
        files: list[dict[str, Any]],
        cloud_access_token: str | None = None,
    ) -> dict[str, Any]:
        """按文件逐个提交到指定分支（Contents API）；已存在的文件自动带上 sha。"""
        if not files:
            raise ValidationError("files 不能为空", details={"param": "files"})
        commit_message = (message or "").strip()
        if not commit_message:
            raise ValidationError("提交信息不能为空", details={"param": "message"})
        target_branch = (branch or "").strip()
        if not target_branch:
            raise ValidationError("必须指定分支", details={"param": "branch"})

        results: list[dict[str, Any]] = []
        for item in files:
            target = _clean_path(str(item.get("path") or ""))
            content = item.get("content")
            if not isinstance(content, str):
                raise ValidationError(
                    "每个文件都必须带字符串类型的 content", details={"path": target}
                )
            sha = await self._existing_sha(
                owner, repo, target, target_branch, cloud_access_token=cloud_access_token
            )
            body: dict[str, Any] = {
                "message": commit_message,
                "content": base64.b64encode(content.encode("utf-8")).decode("ascii"),
                "branch": target_branch,
            }
            if sha:
                body["sha"] = sha
            data = await self._request(
                "PUT",
                f"/repos/{_seg(owner)}/{_seg(repo)}/contents/{_quote_path(target)}",
                cloud_access_token=cloud_access_token,
                json=body,
            )
            commit = (data or {}).get("commit") if isinstance(data, dict) else {}
            results.append(
                {
                    "path": target,
                    "created": not bool(sha),
                    "commit": (commit or {}).get("sha"),
                    "html_url": ((commit or {}).get("html_url")),
                }
            )
        return {
            "owner": owner,
            "repo": repo,
            "branch": target_branch,
            "message": commit_message,
            "files": results,
        }

    async def create_pull_request(
        self,
        owner: str,
        repo: str,
        *,
        title: str,
        head: str,
        base: str,
        body: str = "",
        cloud_access_token: str | None = None,
    ) -> dict[str, Any]:
        values = {"title": title, "head": head, "base": base, "body": body}
        if not (title or "").strip() or not (head or "").strip() or not (base or "").strip():
            raise ValidationError("title / head / base 都不能为空", details={"param": "title"})
        data = await self._request(
            "POST",
            f"/repos/{_seg(owner)}/{_seg(repo)}/pulls",
            cloud_access_token=cloud_access_token,
            json=values,
        )
        return _pr_view(data if isinstance(data, dict) else {})

    async def list_pull_requests(
        self,
        owner: str,
        repo: str,
        *,
        state: str = "open",
        cloud_access_token: str | None = None,
    ) -> list[dict[str, Any]]:
        rows = await self._request(
            "GET",
            f"/repos/{_seg(owner)}/{_seg(repo)}/pulls",
            cloud_access_token=cloud_access_token,
            params={"state": state, "per_page": _MAX_PER_PAGE},
        )
        return [_pr_view(item) for item in (rows or []) if isinstance(item, dict)]

    async def _existing_sha(
        self,
        owner: str,
        repo: str,
        path: str,
        branch: str,
        *,
        cloud_access_token: str | None = None,
    ) -> str | None:
        try:
            data = await self._request(
                "GET",
                f"/repos/{_seg(owner)}/{_seg(repo)}/contents/{_quote_path(path)}",
                cloud_access_token=cloud_access_token,
                params={"ref": branch},
            )
        except NotFoundError:
            return None
        if isinstance(data, dict):
            value = str(data.get("sha") or "")
            return value or None
        return None

    # --- HTTP 基础 ---

    async def _post_form(self, url: str, data: dict[str, Any]) -> dict[str, Any]:
        try:
            response = await self._http().post(
                url, data=data, headers={"Accept": "application/json"}
            )
        except httpx.HTTPError as exc:
            raise ProviderError(f"连接 GitHub 失败：{exc}", details={"url": url}) from exc
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError(
                f"GitHub 返回了非 JSON 响应（{response.status_code}）", details={"url": url}
            ) from exc
        if response.status_code >= 400 and not payload.get("error"):
            payload = {**payload, "error": "http_error"}
        return payload if isinstance(payload, dict) else {}

    async def _request(
        self,
        method: str,
        path: str,
        *,
        cloud_access_token: str | None = None,
        **kwargs: Any,
    ) -> Any:
        token = await self._token(cloud_access_token)
        try:
            response = await self._http().request(
                method,
                path,
                headers={"Authorization": f"Bearer {token}"},
                **kwargs,
            )
        except httpx.TimeoutException as exc:
            raise ProviderError("GitHub 请求超时", details={"path": path}) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"连接 GitHub 失败：{exc}", details={"path": path}) from exc
        if response.status_code == 404:
            raise NotFoundError("GitHub 资源不存在", details={"path": path})
        if response.status_code == 401:
            raise ProviderError(
                "GitHub 令牌已失效，请重新登录",
                details={"status": 401, "path": path},
            )
        if response.status_code == 403:
            raise ProviderError(
                "GitHub 拒绝了请求（权限不足或触发限流）",
                details={"status": 403, "path": path, "body": _tail(response.text)},
            )
        if response.status_code >= 400:
            raise ProviderError(
                f"GitHub 请求失败（{response.status_code}）",
                details={
                    "status": response.status_code,
                    "path": path,
                    "body": _tail(response.text),
                },
            )
        if response.status_code == 204 or not response.content:
            return None
        try:
            return response.json()
        except ValueError as exc:
            raise ProviderError("GitHub 返回了非 JSON 响应", details={"path": path}) from exc

    async def _fetch_user(self, token: str) -> tuple[dict[str, Any], str]:
        try:
            response = await self._http().get("/user", headers={"Authorization": f"Bearer {token}"})
        except httpx.HTTPError as exc:
            raise ProviderError(f"连接 GitHub 失败：{exc}", details={"path": "/user"}) from exc
        if response.status_code == 401:
            raise ProviderError("GitHub 令牌无效或已过期", details={"status": 401})
        if response.status_code >= 400:
            raise ProviderError(
                f"GitHub 用户信息获取失败（{response.status_code}）",
                details={"status": response.status_code, "body": _tail(response.text)},
            )
        try:
            profile = response.json()
        except ValueError as exc:
            raise ProviderError("GitHub 返回了非 JSON 响应", details={"path": "/user"}) from exc
        scopes = response.headers.get("x-oauth-scopes", "")
        return (profile if isinstance(profile, dict) else {}), scopes


def _repo_view(item: dict[str, Any]) -> dict[str, Any]:
    owner = item.get("owner")
    owner = owner if isinstance(owner, dict) else {}
    permissions = item.get("permissions")
    return {
        "full_name": item.get("full_name"),
        "name": item.get("name"),
        "owner": owner.get("login"),
        "private": bool(item.get("private")),
        "description": item.get("description"),
        "default_branch": item.get("default_branch"),
        "language": item.get("language"),
        "updated_at": item.get("updated_at"),
        "html_url": item.get("html_url"),
        "permissions": permissions if isinstance(permissions, dict) else {},
    }


def _pr_view(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "number": item.get("number"),
        "title": item.get("title"),
        "state": item.get("state"),
        "html_url": item.get("html_url"),
        "head": (item.get("head") or {}).get("ref"),
        "base": (item.get("base") or {}).get("ref"),
        "draft": bool(item.get("draft")),
        "merged": bool(item.get("merged")),
    }


def _seg(value: str) -> str:
    return quote((value or "").strip(), safe="")


def _quote_path(path: str) -> str:
    return quote(path, safe="/")


def _clean_path(path: str) -> str:
    value = (path or "").strip().lstrip("/")
    if not value:
        raise ValidationError("文件路径不能为空", details={"param": "path"})
    if ".." in value.split("/"):
        raise ValidationError("文件路径不能包含 ..", details={"param": "path"})
    return value


def _normalize_client_kind(value: str) -> str:
    kind = (value or "").strip().lower()
    return kind if kind in _CLIENT_KINDS else "desktop"


def _positive_int(value: Any) -> int | None:
    """把账号云返回的 user_id 解析成正整数；解析失败返回 None。"""
    if isinstance(value, bool) or value is None:
        return None
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def _pkce_verifier() -> str:
    """43–128 字符的 base64url verifier（RFC 7636）。"""
    return secrets.token_urlsafe(64)


def _pkce_challenge(verifier: str) -> str:
    """S256: base64url(sha256(verifier))，无填充。"""
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def _oauth_error_message(code: str, description: str = "") -> str:
    if code == "bad_verification_code":
        return "GitHub 授权码无效或已使用，请重新连接 GitHub"
    if code == "redirect_uri_mismatch":
        return "GitHub 回调地址与 OAuth App 里登记的 Callback URL 不一致"
    if code == "incorrect_client_credentials":
        return "GitHub OAuth App 的 client_id / client_secret 不匹配"
    if code == "access_denied":
        return "用户取消了 GitHub 授权"
    if description:
        return f"GitHub 授权失败：{description}"
    return f"GitHub 授权失败：{code}" if code else "GitHub 授权失败"


def _device_error_message(code: str) -> str:
    if code == "device_flow_disabled":
        return (
            "该 GitHub OAuth App 未启用 Device Flow：请到 GitHub → Settings → "
            "Developer settings → OAuth Apps → 对应应用，勾选 Enable Device Flow 后重试；"
            "也可以直接粘贴 Personal Access Token 登录。"
        )
    if code in {"expired_token", "code_expired"}:
        return "授权码已过期，请重新发起登录"
    if code == "access_denied":
        return "用户取消了 GitHub 授权"
    if code == "incorrect_client_credentials":
        return "GitHub OAuth App 的 client_id 不正确"
    return f"GitHub 授权失败：{code}" if code else "GitHub 授权失败"


def _tail(text: str, limit: int = 300) -> str:
    return (text or "").strip()[-limit:]


__all__ = ["GitHubService"]
