"""设置页「连接器」：内置目录 + 官方远程 MCP + 用户自定义 MCP 服务器。

和 `backend/flux/api/v1/connectors.py` 不是同一套东西：那个接口是 Agent 执行
connector action（主规格 §12.7），这里只管理「哪些外部 MCP 服务器接入了 Flux」。
设置页使用独立的 `/api/v1/mcp-connectors`，不会改变旧 action API 的行为。

三种接入方式：
- 公开 MCP：initialize + tools/list 成功即保存并标记 connected（旧行为）；
- OAuth MCP：401/403 或带 WWW-Authenticate 时走标准 MCP OAuth，凭据加密托管在
  账号云，flux-server 运行时再取 token 注入 Authorization；
- 手动令牌：仅在 OAuth 发现不可用时作为非推荐次要入口；令牌同样只存账号云。

失败绝不伪装成「已连接」；token 不会写日志、不会下发到客户端界面。
"""

from __future__ import annotations

import json
import os
import re
import secrets
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from flux.config import Settings
from flux.core.agent_runtime.platforms import secure_file
from flux.core.mcp_catalog import (
    AUTH_MODE_PREREGISTERED,
    McpCatalogEntry,
    availability,
    credentials_for,
    get_entry,
)
from flux.core.mcp_cloud import (
    McpCloudClient,
    McpCloudConflict,
    McpCloudError,
    McpCloudLoginRequired,
    McpCloudNotFound,
)
from flux.core.mcp_oauth import (
    McpOauthClient,
    McpOauthError,
    ensure_safe_remote_url,
    generate_pkce,
)
from flux.core.mcp_probe import McpProbeClient, McpProbeResult
from flux.errors import (
    AuthenticationError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from flux.logging import get_logger

logger = get_logger(__name__)

#: 连接器名字长上限；也会作为 MCP 配置里的 server key
_MAX_NAME_CHARS = 64
_MAX_URL_CHARS = 2048
_MAX_FILE_BYTES = 1 << 20
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_RESERVED_NAMES = {"flux"}

_STATUS_CONNECTED = "connected"
_STATUS_ERROR = "error"
_STATUS_DISCONNECTED = "disconnected"
_STATUS_COMING_SOON = "coming_soon"
_STATUS_NEEDS_REAUTH = "needs_reauth"
_STATUS_NEEDS_AUTH = "needs_auth"
_STATUS_UNAVAILABLE = "unavailable"

_AUTH_MODE_NONE = "none"
_AUTH_MODE_OAUTH = "oauth"
_AUTH_MODE_MANUAL = "manual"

#: GitHub 仍是既有内置连接器（非 MCP），保持原 action。
_GITHUB_CONNECTOR: dict[str, Any] = {
    "id": "github",
    "name": "GitHub",
    "kind": "builtin",
    "description": "读写仓库、提交代码与创建 Pull Request",
    "available": True,
    "status": _STATUS_DISCONNECTED,
    "featured": False,
    "action": "github",
}

_STATE_TTL_SECONDS = 600


def _now_iso() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def _github_item(status: dict[str, Any] | None) -> dict[str, Any]:
    """把 GitHub 账号态映射成连接器状态；缺 repo scope 时提示重新连接。"""
    item = dict(_GITHUB_CONNECTOR)
    if not status or not status.get("logged_in"):
        item.update({"status": _STATUS_DISCONNECTED, "account": None, "error": None})
        return item
    scopes = str(status.get("scopes") or "").strip()
    scope_set = {part.strip().lower() for part in scopes.split(",") if part.strip()}
    if scope_set and "repo" not in scope_set:
        item.update(
            {
                "status": _STATUS_NEEDS_REAUTH,
                "account": status.get("login"),
                "error": "授权缺少 repo 权限，Agent 无法读写仓库；请重新连接 GitHub。",
            }
        )
        return item
    item.update(
        {
            "status": _STATUS_CONNECTED,
            "account": status.get("login"),
            "error": None,
        }
    )
    return item


def validate_connector_name(name: str) -> str:
    value = (name or "").strip()
    if not value:
        raise ValidationError("请填写连接器名称")
    if len(value) > _MAX_NAME_CHARS:
        raise ValidationError(f"连接器名称不能超过 {_MAX_NAME_CHARS} 个字符")
    if _CONTROL_RE.search(value):
        raise ValidationError("连接器名称不能包含换行或控制字符")
    if value.lower() in _RESERVED_NAMES:
        raise ValidationError("名称 flux 保留给 Flux 内置工具，请换一个名字")
    return value


def validate_connector_url(url: str) -> str:
    value = (url or "").strip()
    if not value:
        raise ValidationError("请填写 MCP 服务器 URL")
    if len(value) > _MAX_URL_CHARS:
        raise ValidationError(f"服务器 URL 不能超过 {_MAX_URL_CHARS} 个字符")
    if _CONTROL_RE.search(value) or any(ch.isspace() for ch in value):
        raise ValidationError("服务器 URL 不能包含空格或控制字符")
    parts = urlsplit(value)
    if parts.scheme.lower() not in ("http", "https"):
        raise ValidationError("服务器 URL 需要以 https:// 或 http:// 开头")
    if not parts.netloc:
        raise ValidationError("服务器 URL 缺少主机名")
    return value


@dataclass
class _StoredConnector:
    id: str
    name: str
    url: str
    status: str = _STATUS_CONNECTED
    tools: list[str] | None = None
    error: str = ""
    created_at: str = ""
    last_checked_at: str = ""
    auth_mode: str = _AUTH_MODE_NONE
    resource_metadata: str = ""
    manual_token_allowed: bool = False

    def public(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "kind": "custom",
            "description": "自定义 MCP 服务器",
            "available": True,
            "status": self.status,
            "url": self.url,
            "tools": list(self.tools or []),
            "account": None,
            "error": self.error or None,
            "featured": False,
            "action": "",
            "auth_mode": self.auth_mode,
            "manual_token_allowed": (
                self.manual_token_allowed or self.auth_mode == _AUTH_MODE_MANUAL
            ),
            "created_at": self.created_at,
            "last_checked_at": self.last_checked_at,
        }

    def to_record(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "url": self.url,
            "status": self.status,
            "tools": list(self.tools or []),
            "error": self.error,
            "created_at": self.created_at,
            "last_checked_at": self.last_checked_at,
            "auth_mode": self.auth_mode,
            "resource_metadata": self.resource_metadata,
            "manual_token_allowed": self.manual_token_allowed,
        }


def _record_of(raw: Any) -> _StoredConnector | None:
    if not isinstance(raw, dict):
        return None
    connector_id = str(raw.get("id") or "").strip()
    name = str(raw.get("name") or "").strip()
    url = str(raw.get("url") or "").strip()
    if not connector_id or not name or not url:
        return None
    tools = raw.get("tools")
    return _StoredConnector(
        id=connector_id,
        name=name,
        url=url,
        status=str(raw.get("status") or _STATUS_CONNECTED),
        tools=[str(item) for item in tools] if isinstance(tools, list) else [],
        error=str(raw.get("error") or ""),
        created_at=str(raw.get("created_at") or ""),
        last_checked_at=str(raw.get("last_checked_at") or ""),
        auth_mode=str(raw.get("auth_mode") or _AUTH_MODE_NONE),
        resource_metadata=str(raw.get("resource_metadata") or ""),
        manual_token_allowed=bool(raw.get("manual_token_allowed")),
    )


def _is_local_only_record(record: _StoredConnector) -> bool:
    """纯本地记录：只有公开 MCP（``auth_mode == "none"``）可以直接删本地。

    ``needs_auth`` 的 OAuth / 手动令牌记录不能再当成「纯本地」：授权可能已完成、只是
    本地状态没更新，或 state 已登记到账号云，云端可能已有令牌。安全审查要求这类记录
    删除时一律先删云，失败就保留本地。
    """
    return record.auth_mode == _AUTH_MODE_NONE


@dataclass
class _OAuthFlow:
    authorization_endpoint: str
    token_endpoint: str
    client_id: str
    client_secret: str
    scope: str
    issuer: str
    resource_metadata_url: str
    scope_param: str = "scope"
    extra_params: dict[str, str] = field(default_factory=dict)
    dcr: bool = False


def _connections_by_id(items: list[dict[str, Any]] | None) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for item in items or []:
        if not isinstance(item, dict):
            continue
        connector_id = str(item.get("connector_id") or "").strip()
        if connector_id:
            result[connector_id] = item
    return result


def _parse_iso(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _expires_at_iso(expires_in: Any) -> str | None:
    try:
        seconds = int(expires_in)
    except (TypeError, ValueError):
        return None
    if seconds <= 0:
        return None
    moment = datetime.now(tz=timezone.utc) + timedelta(seconds=seconds)
    return moment.replace(microsecond=0).isoformat()


def _https_host(url: str) -> str:
    """返回 https URL 的主机名；非 https 或缺主机时返回空串。"""
    try:
        parts = urlsplit(str(url or "").strip())
    except ValueError:
        return ""
    if parts.scheme.lower() != "https":
        return ""
    return (parts.hostname or "").strip().lower()


def _token_endpoint_matches_catalog(endpoint: str, catalog_endpoint: str) -> bool:
    """令牌端点必须与目录固定端点同主机，避免共享应用密钥被发往别处。"""
    allowed = _https_host(catalog_endpoint)
    return bool(allowed) and _https_host(endpoint) == allowed


class McpConnectorService:
    """MCP 连接器的探测、OAuth、持久化与运行时注入视图。"""

    def __init__(
        self,
        settings: Settings,
        *,
        prober: McpProbeClient | None = None,
        oauth: McpOauthClient | None = None,
        cloud: McpCloudClient | None = None,
    ) -> None:
        self._settings = settings
        self._prober = prober or McpProbeClient()
        self._oauth = oauth or McpOauthClient(timeout=settings.mcp_oauth_timeout_seconds)
        self._cloud = cloud
        self._owns_cloud = cloud is None

    @property
    def path(self) -> Path:
        return self._settings.mcp_connectors_path

    def _cloud_client(self) -> McpCloudClient:
        if self._cloud is None:
            self._cloud = McpCloudClient(
                self._settings, timeout=self._settings.mcp_oauth_timeout_seconds
            )
        return self._cloud

    @property
    def redirect_uri(self) -> str:
        return (self._settings.mcp_oauth_redirect_uri or "").strip()

    @staticmethod
    def _require_safe_url(url: str, label: str) -> None:
        """校验 OAuth 相关远端地址；把安全错误转成面向用户的校验错误。"""
        try:
            ensure_safe_remote_url(url, label=label)
        except McpOauthError as exc:
            raise ValidationError(str(exc)) from None

    # --- 存储 ---

    def _load(self) -> list[_StoredConnector]:
        path = self.path
        try:
            if not path.is_file() or path.stat().st_size > _MAX_FILE_BYTES:
                return []
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            logger.warning("自定义 MCP 连接器文件不可读 path=%s", path)
            return []
        raw_items = data.get("connectors") if isinstance(data, dict) else data
        if not isinstance(raw_items, list):
            return []
        records: list[_StoredConnector] = []
        for raw in raw_items:
            record = _record_of(raw)
            if record is not None:
                records.append(record)
        return records

    def _save(self, records: list[_StoredConnector]) -> None:
        path = self.path
        try:
            # 只给新建目录 0700；已有目录（例如 /tmp）不改权限，避免误伤共享目录。
            path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            tmp = path.parent / f".{path.name}.tmp"
            payload = {"version": 1, "connectors": [item.to_record() for item in records]}
            tmp.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            secure_file(tmp)
            os.replace(tmp, path)
            secure_file(path)
        except OSError as exc:
            raise ValidationError(f"保存自定义连接器失败：{exc}") from exc

    def _sync_local_connection(
        self,
        connector_id: str,
        *,
        status: str,
        tools: list[str],
        error: str,
    ) -> None:
        """把 OAuth 写入云端后的真实状态同步回本地自定义记录。"""
        records = self._load()
        changed = False
        for record in records:
            if record.id != connector_id:
                continue
            record.status = status
            record.tools = list(tools)
            record.error = error
            record.last_checked_at = _now_iso()
            changed = True
        if changed:
            self._save(records)

    # --- 列表 ---

    def list_all(
        self,
        github_status: dict[str, Any] | None = None,
        *,
        connections: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """GitHub + 官方目录 + 自定义连接器；云端连接状态由调用方传入。

        云端存在、本地已没有、也不是官方目录项的自定义连接会作为「孤儿」列出，便于
        用户在 UI 里识别并调用 ``remove`` 清掉账号云里的残留令牌。
        """
        merged = _connections_by_id(connections)
        records = self._load()
        items: list[dict[str, Any]] = [_github_item(github_status)]
        catalog = self._catalog_entries()
        for entry in catalog:
            items.append(self._catalog_item(entry, merged.get(entry.id)))
        for record in records:
            items.append(self._custom_item(record, merged.get(record.id)))
        known_ids = {entry.id for entry in catalog} | {record.id for record in records}
        for connector_id, conn in merged.items():
            if connector_id in known_ids:
                continue
            orphan = self._orphan_item(conn)
            if orphan is not None:
                items.append(orphan)
        return {"items": items}

    @staticmethod
    def _orphan_item(conn: dict[str, Any]) -> dict[str, Any] | None:
        """账号云仍有、本地已删的自定义连接；字段足够 UI 展示并触发删除。"""
        connector_id = str(conn.get("connector_id") or "").strip()
        if not connector_id:
            return None
        status = str(conn.get("status") or "")
        if status == _STATUS_NEEDS_REAUTH:
            error = conn.get("error") or "授权已失效，请重新连接以继续使用。"
        elif status == _STATUS_ERROR:
            error = conn.get("error") or "连接出错，请重新测试。"
        else:
            status = _STATUS_CONNECTED
            error = None
        return {
            "id": connector_id,
            "name": str(conn.get("name") or connector_id),
            "kind": "custom",
            "description": "账号云中仍存在、但本机已移除的自定义 MCP 连接",
            "available": True,
            "status": status,
            "url": str(conn.get("url") or ""),
            "tools": list(conn.get("tools") or []),
            "account": conn.get("account_label"),
            "error": error,
            "featured": False,
            "action": "",
            "auth_mode": _AUTH_MODE_OAUTH,
            "manual_token_allowed": False,
            "created_at": "",
            "last_checked_at": "",
            "orphan": True,
        }

    def _custom_item(self, record: _StoredConnector, conn: dict[str, Any] | None) -> dict[str, Any]:
        item = record.public()
        if conn is None:
            return item
        status = str(conn.get("status") or "")
        if status not in (_STATUS_CONNECTED, _STATUS_NEEDS_REAUTH, _STATUS_ERROR):
            return item
        item["status"] = status
        item["tools"] = list(conn.get("tools") or [])
        item["account"] = conn.get("account_label")
        if status == _STATUS_CONNECTED:
            item["error"] = None
        elif status == _STATUS_NEEDS_REAUTH:
            item["error"] = conn.get("error") or "授权已失效，请重新连接以继续使用。"
        else:
            item["error"] = conn.get("error") or "连接出错，请重新测试。"
        return item

    async def list_all_live(self, github_status: dict[str, Any] | None = None) -> dict[str, Any]:
        """API 用：顺带读取当前账号的云端连接状态；未登录时退回「未连接」。"""
        connections: list[dict[str, Any]] | None = None
        try:
            connections = await self._cloud_client().list_connections()
        except (McpCloudLoginRequired, McpCloudError):
            connections = None
        return self.list_all(github_status, connections=connections)

    @staticmethod
    def _catalog_entries() -> tuple[McpCatalogEntry, ...]:
        from flux.core.mcp_catalog import CATALOG

        return CATALOG

    def _catalog_item(self, entry: McpCatalogEntry, conn: dict[str, Any] | None) -> dict[str, Any]:
        available, reason = availability(self._settings, entry)
        item: dict[str, Any] = {
            **entry.public(),
            "available": available,
            "status": _STATUS_DISCONNECTED,
            "tools": [],
            "account": None,
            "error": None,
            "manual_token_allowed": False,
            "unavailable_reason": reason or None,
        }
        if not available:
            item.update({"status": _STATUS_UNAVAILABLE, "error": reason})
            return item
        if conn:
            status = str(conn.get("status") or _STATUS_ERROR)
            if status == _STATUS_CONNECTED:
                item.update(
                    {
                        "status": _STATUS_CONNECTED,
                        "tools": list(conn.get("tools") or []),
                        "account": conn.get("account_label"),
                        "error": None,
                    }
                )
            elif status == _STATUS_NEEDS_REAUTH:
                item.update(
                    {
                        "status": _STATUS_NEEDS_REAUTH,
                        "tools": list(conn.get("tools") or []),
                        "account": conn.get("account_label"),
                        "error": conn.get("error") or "授权已失效，请重新连接以继续使用。",
                    }
                )
            else:
                item.update(
                    {
                        "status": _STATUS_ERROR,
                        "tools": list(conn.get("tools") or []),
                        "account": conn.get("account_label"),
                        "error": conn.get("error") or "连接出错，请重新测试。",
                    }
                )
        return item

    def list_custom(self) -> list[dict[str, Any]]:
        return [item.public() for item in self._load()]

    def _find_record(self, connector_id: str) -> tuple[list[_StoredConnector], _StoredConnector]:
        records = self._load()
        record = next((item for item in records if item.id == connector_id), None)
        if record is None:
            raise NotFoundError(
                f"连接器不存在：{connector_id}", details={"connector_id": connector_id}
            )
        return records, record

    # --- 新增 / 探测 / 删除 ---

    async def add(
        self,
        name: str,
        url: str,
        *,
        access_token: str = "",
        auth_mode: str = "",
        client_kind: str = "",
    ) -> dict[str, Any]:
        """先探测；公开成功才标 connected，需要 OAuth 时返回 needs_auth。"""
        clean_name = validate_connector_name(name)
        clean_url = validate_connector_url(url)
        records = self._load()
        if any(item.name.lower() == clean_name.lower() for item in records):
            raise ConflictError(f"已经有一个同名连接器：{clean_name}")

        token = (access_token or "").strip()
        if auth_mode == _AUTH_MODE_MANUAL or token:
            record = await self._add_manual(clean_name, clean_url, token)
            records.append(record)
            self._save(records)
            return record.public()

        result = await self._prober.probe(clean_url)
        if result.ok:
            now = _now_iso()
            record = _StoredConnector(
                id=uuid.uuid4().hex,
                name=clean_name,
                url=clean_url,
                status=_STATUS_CONNECTED,
                tools=list(result.tools),
                error="",
                created_at=now,
                last_checked_at=now,
                auth_mode=_AUTH_MODE_NONE,
            )
            records.append(record)
            self._save(records)
            logger.info(
                "自定义 MCP 连接器已添加 name=%s url=%s tools=%d",
                record.name,
                record.url,
                len(record.tools or []),
            )
            return record.public()

        if result.auth_required:
            discovery_ok, discovery_error = await self._discovery_available(
                clean_url, result.resource_metadata
            )
            now = _now_iso()
            record = _StoredConnector(
                id=uuid.uuid4().hex,
                name=clean_name,
                url=clean_url,
                status=_STATUS_NEEDS_AUTH,
                tools=[],
                error=(
                    "该 MCP 端点需要 OAuth 授权，请完成授权后使用。"
                    if discovery_ok
                    else "无法自动完成 OAuth 发现，只能手动填写访问令牌（不推荐）。"
                ),
                created_at=now,
                last_checked_at=now,
                auth_mode=_AUTH_MODE_OAUTH,
                resource_metadata=result.resource_metadata,
                manual_token_allowed=not discovery_ok,
            )
            records.append(record)
            self._save(records)
            logger.info(
                "自定义 MCP 连接器需要 OAuth name=%s discovery_ok=%s",
                record.name,
                discovery_ok,
            )
            if discovery_error:
                logger.debug("OAuth 发现失败 name=%s reason=%s", record.name, discovery_error)
            return record.public()

        # 不落盘：失败不能表现为「已连接」。
        raise ValidationError(
            f"连接器测试失败：{result.error}",
            details={"url": clean_url, "reason": result.error, "probe": result.public()},
        )

    async def _add_manual(self, name: str, url: str, token: str) -> _StoredConnector:
        if not token:
            raise ValidationError("请填写访问令牌；该入口仅在无法自动完成 OAuth 时使用。")
        # 服务端也把关：手动令牌只是「发现不可用」时的次要入口，不能绕过 OAuth 主路径。
        anonymous = await self._prober.probe(url)
        if anonymous.ok:
            raise ValidationError("该 MCP 端点无需额外鉴权，可直接添加，不需要填写访问令牌。")
        if anonymous.auth_required:
            discovery_ok, _reason = await self._discovery_available(
                url, anonymous.resource_metadata
            )
            if discovery_ok:
                raise ValidationError(
                    "该服务支持标准 OAuth，请使用「连接」完成授权；"
                    "手动填写访问令牌仅在无法自动发现时使用。"
                )
        result = await self._prober.probe(url, authorization=f"Bearer {token}")
        if not result.ok:
            raise ValidationError(
                f"访问令牌无效或 MCP 服务不可用：{result.error}",
                details={"url": url, "reason": result.error},
            )
        now = _now_iso()
        record = _StoredConnector(
            id=uuid.uuid4().hex,
            name=name,
            url=url,
            status=_STATUS_CONNECTED,
            tools=list(result.tools),
            error="",
            created_at=now,
            last_checked_at=now,
            auth_mode=_AUTH_MODE_MANUAL,
        )
        try:
            user_id = await self._cloud_client().current_user_id()
            await self._cloud_client().put_connection(
                {
                    "user_id": user_id,
                    "connector_id": record.id,
                    "connector_kind": "custom",
                    "name": name,
                    "url": url,
                    "access_token": token,
                    "token_type": "bearer",
                    "scope": "",
                    "status": _STATUS_CONNECTED,
                    "tools": list(result.tools),
                    "error": "",
                }
            )
        except McpCloudLoginRequired as exc:
            raise AuthenticationError(str(exc)) from None
        except McpCloudError as exc:
            raise ValidationError(f"访问令牌未能保存到账号云：{exc}") from None
        return record

    async def probe(self, connector_id: str) -> dict[str, Any]:
        """重新探测：公开连接器走本地；OAuth / 手动令牌走云端 token。"""
        records = self._load()
        record = next((item for item in records if item.id == connector_id), None)
        entry = get_entry(connector_id)
        if record is None and entry is None:
            raise NotFoundError(
                f"连接器不存在：{connector_id}", details={"connector_id": connector_id}
            )
        if record is not None and record.auth_mode == _AUTH_MODE_NONE:
            return await self._probe_public(records, record)
        if record is not None:
            return await self._probe_cloud(connector_id, record.name, record.url, record)
        assert entry is not None
        item = await self._probe_cloud(connector_id, entry.name, entry.url, None)
        return item

    async def _probe_public(
        self, records: list[_StoredConnector], record: _StoredConnector
    ) -> dict[str, Any]:
        result: McpProbeResult = await self._prober.probe(record.url)
        record.last_checked_at = _now_iso()
        if result.ok:
            record.status = _STATUS_CONNECTED
            record.tools = list(result.tools)
            record.error = ""
        else:
            record.status = _STATUS_ERROR
            record.error = result.error or "连接失败"
        self._save(records)
        logger.info(
            "自定义 MCP 连接器探测 connector=%s ok=%s tools=%d",
            record.name,
            result.ok,
            len(result.tools),
        )
        return record.public()

    async def _probe_cloud(
        self,
        connector_id: str,
        name: str,
        url: str,
        record: _StoredConnector | None,
    ) -> dict[str, Any]:
        cloud = self._cloud_client()
        try:
            token_info = await cloud.get_token(connector_id)
        except McpCloudNotFound:
            raise ValidationError(
                "尚未连接该 MCP 服务，请先完成授权。",
                details={"connector_id": connector_id},
            ) from None
        except McpCloudLoginRequired as exc:
            raise AuthenticationError(str(exc)) from None
        except McpCloudError as exc:
            raise ValidationError(f"读取账号云连接失败：{exc}") from None

        token = str(token_info.get("access_token") or "")
        result = await self._prober.probe(url, authorization=f"Bearer {token}")
        status = _STATUS_CONNECTED
        error = ""
        tools = list(result.tools)
        final = token_info

        if not result.ok and result.auth_required:
            refreshed, refresh_error = await self._refresh(
                token_info, resource_url=url, connector_id=connector_id
            )
            if refreshed is not None:
                final = {**token_info, **refreshed}
                result = await self._prober.probe(
                    url, authorization=f"Bearer {final['access_token']}"
                )
                if result.ok:
                    tools = list(result.tools)
                else:
                    status = _STATUS_ERROR
                    error = result.error or "刷新令牌后仍无法连接。"
                    tools = []
            else:
                status = _STATUS_NEEDS_REAUTH
                error = refresh_error or "授权已失效，请重新连接以继续使用。"
                tools = []
        elif not result.ok:
            status = _STATUS_ERROR
            error = result.error or "连接失败"
            tools = []

        if status == _STATUS_CONNECTED and result.ok:
            error = ""

        try:
            await self._put_connection(
                token_info=final,
                connector_id=connector_id,
                name=name,
                url=url,
                kind="custom" if record is not None else "builtin",
                status=status,
                tools=tools,
                error=error,
            )
        except (McpCloudLoginRequired, McpCloudError) as exc:
            logger.warning("探测结果写回账号云失败 connector=%s err=%s", connector_id, exc)

        if record is not None:
            records = self._load()
            current = next((item for item in records if item.id == record.id), None)
            if current is not None:
                current.status = status
                current.tools = tools
                current.error = error
                current.last_checked_at = _now_iso()
                self._save(records)
            return record.public()

        entry = get_entry(connector_id)
        assert entry is not None
        conn = {
            "connector_id": connector_id,
            "status": status,
            "tools": tools,
            "error": error,
            "account_label": token_info.get("account_label"),
        }
        return self._catalog_item(entry, conn)

    async def _refresh(
        self,
        token_info: dict[str, Any],
        *,
        resource_url: str = "",
        connector_id: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        refresh_token = str(token_info.get("refresh_token") or "").strip()
        connector_id = (connector_id or str(token_info.get("connector_id") or "")).strip()
        entry = get_entry(connector_id) if connector_id else None
        is_preregistered = entry is not None and entry.auth_mode == AUTH_MODE_PREREGISTERED

        if is_preregistered:
            # 预注册项只使用目录共享凭据与固定令牌端点；state / 云端记录里的
            # client_id、client_secret、token_endpoint 一律不信任。
            creds = credentials_for(self._settings, entry)
            if creds is None:
                return None, "Flux 尚未配置该服务的应用凭据，无法刷新授权，请重新连接。"
            client_id, client_secret = creds
            token_endpoint = entry.token_endpoint
            if not token_endpoint:
                return None, "该连接器缺少固定的 OAuth 令牌端点，无法安全刷新授权。"
            if not _token_endpoint_matches_catalog(token_endpoint, entry.token_endpoint):
                return None, "刷新令牌的端点与官方目录不一致，已阻止发送应用密钥。"
        else:
            token_endpoint = str(token_info.get("token_endpoint") or "").strip()
            client_id = str(token_info.get("client_id") or "").strip()
            client_secret = str(token_info.get("client_secret") or "").strip()
            if (not client_id or not client_secret) and entry is not None:
                creds = credentials_for(self._settings, entry)
                if creds is not None:
                    client_id = client_id or creds[0]
                    client_secret = client_secret or creds[1]
            # 目录声明了固定端点时，云端记录不得把密钥引向别的主机。
            if (
                entry is not None
                and entry.token_endpoint
                and not _token_endpoint_matches_catalog(token_endpoint, entry.token_endpoint)
            ):
                return None, "刷新令牌的端点与官方目录不一致，已阻止发送应用密钥。"

        if not refresh_token or not token_endpoint or not client_id:
            return None, "授权已失效，且缺少刷新凭据，请重新连接。"
        try:
            result = await self._oauth.refresh(
                token_endpoint=token_endpoint,
                refresh_token=refresh_token,
                client_id=client_id,
                client_secret=client_secret,
                resource=str(token_info.get("url") or resource_url or ""),
            )
        except McpOauthError as exc:
            logger.info("MCP 令牌刷新失败 connector=%s status=%s", connector_id, exc.status)
            return None, f"授权刷新失败：{exc}"
        return (
            {
                "access_token": result.access_token,
                "refresh_token": result.refresh_token or refresh_token,
                "token_type": result.token_type,
                "scope": result.scope or token_info.get("scope") or "",
                "expires_at": _expires_at_iso(result.expires_in) or token_info.get("expires_at"),
            },
            "",
        )

    async def _put_connection(
        self,
        *,
        token_info: dict[str, Any],
        connector_id: str,
        name: str,
        url: str,
        kind: str,
        status: str,
        tools: list[str],
        error: str,
    ) -> None:
        user_id = token_info.get("user_id")
        if not user_id:
            user_id = await self._cloud_client().current_user_id()
        entry = get_entry(connector_id)
        is_preregistered = entry is not None and entry.auth_mode == AUTH_MODE_PREREGISTERED
        if is_preregistered:
            # 目录共享凭据只存在于 Flux 配置，绝不写进用户的账号云；令牌端点也固定为目录值。
            client_id = None
            client_secret = None
            token_endpoint = entry.token_endpoint or ""
        else:
            client_id = token_info.get("client_id") or None
            client_secret = token_info.get("client_secret") or None
            token_endpoint = token_info.get("token_endpoint") or ""
        payload = {
            "user_id": int(user_id),
            "connector_id": connector_id,
            "connector_kind": kind,
            "name": name,
            "url": url,
            "access_token": str(token_info.get("access_token") or ""),
            "refresh_token": token_info.get("refresh_token") or None,
            "client_id": client_id,
            "client_secret": client_secret,
            "token_endpoint": token_endpoint,
            "token_type": token_info.get("token_type") or "bearer",
            "scope": token_info.get("scope") or "",
            "expires_at": token_info.get("expires_at"),
            "status": status,
            "tools": list(tools),
            "error": error,
            "account_label": token_info.get("account_label"),
        }
        await self._cloud_client().put_connection(payload)

    # --- OAuth 启动 ---

    async def oauth_start(
        self,
        *,
        connector_id: str = "",
        name: str = "",
        url: str = "",
        client_kind: str = "mobile",
    ) -> dict[str, Any]:
        """生成 state + PKCE，登记到账号云，返回授权 URL（不返回 verifier）。"""
        if not self.redirect_uri:
            raise ValidationError("未配置 MCP OAuth 回调地址（FLUX_MCP_OAUTH_REDIRECT_URI）。")
        connector_id = (connector_id or "").strip()
        if get_entry(connector_id) is None and url.strip():
            # 新建自定义连接器：先校验地址，避免不安全 URL 落盘或触发发现请求。
            self._require_safe_url(url, "MCP 服务地址")
        target = await self._oauth_target(connector_id, name, url)
        if target["connector_kind"] == "builtin":
            entry = get_entry(target["connector_id"])
            assert entry is not None
            available, reason = availability(self._settings, entry)
            if not available:
                raise ValidationError(reason or "该连接器当前不可用。")
        elif target["record"] is not None and target["record"].auth_mode == _AUTH_MODE_NONE:
            raise ValidationError("该连接器无需 OAuth 授权，可以直接使用。")
        else:
            # 自定义连接器的 MCP 地址必须 https 且不是内网 / 保留地址。
            self._require_safe_url(target["url"], "MCP 服务地址")

        flow = await self._resolve_flow(target)
        if target["connector_kind"] == "custom":
            self._require_safe_url(flow.token_endpoint, "OAuth 令牌端点")
        else:
            entry = get_entry(target["connector_id"])
            # 官方固定令牌端点在目录里写死，可直接信任；DCR 目录项按自定义规则校验。
            if entry is not None and not entry.token_endpoint:
                self._require_safe_url(flow.token_endpoint, "OAuth 令牌端点")
        state = secrets.token_urlsafe(32)
        verifier, challenge = generate_pkce()
        payload = {
            "state": state,
            "code_verifier": verifier,
            "client_kind": client_kind if client_kind in ("mobile", "desktop", "web") else "web",
            "connector_id": target["connector_id"],
            "connector_kind": target["connector_kind"],
            "name": target["name"],
            "url": target["url"],
            "client_id": flow.client_id if flow.dcr else None,
            "client_secret": flow.client_secret if flow.dcr else None,
            "scope": flow.scope,
            "token_endpoint": flow.token_endpoint,
            "issuer": flow.issuer,
            "resource_metadata_url": flow.resource_metadata_url,
        }
        try:
            await self._cloud_client().register_state(payload)
        except McpCloudLoginRequired as exc:
            raise AuthenticationError(str(exc)) from None
        except McpCloudConflict as exc:
            raise ConflictError(str(exc)) from None
        except McpCloudError as exc:
            raise ValidationError(f"登记授权状态失败：{exc}") from None

        authorization_url = McpOauthClient.authorization_url(
            authorization_endpoint=flow.authorization_endpoint,
            client_id=flow.client_id,
            redirect_uri=self.redirect_uri,
            state=state,
            code_challenge=challenge,
            scope=flow.scope,
            scope_param=flow.scope_param,
            extra_params=flow.extra_params,
            resource=target["url"],
        )
        logger.info(
            "MCP OAuth 已启动 connector=%s kind=%s client_kind=%s",
            target["connector_id"],
            target["connector_kind"],
            payload["client_kind"],
        )
        return {
            "status": _STATUS_NEEDS_AUTH,
            "connector_id": target["connector_id"],
            "connector_kind": target["connector_kind"],
            "authorization_url": authorization_url,
            "expires_in": _STATE_TTL_SECONDS,
        }

    async def _oauth_target(self, connector_id: str, name: str, url: str) -> dict[str, Any]:
        connector_id = (connector_id or "").strip()
        entry = get_entry(connector_id) if connector_id else None
        if entry is not None:
            return {
                "connector_id": entry.id,
                "connector_kind": "builtin",
                "name": entry.name,
                "url": entry.url,
                "entry": entry,
                "record": None,
            }
        records = self._load()
        record = next((item for item in records if item.id == connector_id), None)
        if record is not None:
            return {
                "connector_id": record.id,
                "connector_kind": "custom",
                "name": record.name,
                "url": record.url,
                "entry": None,
                "record": record,
            }
        if not name or not url:
            raise NotFoundError(
                f"连接器不存在：{connector_id}", details={"connector_id": connector_id}
            )
        clean_name = validate_connector_name(name)
        clean_url = validate_connector_url(url)
        if any(item.name.lower() == clean_name.lower() for item in records):
            raise ConflictError(f"已经有一个同名连接器：{clean_name}")
        now = _now_iso()
        record = _StoredConnector(
            id=uuid.uuid4().hex,
            name=clean_name,
            url=clean_url,
            status=_STATUS_NEEDS_AUTH,
            created_at=now,
            last_checked_at=now,
            auth_mode=_AUTH_MODE_OAUTH,
        )
        records.append(record)
        self._save(records)
        return {
            "connector_id": record.id,
            "connector_kind": "custom",
            "name": record.name,
            "url": record.url,
            "entry": None,
            "record": record,
        }

    async def _discovery_available(self, url: str, resource_metadata: str) -> tuple[bool, str]:
        try:
            prm = await self._oauth.discover_protected_resource(
                url, resource_metadata_url=resource_metadata
            )
            if not prm.authorization_servers:
                return False, "受保护资源元数据缺少 authorization_servers。"
            await self._oauth.discover_authorization_server(prm.authorization_servers[0])
            return True, ""
        except McpOauthError as exc:
            return False, str(exc)

    async def _resolve_flow(self, target: dict[str, Any]) -> _OAuthFlow:
        entry: McpCatalogEntry | None = target.get("entry")
        record: _StoredConnector | None = target.get("record")
        url = target["url"]
        resource_metadata = record.resource_metadata if record is not None else ""

        if entry is not None and entry.auth_mode == AUTH_MODE_PREREGISTERED:
            creds = credentials_for(self._settings, entry)
            if creds is None:
                raise ValidationError("Flux 尚未配置该服务的应用凭据，暂无法连接。")
            client_id, client_secret = creds
            scopes: tuple[str, ...] = entry.scopes
            authorization_endpoint = entry.authorization_endpoint
            token_endpoint = entry.token_endpoint
            issuer = ""
            prm_url = ""
            try:
                prm = await self._oauth.discover_protected_resource(
                    url, resource_metadata_url=resource_metadata
                )
                prm_url = prm.resource_metadata_url
                if prm.authorization_servers:
                    issuer = prm.authorization_servers[0]
                    as_meta = await self._oauth.discover_authorization_server(issuer)
                    authorization_endpoint = (
                        entry.authorization_endpoint or as_meta.authorization_endpoint
                    )
                    token_endpoint = entry.token_endpoint or as_meta.token_endpoint
                if entry.use_discovered_scopes and prm.scopes_supported:
                    scopes = prm.scopes_supported
            except McpOauthError:
                # 预注册流程有官方固定端点兜底；范围不足时在下面报清楚
                pass
            # Slack 等服务的授权范围由预注册应用决定；PRP 没给 scopes 时不强行拼参数，
            # 让授权页按应用配置处理（明确失败好过臆造 scope）。
            return _OAuthFlow(
                authorization_endpoint=authorization_endpoint,
                token_endpoint=token_endpoint,
                client_id=client_id,
                client_secret=client_secret,
                scope=" ".join(scopes),
                issuer=issuer,
                resource_metadata_url=prm_url,
                scope_param=entry.authorize_scope_param,
                extra_params=dict(entry.extra_authorize_params),
                dcr=False,
            )

        # DCR 路径（自定义或官方 dcr 目录项）
        prm = await self._oauth.discover_protected_resource(
            url, resource_metadata_url=resource_metadata
        )
        if not prm.authorization_servers:
            raise McpOauthError("该 MCP 服务的受保护资源元数据没有声明授权服务器。")
        issuer = prm.authorization_servers[0]
        as_meta = await self._oauth.discover_authorization_server(issuer)
        scopes: tuple[str, ...] = entry.scopes if entry is not None else ()
        if entry is not None and entry.use_discovered_scopes and prm.scopes_supported:
            scopes = prm.scopes_supported
        if not scopes:
            scopes = prm.scopes_supported
        if entry is not None and entry.id == "atlassian" and "offline_access" not in scopes:
            scopes = (*scopes, "offline_access")
        scope_text = " ".join(scopes)
        client = await self._oauth.register_client(
            as_meta, redirect_uri=self.redirect_uri, scope=scope_text
        )
        return _OAuthFlow(
            authorization_endpoint=as_meta.authorization_endpoint,
            token_endpoint=as_meta.token_endpoint,
            client_id=client.client_id,
            client_secret=client.client_secret,
            scope=scope_text,
            issuer=as_meta.issuer or issuer,
            resource_metadata_url=prm.resource_metadata_url,
            dcr=True,
        )

    # --- OAuth 回调完成 ---

    async def complete_oauth(self, state: str, code: str) -> dict[str, Any]:
        """消费 state → 换票 → 已授权探测 → 写账号云。失败不写 connected。"""
        try:
            ctx = await self._cloud_client().consume_state(state)
        except McpCloudNotFound:
            raise McpOauthError("授权状态无效、已过期或已被使用，请重新发起连接。") from None
        except McpCloudError as exc:
            raise McpOauthError(f"账号云校验授权状态失败：{exc}") from None

        connector_id = str(ctx.get("connector_id") or "")
        entry = get_entry(connector_id) if connector_id else None
        if entry is not None:
            # 官方目录项：URL 与令牌端点只用目录固定值，绝不信任 state 带回的端点，
            # 避免预注册 client_secret 被发往攻击者主机。
            name = entry.name
            kind = "builtin"
            url = entry.url
            token_endpoint = entry.token_endpoint
            if not token_endpoint:
                if entry.auth_mode == AUTH_MODE_PREREGISTERED:
                    raise McpOauthError("该连接器缺少固定的 OAuth 令牌端点，无法安全完成授权。")
                # DCR 目录项（如 Notion）的令牌端点来自发现，按自定义规则校验。
                token_endpoint = str(ctx.get("token_endpoint") or "")
                try:
                    ensure_safe_remote_url(token_endpoint, label="OAuth 令牌端点")
                except McpOauthError as exc:
                    raise McpOauthError(str(exc)) from None
        else:
            name = str(ctx.get("name") or connector_id)
            kind = "custom"
            url = str(ctx.get("url") or "")
            token_endpoint = str(ctx.get("token_endpoint") or "")
            for value, label in (
                (url, "MCP 服务地址"),
                (token_endpoint, "OAuth 令牌端点"),
            ):
                try:
                    ensure_safe_remote_url(value, label=label)
                except McpOauthError as exc:
                    raise McpOauthError(str(exc)) from None

        is_preregistered = entry is not None and entry.auth_mode == AUTH_MODE_PREREGISTERED
        if is_preregistered:
            # 预注册凭据永远只来自 Flux 配置，不使用 state 里的 client_id / secret；
            # 这些目录共享凭据也绝不写进账号云。
            creds = credentials_for(self._settings, entry)
            if creds is None:
                raise McpOauthError("Flux 尚未配置该服务的应用凭据，无法完成授权。")
            client_id, client_secret = creds
            persist_client_id: str | None = None
            persist_client_secret: str | None = None
        else:
            client_id = str(ctx.get("client_id") or "")
            client_secret = str(ctx.get("client_secret") or "")
            if not client_id and entry is not None:
                creds = credentials_for(self._settings, entry)
                if creds is not None:
                    client_id, client_secret = creds
            # 仅 DCR / 自定义连接自己的动态客户端凭据允许写入云端。
            persist_client_id = client_id or None
            persist_client_secret = client_secret or None
        if not client_id:
            raise McpOauthError("授权状态缺少客户端标识，请重新发起连接。")
        # 发送共享密钥前再次确认目标端点就是目录固定端点。
        if (
            entry is not None
            and entry.token_endpoint
            and not _token_endpoint_matches_catalog(token_endpoint, entry.token_endpoint)
        ):
            raise McpOauthError("OAuth 令牌端点与官方目录不一致，已阻止发送应用密钥。")
        redirect_uri = self.redirect_uri
        if not redirect_uri:
            raise McpOauthError("未配置 MCP OAuth 回调地址，请联系管理员。")

        try:
            token = await self._oauth.exchange_code(
                token_endpoint=token_endpoint,
                code=code,
                redirect_uri=redirect_uri,
                client_id=client_id,
                code_verifier=str(ctx.get("code_verifier") or ""),
                client_secret=client_secret,
                resource=url,
            )
        except McpOauthError as exc:
            raise McpOauthError(f"授权码换票失败：{exc}") from None

        user_id = int(ctx.get("user_id") or 0)
        probe = await self._prober.probe(url, authorization=f"Bearer {token.access_token}")
        status = _STATUS_CONNECTED if probe.ok else _STATUS_ERROR
        tools = list(probe.tools) if probe.ok else []
        error = "" if probe.ok else (probe.error or "授权成功，但无法连接该 MCP 服务。")
        token_info = {
            "user_id": user_id,
            "access_token": token.access_token,
            "refresh_token": token.refresh_token,
            "client_id": persist_client_id,
            "client_secret": persist_client_secret,
            "token_endpoint": token_endpoint,
            "token_type": token.token_type,
            "scope": token.scope or str(ctx.get("scope") or ""),
            "expires_at": _expires_at_iso(token.expires_in),
        }
        try:
            await self._put_connection(
                token_info=token_info,
                connector_id=connector_id,
                name=name,
                url=url,
                kind=kind,
                status=status,
                tools=tools,
                error=error,
            )
        except McpCloudError as exc:
            raise McpOauthError(f"授权成功，但保存凭据到账号云失败：{exc}") from None

        # 云端令牌写入成功后同步本地自定义记录：不能让它继续停在 needs_auth，
        # 否则删除时会被误判成纯本地记录而留下云端令牌。
        self._sync_local_connection(connector_id, status=status, tools=tools, error=error)

        logger.info(
            "MCP OAuth 完成 connector=%s kind=%s status=%s tools=%d",
            connector_id,
            kind,
            status,
            len(tools),
        )
        return {
            "status": status,
            "connector_id": connector_id,
            "name": name,
            "tools": tools,
            "error": error,
        }

    # --- 删除 ---

    async def remove(self, connector_id: str) -> dict[str, Any]:
        """删除自定义连接器（同时删云端凭据）；官方目录只断开、不消失。

        只有公开 MCP（``auth_mode == "none"``）可以直接删本地。OAuth / 手动令牌记录
        一律先删云端：未登录或云端失败都保留本地，避免「本地删了、云端令牌还在」。
        """
        entry = get_entry(connector_id)
        if entry is not None:
            removed_cloud = await self._delete_cloud(connector_id)
            if not removed_cloud:
                raise NotFoundError(
                    f"尚未连接该 MCP 服务：{connector_id}",
                    details={"connector_id": connector_id},
                )
            logger.info("官方 MCP 连接器已断开 connector=%s", connector_id)
            return {"removed": True, "id": connector_id}

        records = self._load()
        record = next((item for item in records if item.id == connector_id), None)
        if record is None:
            # 本地已删、云端仍残留的自定义连接：先删云，成功才算移除。
            removed_cloud = await self._delete_custom_cloud(connector_id)
            if not removed_cloud:
                raise NotFoundError(
                    f"连接器不存在：{connector_id}", details={"connector_id": connector_id}
                )
            logger.info("账号云 MCP 孤儿连接已移除 connector=%s", connector_id)
            return {"removed": True, "id": connector_id, "cloud_removed": True}

        if _is_local_only_record(record):
            # 公开 MCP 没有云端令牌：清理云端残留只是尽力而为，云错误不得阻断本地删除。
            removed_cloud = await self._delete_optional_cloud(connector_id)
        else:
            # OAuth / 手动令牌（含仍显示 needs_auth 的记录）必须先删云；失败保留本地。
            removed_cloud = await self._delete_custom_cloud(connector_id)
        kept = [item for item in records if item.id != connector_id]
        self._save(kept)
        logger.info("自定义 MCP 连接器已移除 connector=%s cloud=%s", connector_id, removed_cloud)
        return {"removed": True, "id": connector_id, "cloud_removed": removed_cloud}

    async def _delete_custom_cloud(self, connector_id: str) -> bool:
        """自定义连接器删除云端凭据：失败即抛错；云端已不存在（404 / removed=false）视为可删。"""
        try:
            payload = await self._cloud_client().delete_connection(connector_id)
        except McpCloudLoginRequired as exc:
            raise AuthenticationError(str(exc)) from None
        except McpCloudNotFound:
            return False
        except McpCloudError as exc:
            raise ValidationError(f"删除账号云 MCP 连接失败：{exc}") from None
        return bool(payload.get("removed"))

    async def _delete_optional_cloud(self, connector_id: str) -> bool:
        """纯本地记录尽力清理云端残留：任何云端错误都不阻断本地删除。"""
        try:
            payload = await self._cloud_client().delete_connection(connector_id)
        except McpCloudError:
            return False
        return bool(payload.get("removed"))

    async def _delete_cloud(self, connector_id: str) -> bool:
        try:
            payload = await self._cloud_client().delete_connection(connector_id)
        except McpCloudLoginRequired:
            return False
        except McpCloudNotFound:
            return False
        except McpCloudError as exc:
            logger.warning("删除账号云 MCP 连接失败 connector=%s err=%s", connector_id, exc)
            return False
        return bool(payload.get("removed"))

    # --- 运行时注入 ---

    def servers(self) -> dict[str, dict[str, Any]]:
        """同步视图：只返回公开（无需令牌）的自定义服务器 `{name: {url}}`。

        OAuth / 手动令牌连接器需要先从账号云取 token，见 `servers_with_tokens`。
        """
        result: dict[str, dict[str, Any]] = {}
        for record in self._load():
            if record.status != _STATUS_CONNECTED or record.auth_mode != _AUTH_MODE_NONE:
                continue
            name = record.name.strip()
            if not name or name.lower() in _RESERVED_NAMES or name in result:
                continue
            result[name] = {"url": record.url}
        return result

    async def servers_with_tokens(self) -> dict[str, dict[str, Any]]:
        """运行时视图：公开 MCP 保持 `{url}`；OAuth 连接补 `headers.Authorization`。

        token 只存在于本进程写出的 0600 隔离配置里，绝不进日志或客户端界面。
        """
        result = self.servers()
        records = {item.id: item for item in self._load()}
        try:
            connections = await self._cloud_client().list_connections()
        except (McpCloudLoginRequired, McpCloudError):
            return result

        for conn in connections:
            if str(conn.get("status") or "") != _STATUS_CONNECTED:
                continue
            connector_id = str(conn.get("connector_id") or "").strip()
            url = str(conn.get("url") or "").strip()
            if not connector_id or not url:
                continue
            record = records.get(connector_id)
            if record is not None:
                # 公开记录由同步视图注入，不带云端令牌；其余自定义记录仍需鉴权。
                if record.auth_mode == _AUTH_MODE_NONE:
                    continue
                name = record.name.strip()
            else:
                entry = get_entry(connector_id)
                if entry is None:
                    # 本地已删除、只剩云端令牌的自定义连接是孤儿：绝不静默注入 Agent。
                    continue
                name = entry.name
            name = name.strip()
            if not name or name.lower() in _RESERVED_NAMES or name in result:
                continue
            try:
                token_info = await self._cloud_client().get_token(connector_id)
            except (McpCloudLoginRequired, McpCloudError):
                continue
            token_info = await self._fresh_token_for_runtime(token_info, conn, name, url)
            if token_info is None:
                continue
            token = str(token_info.get("access_token") or "").strip()
            if not token:
                continue
            result[name] = {
                "url": url,
                "headers": {"Authorization": f"Bearer {token}"},
            }
        return result

    async def _fresh_token_for_runtime(
        self,
        token_info: dict[str, Any],
        conn: dict[str, Any],
        name: str,
        url: str,
    ) -> dict[str, Any] | None:
        """运行时注入前确保令牌未过期；刷新失败则持久化 needs_reauth 并跳过注入。"""
        expiry = _parse_iso(token_info.get("expires_at"))
        if expiry is None or expiry > datetime.now(tz=timezone.utc) + timedelta(seconds=60):
            return token_info

        connector_id = str(conn.get("connector_id") or token_info.get("connector_id") or "")
        refreshed, reason = await self._refresh(
            token_info, resource_url=url, connector_id=connector_id
        )
        if refreshed is not None:
            final = {**token_info, **refreshed}
            try:
                await self._put_connection(
                    token_info=final,
                    connector_id=connector_id,
                    name=name,
                    url=url,
                    kind=str(conn.get("kind") or "builtin"),
                    status=_STATUS_CONNECTED,
                    tools=list(conn.get("tools") or []),
                    error="",
                )
            except (McpCloudLoginRequired, McpCloudError):
                logger.warning("MCP 刷新结果写回账号云失败 connector=%s", connector_id)
            return final

        try:
            await self._put_connection(
                token_info=token_info,
                connector_id=connector_id,
                name=name,
                url=url,
                kind=str(conn.get("kind") or "builtin"),
                status=_STATUS_NEEDS_REAUTH,
                tools=list(conn.get("tools") or []),
                error=reason or "授权已失效，请重新连接以继续使用。",
            )
        except (McpCloudLoginRequired, McpCloudError):
            logger.warning("MCP needs_reauth 状态写回账号云失败 connector=%s", connector_id)
        return None


__all__ = [
    "McpConnectorService",
    "validate_connector_name",
    "validate_connector_url",
]
