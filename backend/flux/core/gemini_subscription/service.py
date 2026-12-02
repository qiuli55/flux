"""Gemini 订阅（企业 Google Cloud OAuth + 个人 API Key 指引）。

范围（2026-11-30 核对官方文档）：
- **企业**：Google 官方 OAuth 2.0 授权码 + PKCE（Web application），仅申请
  `openid email profile` 与 `cloud-platform`，用于 Vertex AI / Gemini Enterprise。
  授权成功后还必须填写 Google Cloud 项目 ID 与 location 才算「已连接」。
- **个人**：不允许包装 Antigravity `oauth-personal` / 个人 Google AI 订阅登录。
  个人路径是把 Google AI Studio API Key 存进 Flux 密钥库（见 `personal_path`）。
- **额度**：目前没有面向第三方的 Antigravity / 消费级配额 API，因此只做本地记账
  说明，`official_quota_wired=false`；绝不编造数字，也不把拉取失败显示成「已用尽」。

凭据边界：refresh / access token 用密钥库主密钥信封加密后 0600 落盘；状态响应、
日志、回调 HTML 里永远不出现 token / client_secret。
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import json
import os
import re
import secrets
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx

from flux.config import Settings
from flux.core.agent_runtime.platforms import secure_file
from flux.core.gemini_subscription.cloud import GeminiCloudStore
from flux.core.key_vault.service import KeyVaultService
from flux.errors import ConfigurationError, NotFoundError, ProviderError, ValidationError
from flux.logging import get_logger

logger = get_logger(__name__)

#: 一次授权码登录的 state / verifier 有效期（Google 授权码 10 分钟有效）
_OAUTH_STATE_SECONDS = 10 * 60.0
#: 已结束的登录会话在内存里保留多久（够前端轮询到终态即可）
_LOGIN_KEEP_SECONDS = 10 * 60.0
#: 登录态文件上限：正常只有几 KB
_MAX_ACCOUNT_BYTES = 1 << 20
#: access token 到期前多久就主动刷新（秒）
_REFRESH_SKEW_SECONDS = 90.0
#: Google Cloud 项目 ID 规则：小写字母开头/结尾，6–30 位
_PROJECT_ID_RE = re.compile(r"^[a-z][a-z0-9-]{4,28}[a-z0-9]$")
#: location 规则：global 或区域名（us-central1 / europe-west4 …）
_LOCATION_RE = re.compile(r"^[a-z][a-z0-9-]{0,62}$")

_PENDING = "pending"
_SUCCESS = "success"
_FAILED = "failed"

#: 企业通道的范围白名单：任何 Workspace 范围都不应出现在这里（Gmail/日历/云盘属 PR-C1）
_FORBIDDEN_SCOPE_MARKERS = ("gmail", "calendar", "drive", "chat", "meet", "tasks")
#: 企业登录换票后必须覆盖的最小范围（多一个少一个都拒绝）
_REQUIRED_SCOPES = frozenset(
    {
        "openid",
        "email",
        "profile",
        "https://www.googleapis.com/auth/cloud-platform",
    }
)
#: Google 可能把 email / profile 别名展开成 userinfo 范围，视为同一授权。
_SCOPE_ALIASES = {
    "https://www.googleapis.com/auth/userinfo.email": "email",
    "https://www.googleapis.com/auth/userinfo.profile": "profile",
}
#: 只允许把授权页打开到 Google 官方 OAuth 主机（https）
_AUTHORIZE_HOST = "accounts.google.com"


@dataclass
class _LoginFlow:
    """一次企业 OAuth 授权：state 与 PKCE verifier 只留在服务端内存。"""

    login_id: str
    state: str
    code_verifier: str
    redirect_uri: str
    created_at: float
    expires_at: float
    status: str = _PENDING
    message: str = ""
    email: str = ""

    def public(self) -> dict[str, Any]:
        return {
            "login_id": self.login_id,
            "status": self.status,
            "message": self.message,
            "email": self.email,
            "auth_mode": "enterprise",
        }


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class GeminiSubscriptionService:
    """Gemini 订阅状态机：企业 OAuth、项目配置、状态与退出。"""

    def __init__(
        self,
        settings: Settings,
        key_vault: KeyVaultService,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._vault = key_vault
        self._transport = transport
        self._client: httpx.AsyncClient | None = None
        self._flows: dict[str, _LoginFlow] = {}
        self._states: dict[str, str] = {}
        self._account: dict[str, Any] | None = None
        self._loaded = False
        self._reauth_required = False
        self._last_error = ""
        # 退出后即使云端删除瞬时失败，也不要在本进程内把旧记录重新拉回来。
        self._cloud_suppressed = False
        self._cloud = GeminiCloudStore(settings)
        self._refresh_lock = asyncio.Lock()

    # --- 路径与 HTTP ---

    @property
    def account_file(self) -> Path:
        return self._settings.gemini_subscription_path / "account.json"

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=self._settings.gemini_oauth_timeout_seconds,
                transport=self._transport,
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None
        await self._cloud.aclose()

    # --- 配置 ---

    @property
    def oauth_redirect_uri(self) -> str:
        return (self._settings.gemini_oauth_redirect_uri or "").strip()

    @property
    def oauth_ready(self) -> bool:
        """企业授权码换票需要 client_id + client_secret 都配置齐全。"""
        return bool(
            (self._settings.gemini_oauth_client_id or "").strip()
            and (self._settings.gemini_oauth_client_secret or "").strip()
        )

    @property
    def scopes(self) -> list[str]:
        raw = (self._settings.gemini_oauth_scopes or "").strip()
        scopes = [item for item in raw.split() if item]
        # 防呆：配置误加了 Workspace 范围时不放行，避免把连接器范围混进模型订阅。
        cleaned = [
            item
            for item in scopes
            if not any(marker in item.lower() for marker in _FORBIDDEN_SCOPE_MARKERS)
        ]
        return cleaned

    # --- 本地加密存储 ---

    def _load(self) -> dict[str, Any] | None:
        if self._loaded:
            return self._account
        self._loaded = True
        path = self.account_file
        try:
            if not path.is_file() or path.stat().st_size > _MAX_ACCOUNT_BYTES:
                self._account = None
                return None
            data = json.loads(path.read_text(encoding="utf-8"))
            refresh = _open_secret(self._vault, data.get("refresh_token"))
            access = _open_secret(self._vault, data.get("access_token"))
        except (OSError, ValueError, KeyError, TypeError, ConfigurationError):
            # 密钥库主密钥变化后 open_text 会抛 ConfigurationError：视为登录态不可读，
            # 状态查询与退出不能因此 500（P3-7）。
            logger.warning("Gemini 企业登录态不可读 path=%s", path)
            self._account = None
            return None
        if not refresh:
            self._account = None
            return None
        self._account = _normalize_record(
            {
                **{key: data.get(key) for key in _RECORD_FIELDS},
                "refresh_token": refresh,
                "access_token": access,
            }
        )
        return self._account

    def _persist(self, record: dict[str, Any]) -> None:
        path = self.account_file
        try:
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            if os.name != "nt":
                os.chmod(path.parent, 0o700)
        except OSError:
            pass
        payload = {key: record.get(key) for key in _RECORD_FIELDS}
        payload["refresh_token"] = _seal_b64(self._vault, str(record.get("refresh_token") or ""))
        payload["access_token"] = _seal_b64(self._vault, str(record.get("access_token") or ""))
        payload["updated_at"] = record.get("updated_at") or _now_iso()
        tmp = path.with_name(path.name + ".tmp")
        try:
            _write_private_file(tmp, json.dumps(payload, ensure_ascii=False).encode("utf-8"))
            tmp.replace(path)
        except OSError as exc:
            raise ConfigurationError(
                "Gemini 企业登录态写入失败",
                details={"path": str(path), "error": str(exc)},
            ) from exc
        if not secure_file(path):
            logger.warning("Gemini 企业登录态文件权限弱化 path=%s", path)
        self._account = record
        self._loaded = True

    # --- 退出墓碑（持久化，跨进程生效）---

    @property
    def tombstone_file(self) -> Path:
        """「本机已退出、云端待删除」的持久化标记；不含任何凭据。"""
        return self._settings.gemini_subscription_path / "logout-pending.json"

    def _has_tombstone(self) -> bool:
        return self.tombstone_file.is_file()

    def _write_tombstone(self) -> None:
        path = self.tombstone_file
        try:
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            payload = json.dumps(
                {"cloud_delete_pending": True, "updated_at": _now_iso()},
                ensure_ascii=False,
            ).encode("utf-8")
            _write_private_file(path, payload)
        except OSError as exc:
            raise ConfigurationError(
                "记录 Gemini 账号云待删除状态失败",
                details={"path": str(path), "error": str(exc)},
            ) from exc
        if not secure_file(path):
            logger.warning("Gemini 退出墓碑文件权限弱化 path=%s", path)

    def _clear_tombstone(self) -> None:
        try:
            self.tombstone_file.unlink()
        except FileNotFoundError:
            return
        except OSError:
            logger.warning("删除 Gemini 退出墓碑失败 path=%s", self.tombstone_file)

    def _clear_local(self) -> bool:
        removed = False
        path = self.account_file
        try:
            if path.exists():
                path.unlink()
                removed = True
        except OSError as exc:
            raise ConfigurationError(
                "删除 Gemini 企业登录态失败",
                details={"path": str(path), "error": str(exc)},
            ) from exc
        self._account = None
        self._loaded = True
        return removed

    # --- 账号云托管 ---

    async def _sync_from_cloud(self) -> None:
        """云端是权威：开启托管时，每次状态查询都以云端为准。

        - 存在退出墓碑：先重试云端删除，**禁止**把云端旧记录重新采纳为已登录；
        - 云端有记录：采用（覆盖本机缓存）；
        - 云端明确没有（404）：本机记录若曾同步过，说明另一端已退出 → 清掉本机；
        - 云端失败：保留本机，`cloud_error` 如实告知。
        """
        if self._has_tombstone():
            await self._retry_tombstone()
            return
        if not self._settings.gemini_cloud_sync or self._cloud_suppressed:
            return
        if not self._cloud.enabled:
            return
        ok, record = await self._cloud.fetch()
        if not ok:
            return
        if record is not None:
            normalized = _normalize_record(record)
            normalized["cloud_synced"] = True
            self._account = normalized
            self._loaded = True
            return
        local = self._load()
        if local is not None and local.get("cloud_synced"):
            self._clear_local()
        elif local is not None:
            # 本机已有登录但还没上云：补一次同步，避免误删有效凭据。
            await self._push_cloud(local)

    async def _retry_tombstone(self) -> None:
        """有墓碑时先尝试云端删除；删除成功才清墓碑，失败则继续保持未登录。"""
        self._cloud_suppressed = True
        if self._settings.gemini_cloud_sync and self._cloud.enabled and await self._cloud.delete():
            self._clear_tombstone()
        try:
            self._clear_local()
        except ConfigurationError:
            logger.warning("清理 Gemini 本机登录态失败（墓碑仍在）")

    async def _push_cloud(self, record: dict[str, Any]) -> None:
        if not self._settings.gemini_cloud_sync or not self._cloud.enabled:
            return
        if await self._cloud.push(record) and not record.get("cloud_synced"):
            record["cloud_synced"] = True
            try:
                self._persist(record)
            except ConfigurationError:
                logger.warning("Gemini 登录态标记云同步失败（不影响使用）")

    # --- 状态 ---

    async def status(self) -> dict[str, Any]:
        await self._sync_from_cloud()
        record = self._load()
        if record is not None:
            record = await self._ensure_fresh(record)
        return await self._status_payload(record)

    async def _status_payload(self, record: dict[str, Any] | None) -> dict[str, Any]:
        has_api_key = await self._has_api_key()
        if record is None:
            if self.oauth_ready:
                state = "disconnected"
                message = (
                    "未连接企业 Google Cloud 账号。个人用户请把 Google AI Studio API Key "
                    "保存到 Flux 密钥库；Antigravity / 个人 Google AI 订阅不能在这里登录。"
                )
            else:
                state = "unavailable"
                message = (
                    "未配置企业 Google Cloud OAuth 客户端（FLUX_GEMINI_OAUTH_CLIENT_ID / "
                    "FLUX_GEMINI_OAUTH_CLIENT_SECRET），暂不能发起企业登录；个人用户可直接"
                    "把 Google AI Studio API Key 保存到密钥库。"
                )
            authorized = False
        elif self._reauth_required:
            state = "needs_reauth"
            message = "企业 Google 授权已失效，请重新登录企业 Google Cloud 账号。"
            authorized = True
        elif not str(record.get("project_id") or "").strip():
            state = "needs_project"
            message = (
                "企业账号已授权，但还没有填写 Google Cloud 项目 ID 与 location；"
                "填写后企业通道才算就绪。"
            )
            authorized = True
        else:
            state = "connected"
            email = str(record.get("email") or "").strip()
            project = str(record.get("project_id") or "").strip()
            location = str(record.get("location") or "").strip()
            message = (
                f"已连接 {email or '企业 Google Cloud 账号'}；项目 {project}"
                f"（{location or self._settings.gemini_default_location}）。"
            )
            authorized = True

        project_id = str((record or {}).get("project_id") or "").strip() or None
        location = str((record or {}).get("location") or "").strip() or None
        logged_in = state == "connected"
        # 开启托管但密钥不合法（缺失 / 与 JWT 签名密钥相同）时，状态里必须能看到原因。
        cloud_reason = ""
        if self._settings.gemini_cloud_sync and not self._cloud.enabled:
            cloud_reason = self._cloud.unavailable_reason()
        return {
            "logged_in": logged_in,
            "authorized": authorized,
            "auth_mode": "enterprise" if authorized else "none",
            "email": (record or {}).get("email"),
            "name": (record or {}).get("name"),
            "project_id": project_id,
            "location": location,
            "status": state,
            "message": message,
            "personal_path": _personal_path(),
            "has_api_key": has_api_key,
            "oauth_ready": self.oauth_ready,
            "oauth_redirect_uri": self.oauth_redirect_uri,
            "default_location": (self._settings.gemini_default_location or "global").strip(),
            "pending_login": self._latest_pending(),
            "quota": _quota_payload(),
            "cloud_managed": bool(self._settings.gemini_cloud_sync),
            "cloud_ready": self._cloud.enabled,
            "cloud_error": self._cloud.last_error or cloud_reason or None,
            "error": self._last_error or None,
            "updated_at": (record or {}).get("updated_at"),
        }

    async def _has_api_key(self) -> bool:
        try:
            rows = await self._vault.list_entries()
        except Exception:  # noqa: BLE001 - 密钥库异常不能拖垮订阅状态
            logger.warning("Gemini 订阅状态读取密钥库失败", exc_info=True)
            return False
        return any(str(row.provider or "").strip() == "gemini" for row in rows)

    # --- 登录 ---

    async def start_login(self) -> dict[str, Any]:
        """创建 state + PKCE，返回 Google 企业授权页地址。"""
        client_id = (self._settings.gemini_oauth_client_id or "").strip()
        client_secret = (self._settings.gemini_oauth_client_secret or "").strip()
        if not client_id or not client_secret:
            raise ConfigurationError(
                "未配置企业 Google Cloud OAuth 客户端，无法发起企业登录；"
                "个人用户请改用 Google AI Studio API Key（保存到密钥库）",
                details={
                    "client_id_setting": "FLUX_GEMINI_OAUTH_CLIENT_ID",
                    "client_secret_setting": "FLUX_GEMINI_OAUTH_CLIENT_SECRET",
                },
            )
        redirect_uri = self.oauth_redirect_uri
        if not redirect_uri:
            raise ConfigurationError(
                "未配置 Gemini OAuth 回调地址",
                details={"setting": "FLUX_GEMINI_OAUTH_REDIRECT_URI"},
            )
        _validate_authorize_base_url(str(self._settings.gemini_oauth_authorize_url or ""))
        self._reap_flows()
        verifier = secrets.token_urlsafe(64)
        state = secrets.token_urlsafe(32)
        login_id = uuid.uuid4().hex[:12]
        now = time.monotonic()
        flow = _LoginFlow(
            login_id=login_id,
            state=state,
            code_verifier=verifier,
            redirect_uri=redirect_uri,
            created_at=now,
            expires_at=now + _OAUTH_STATE_SECONDS,
        )
        self._flows[login_id] = flow
        self._states[state] = login_id
        params = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": " ".join(self.scopes),
            "state": state,
            "code_challenge": _pkce_challenge(verifier),
            "code_challenge_method": "S256",
            "access_type": "offline",
            "prompt": "consent",
        }
        authorize_url = f"{self._settings.gemini_oauth_authorize_url}?{urlencode(params)}"
        logger.info("Gemini 企业 OAuth 登录开始 login=%s redirect=%s", login_id, redirect_uri)
        return {
            **flow.public(),
            "login_id": login_id,
            "authorize_url": authorize_url,
            "redirect_uri": redirect_uri,
            "expires_in": int(_OAUTH_STATE_SECONDS),
            "oauth_ready": True,
        }

    def login_state(self, login_id: str) -> dict[str, Any] | None:
        flow = self._flows.get((login_id or "").strip())
        if flow is None:
            return None
        if flow.status == _PENDING and time.monotonic() > flow.expires_at:
            flow.status = _FAILED
            flow.message = "登录已过期，请重新发起企业 Google Cloud 登录"
        record = self._load()
        payload = flow.public()
        payload["logged_in"] = (
            bool(record)
            and not self._reauth_required
            and bool(str((record or {}).get("project_id") or "").strip())
        )
        payload["needs_project"] = (
            bool(record) and not str((record or {}).get("project_id") or "").strip()
        )
        payload["project_id"] = str((record or {}).get("project_id") or "").strip() or None
        return payload

    def fail_login(self, state: str, message: str) -> str | None:
        """浏览器回调带 error 时消费 state 并把会话标为 failed（P3-1）。

        返回被作废的 login_id；state 不存在 / 已消费时返回 None。之后同一 state
        再换票会因 state 不存在而失败。
        """
        login_id = self._states.pop((state or "").strip(), "")
        flow = self._flows.get(login_id) if login_id else None
        if flow is None:
            return None
        if flow.status == _PENDING:
            flow.status = _FAILED
            flow.message = message
        logger.info("Gemini 企业 OAuth 被取消 / 失败 login=%s", flow.login_id)
        return flow.login_id

    async def complete_oauth(self, code: str, state: str) -> dict[str, Any]:
        """用浏览器带回的 code + state 换票；失败不写登录态、不标已连接。"""
        value = (code or "").strip()
        state_value = (state or "").strip()
        login_id = self._states.pop(state_value, "")
        flow = self._flows.get(login_id) if login_id else None
        if flow is None:
            raise ValidationError(
                "授权状态已失效，请重新发起企业 Google Cloud 登录",
                details={"param": "state"},
            )
        if time.monotonic() > flow.expires_at:
            flow.status = _FAILED
            flow.message = "授权已过期，请重新发起企业 Google Cloud 登录"
            raise ValidationError(flow.message, details={"param": "state"})
        if not value:
            flow.status = _FAILED
            flow.message = "缺少 Google 授权码"
            raise ValidationError("缺少 Google 授权码", details={"param": "code"})
        client_id = (self._settings.gemini_oauth_client_id or "").strip()
        client_secret = (self._settings.gemini_oauth_client_secret or "").strip()
        if not client_secret:
            flow.status = _FAILED
            flow.message = "未配置企业 Google Cloud OAuth client_secret"
            raise ConfigurationError(
                "未配置企业 Google Cloud OAuth client_secret，无法用授权码换取令牌",
                details={"setting": "FLUX_GEMINI_OAUTH_CLIENT_SECRET"},
            )
        try:
            data = await self._post_form(
                self._settings.gemini_oauth_token_url,
                {
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "code": value,
                    "redirect_uri": flow.redirect_uri,
                    "grant_type": "authorization_code",
                    "code_verifier": flow.code_verifier,
                },
            )
            error = str(data.get("error") or "")
            if error:
                raise ProviderError(
                    _oauth_error_message(error, str(data.get("error_description") or "")),
                    details={"error": error},
                )
            refresh_token = str(data.get("refresh_token") or "")
            access_token = str(data.get("access_token") or "")
            if not access_token:
                raise ProviderError("Google 未返回 access_token")
            # P3-5：返回的 scope 必须正好覆盖企业通道所需范围，多一个少一个都拒绝。
            granted_scope = _validated_scope(str(data.get("scope") or ""))
            profile = await self._fetch_userinfo(access_token)
            email = str(profile.get("email") or "").strip()
            if not email:
                raise ProviderError("Google 未返回账号邮箱，请重试企业登录")
            sub = str(profile.get("sub") or "").strip()
            previous = self._load() or {}
            previous_refresh = str(previous.get("refresh_token") or "")
            # P2-3：只有同一 Google 身份才允许沿用旧 refresh / 项目。
            same_identity = bool(previous) and _same_google_identity(previous, profile)
            if not refresh_token:
                # 没有 refresh_token 就无法在重启 / 跨端后维持登录，不能假装已连接。
                if not previous_refresh:
                    raise ProviderError(
                        "Google 未返回 refresh_token，请重新授权（需要 offline 访问权限）"
                    )
                if not same_identity:
                    raise ProviderError(
                        "Google 未返回 refresh_token，且本次授权的 Google 账号与上次不同；"
                        "为免跨账号错绑，已拒绝沿用旧凭据，请重新授权"
                    )
        except (ProviderError, ValidationError, ConfigurationError) as exc:
            flow.status = _FAILED
            flow.message = exc.message
            raise
        except Exception as exc:  # noqa: BLE001 - 任何未预期失败都不能标成已连接
            flow.status = _FAILED
            flow.message = "企业 Google 登录失败，请重试"
            logger.warning("Gemini OAuth 回调异常 login=%s error=%s", flow.login_id, exc)
            raise ProviderError(flow.message) from exc

        default_location = (self._settings.gemini_default_location or "global").strip()
        record = _normalize_record(
            {
                "refresh_token": refresh_token or previous_refresh,
                "access_token": access_token,
                "expires_at": _expires_at(data),
                "email": email,
                "name": str(profile.get("name") or ""),
                "sub": sub,
                # 换账号时绝不继承旧项目，避免新邮箱配旧项目显示「已连接」。
                "project_id": previous.get("project_id") if same_identity else "",
                "location": (previous.get("location") if same_identity else "") or default_location,
                "scopes": granted_scope,
                "updated_at": _now_iso(),
                "cloud_synced": False,
            }
        )
        self._reauth_required = False
        self._last_error = ""
        self._cloud_suppressed = False
        # 新登录成功：旧的退出墓碑作废，否则重启后会把这次新登录当成待删除。
        self._clear_tombstone()
        self._persist(record)
        await self._push_cloud(record)
        flow.status = _SUCCESS
        flow.message = ""
        flow.email = email
        logger.info("Gemini 企业 OAuth 登录成功 login=%s", flow.login_id)
        return self.login_state(flow.login_id) or {**flow.public(), "logged_in": False}

    async def _fetch_userinfo(self, access_token: str) -> dict[str, Any]:
        try:
            response = await self._http().get(
                self._settings.gemini_oauth_userinfo_url,
                headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
            )
        except httpx.HTTPError as exc:
            raise ProviderError("连接 Google 账号信息接口失败，请稍后重试") from exc
        if response.status_code >= 400:
            raise ProviderError(
                f"Google 账号信息接口返回 HTTP {response.status_code}",
                details={"status": response.status_code},
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError("Google 账号信息接口返回了非 JSON 响应") from exc
        return payload if isinstance(payload, dict) else {}

    async def _post_form(self, url: str, data: dict[str, Any]) -> dict[str, Any]:
        try:
            response = await self._http().post(
                url, data=data, headers={"Accept": "application/json"}
            )
        except httpx.HTTPError as exc:
            raise ProviderError("连接 Google OAuth 服务失败，请检查网络后重试") from exc
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError(
                f"Google OAuth 返回了非 JSON 响应（HTTP {response.status_code}）"
            ) from exc
        if not isinstance(payload, dict):
            return {}
        if response.status_code >= 400 and not payload.get("error"):
            payload = {**payload, "error": "http_error"}
        return payload

    # --- 令牌刷新 ---

    async def _ensure_fresh(self, record: dict[str, Any]) -> dict[str, Any]:
        expires_at = float(record.get("expires_at") or 0)
        if record.get("access_token") and expires_at > time.time() + _REFRESH_SKEW_SECONDS:
            return record
        async with self._refresh_lock:
            # 等锁期间可能已被另一个请求刷新
            current = self._account or record
            expires_at = float(current.get("expires_at") or 0)
            if current.get("access_token") and expires_at > time.time() + _REFRESH_SKEW_SECONDS:
                return current
            return await self._refresh(current)

    async def _refresh(self, record: dict[str, Any]) -> dict[str, Any]:
        refresh_token = str(record.get("refresh_token") or "")
        client_id = (self._settings.gemini_oauth_client_id or "").strip()
        client_secret = (self._settings.gemini_oauth_client_secret or "").strip()
        if not refresh_token or not client_id or not client_secret:
            self._reauth_required = True
            return record
        try:
            data = await self._post_form(
                self._settings.gemini_oauth_token_url,
                {
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "refresh_token": refresh_token,
                    "grant_type": "refresh_token",
                },
            )
        except ProviderError as exc:
            self._last_error = exc.message
            return record
        error = str(data.get("error") or "")
        if error:
            if error in {"invalid_grant", "invalid_client", "unauthorized_client"}:
                self._reauth_required = True
            self._last_error = _oauth_error_message(error, str(data.get("error_description") or ""))
            return record
        access_token = str(data.get("access_token") or "")
        if not access_token:
            self._last_error = "Google 未返回新的 access_token"
            return record
        scope_value = str(data.get("scope") or "").strip()
        if scope_value:
            try:
                scope_value = _validated_scope(scope_value)
            except ProviderError as exc:
                # 刷新返回了企业通道不允许的范围：不采纳这次令牌，如实报错。
                self._last_error = exc.message
                return record
        updated = _normalize_record(
            {
                **record,
                "access_token": access_token,
                "expires_at": _expires_at(data),
                "refresh_token": str(data.get("refresh_token") or refresh_token),
                "scopes": scope_value or str(record.get("scopes") or ""),
            }
        )
        self._reauth_required = False
        self._last_error = ""
        try:
            self._persist(updated)
        except ConfigurationError:
            logger.warning("Gemini access token 刷新后落盘失败（本次仍可用）")
        return updated

    # --- 项目配置 ---

    async def set_project(self, project_id: str, location: str = "") -> dict[str, Any]:
        record = self._load()
        if record is None:
            raise ConfigurationError(
                "尚未完成企业 Google Cloud 授权，请先登录企业账号",
                details={"hint": "个人用户不需要填写项目，请改用 Google AI Studio API Key"},
            )
        project = (project_id or "").strip()
        if not _PROJECT_ID_RE.fullmatch(project):
            raise ValidationError(
                "Google Cloud 项目 ID 格式不正确（6–30 位小写字母/数字/连字符）",
                details={"field": "project_id"},
            )
        site = (location or "").strip() or (self._settings.gemini_default_location or "global")
        if not _LOCATION_RE.fullmatch(site):
            raise ValidationError(
                "location 格式不正确（例如 global / us-central1）",
                details={"field": "location"},
            )
        updated = _normalize_record(
            {
                **record,
                "project_id": project,
                "location": site,
                "updated_at": _now_iso(),
                "cloud_synced": False,
            }
        )
        self._persist(updated)
        await self._push_cloud(updated)
        logger.info("Gemini 企业项目配置已保存 project=%s location=%s", project, site)
        return await self.status()

    # --- 退出 ---

    async def logout(self) -> dict[str, Any]:
        record = self._load()
        revoke_attempted = bool(record and str(record.get("refresh_token") or ""))
        revoked = True
        if revoke_attempted:
            revoked = await self._revoke(str(record.get("refresh_token") or ""))

        cloud_failed = False
        cloud_managed = bool(self._settings.gemini_cloud_sync and self._cloud.enabled)
        if cloud_managed and not await self._cloud.delete():
            # 云端删除失败：先持久化墓碑，再清本机，最后如实报错（不能 200 假装已退出）。
            cloud_failed = True
            try:
                self._write_tombstone()
            except ConfigurationError:
                # 墓碑写不进去也不能妨碍清理本机可用凭据。
                logger.warning("写入 Gemini 退出墓碑失败（仍会清理本机并报错）")

        self._cloud_suppressed = True
        removed = self._clear_local()
        self._reauth_required = False
        self._last_error = ""
        for flow in self._flows.values():
            if flow.status == _PENDING:
                flow.status = _FAILED
                flow.message = "已退出登录"
        logger.info(
            "Gemini 企业登录态已退出 removed=%s revoked=%s cloud_failed=%s",
            removed,
            revoked,
            cloud_failed,
        )

        warning = ""
        if revoke_attempted and not revoked:
            warning = (
                "Google 令牌撤销失败，旧授权可能仍然有效；请到 Google 账号权限页"
                "（https://myaccount.google.com/permissions）手动撤销 Flux 的访问权限"
            )
        if cloud_failed:
            message = (
                "本机已退出，但账号云托管记录删除失败，云端凭据可能仍然存在；"
                "已记录退出墓碑，重启后会继续重试删除"
            )
            if warning:
                message = f"{message}。{warning}"
            raise ProviderError(
                message,
                details={
                    "cloud_error": self._cloud.last_error,
                    "revoke_failed": not revoked,
                },
            )

        if cloud_managed:
            # 云端删除已成功，墓碑（若有）可以安全清除。
            self._clear_tombstone()
        payload: dict[str, Any] = {
            "removed": removed,
            "revoked": revoked,
            "status": await self.status(),
        }
        if warning:
            payload["warning"] = warning
        return payload

    async def _revoke(self, token: str) -> bool:
        """撤销 Google 授权；检查 HTTP 状态，失败不假装成功（不打印 token）。"""
        if not token:
            return True
        try:
            response = await self._http().post(
                self._settings.gemini_oauth_revoke_url,
                data={"token": token},
                headers={"Content-Type": "application/x-www-form-urlencoded"},
            )
        except httpx.HTTPError:
            logger.info("Gemini token 撤销失败（网络错误）")
            return False
        if response.status_code >= 400:
            logger.info("Gemini token 撤销失败 status=%s", response.status_code)
            return False
        return True

    # --- 登录会话维护 ---

    def _latest_pending(self) -> dict[str, Any] | None:
        pending = [flow for flow in self._flows.values() if flow.status == _PENDING]
        if not pending:
            return None
        latest = max(pending, key=lambda item: item.created_at)
        return {
            "login_id": latest.login_id,
            "status": latest.status,
            "message": latest.message,
            "expires_in": max(0, int(latest.expires_at - time.monotonic())),
        }

    def _reap_flows(self) -> None:
        now = time.monotonic()
        for login_id, flow in list(self._flows.items()):
            expired = now > flow.expires_at + _LOGIN_KEEP_SECONDS
            finished = flow.status != _PENDING and now - flow.created_at > _LOGIN_KEEP_SECONDS
            if finished or expired:
                self._flows.pop(login_id, None)
                self._states.pop(flow.state, None)

    def require_login(self, login_id: str) -> str:
        """给 API 层用的存在性校验（不存在时抛 404）。"""
        if (login_id or "").strip() not in self._flows:
            raise NotFoundError(
                f"登录会话不存在或已过期：{login_id}", details={"login_id": login_id}
            )
        return login_id


# ---------------------------------------------------------------- 纯函数


_RECORD_FIELDS = (
    "email",
    "name",
    "sub",
    "project_id",
    "location",
    "scopes",
    "expires_at",
    "updated_at",
    "cloud_synced",
)


def _normalize_record(raw: dict[str, Any]) -> dict[str, Any]:
    return {
        "refresh_token": str(raw.get("refresh_token") or ""),
        "access_token": str(raw.get("access_token") or ""),
        "expires_at": float(raw.get("expires_at") or 0),
        "email": str(raw.get("email") or ""),
        "name": str(raw.get("name") or ""),
        "sub": str(raw.get("sub") or ""),
        "project_id": str(raw.get("project_id") or ""),
        "location": str(raw.get("location") or ""),
        "scopes": str(raw.get("scopes") or ""),
        "updated_at": str(raw.get("updated_at") or _now_iso()),
        "cloud_synced": bool(raw.get("cloud_synced")),
    }


def _write_private_file(path: Path, data: bytes) -> None:
    """以 0600 原子创建 / 覆盖文件（P3-6），避免先按 umask 落盘再补 chmod。"""
    flags = os.O_CREAT | os.O_WRONLY | os.O_TRUNC | getattr(os, "O_BINARY", 0)
    fd = os.open(path, flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(path)
        raise


def _same_google_identity(previous: dict[str, Any], profile: dict[str, Any]) -> bool:
    """判断新旧登录是否同一 Google 身份：优先 sub，没有 sub 再比 email。"""
    previous_sub = str(previous.get("sub") or "").strip()
    current_sub = str(profile.get("sub") or "").strip()
    if previous_sub and current_sub:
        return previous_sub == current_sub
    previous_email = str(previous.get("email") or "").strip().lower()
    current_email = str(profile.get("email") or "").strip().lower()
    return bool(previous_email and current_email and previous_email == current_email)


def _validated_scope(raw: str) -> str:
    """校验 Google 返回的 scope：必须正好覆盖企业通道所需范围（P3-5）。"""
    scopes = [item for item in (raw or "").split() if item]
    if not scopes:
        raise ProviderError(
            "Google 未返回授权范围（scope），无法确认只申请了企业通道所需权限；请重新授权"
        )
    # Google 偶尔把 email / profile 展开成 userinfo.*；先归一化再比对白名单。
    granted = {_SCOPE_ALIASES.get(item, item) for item in scopes}
    missing = _REQUIRED_SCOPES - granted
    if missing:
        raise ProviderError(
            "Google 授权返回的范围缺少企业登录必需项"
            "（openid / email / profile / cloud-platform），已拒绝连接"
        )
    unknown = granted - _REQUIRED_SCOPES
    if unknown:
        raise ProviderError(
            "Google 授权返回了企业通道不允许的范围（如 Gmail / 日历 / 云盘），已拒绝连接"
        )
    return " ".join(scopes)


def _validate_authorize_base_url(raw: str) -> None:
    """只允许 https + accounts.google.com 作为授权页基址（P3-4 后端侧）。"""
    parsed = urlparse((raw or "").strip())
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or host != _AUTHORIZE_HOST or parsed.username or parsed.password:
        raise ConfigurationError(
            "企业 Google OAuth 授权地址必须使用 https://accounts.google.com",
            details={"setting": "FLUX_GEMINI_OAUTH_AUTHORIZE_URL"},
        )


def _seal_b64(vault: KeyVaultService, text: str) -> str:
    if not text:
        return ""
    return base64.b64encode(vault.seal_text(text)).decode("ascii")


def _open_secret(vault: KeyVaultService, sealed: Any) -> str:
    value = str(sealed or "")
    if not value:
        return ""
    return vault.open_text(base64.b64decode(value))


def _expires_at(data: dict[str, Any]) -> float:
    try:
        seconds = float(data.get("expires_in") or 0)
    except (TypeError, ValueError):
        seconds = 0.0
    return time.time() + seconds if seconds > 0 else 0.0


def _pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


def _personal_path() -> dict[str, Any]:
    return {
        "mode": "api_key",
        "title": "个人用户：使用 Google AI Studio API Key",
        "message": (
            "个人 Google AI Free / Pro / Ultra 与 Antigravity 订阅不允许第三方应用包装登录"
            "（违反 Antigravity Additional Terms §6）。请到 Google AI Studio 申请 API Key，"
            "保存到 Flux 密钥库；这是谷歌给第三方工具的官方用法。"
        ),
        "docs_url": "https://aistudio.google.com/apikey",
        "api_key_docs_url": "https://ai.google.dev/gemini-api/docs/api-key",
        "antigravity_faq_url": "https://antigravity.google/docs/faq/",
        "key_provider": "gemini",
        "antigravity_login_supported": False,
    }


def _quota_payload() -> dict[str, Any]:
    return {
        "official_quota_wired": False,
        "official_quota_error": None,
        "local_usage": None,
        "message": (
            "尚未接入官方 Gemini / Antigravity 额度接口；这里不展示任何官方额度数字，"
            "也不会把未知或拉取失败当成额度耗尽。"
        ),
    }


def _oauth_error_message(code: str, description: str = "") -> str:
    if code == "access_denied":
        return "用户取消了 Google 授权"
    if code == "invalid_grant":
        return "Google 授权码无效或已过期，请重新登录企业账号"
    if code == "redirect_uri_mismatch":
        return "Google OAuth 回调地址与 Cloud 控制台登记的不一致"
    if code in {"invalid_client", "unauthorized_client"}:
        return "企业 Google Cloud OAuth 客户端 ID / Secret 不匹配"
    if code == "invalid_scope":
        return "企业 Google OAuth 范围不合法（只应申请 openid/email/profile/cloud-platform）"
    if description:
        return f"Google 授权失败：{description}"
    return f"Google 授权失败：{code}" if code else "Google 授权失败"


__all__ = ["GeminiSubscriptionService", "GeminiCloudStore"]
