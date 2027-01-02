"""设置页「连接器」：内置连接器目录 + 用户自定义 MCP 服务器。

和 `backend/flux/api/v1/connectors.py` 不是同一套东西：那个接口是 Agent 执行
connector action（主规格 §12.7），这里只管理「哪些外部 MCP 服务器接入了 Flux」。
设置页使用独立的 `/api/v1/mcp-connectors`，不会改变旧 action API 的行为。

自定义连接器必须先用真实 MCP 协议探测通过（initialize + tools/list）才会落盘；
探测失败的服务器不会以「已连接」状态保存。会话状态只保留展示字段，不涉及令牌。
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import os
import re
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from flux.config import Settings
from flux.core.agent_runtime.platforms import secure_file
from flux.core.mcp_probe import McpProbeClient, McpProbeResult
from flux.errors import ConfigurationError, ConflictError, NotFoundError, ValidationError
from flux.logging import get_logger

if TYPE_CHECKING:
    from flux.core.key_vault.service import KeyVaultService

logger = get_logger(__name__)

#: 连接器名字长上限；也会作为 MCP 配置里的 server key
_MAX_NAME_CHARS = 64
_MAX_URL_CHARS = 2048
#: Bearer 认证密钥长度上限（与密钥库条目同量级）
_MAX_SECRET_CHARS = 4096
_MAX_FILE_BYTES = 1 << 20
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_RESERVED_NAMES = {"flux"}

_AUTH_NONE = "none"
_AUTH_BEARER = "bearer"

_STATUS_CONNECTED = "connected"
_STATUS_ERROR = "error"
_STATUS_DISCONNECTED = "disconnected"
_STATUS_COMING_SOON = "coming_soon"
_STATUS_NEEDS_REAUTH = "needs_reauth"

#: 已保存的认证密钥无法解码/解密时对用户展示的统一文案。
_CORRUPTED_CREDENTIAL_MESSAGE = "凭据损坏，请重新填写"


class _CredentialCorrupted(Exception):
    """已保存的认证密钥无法解码/解密；对外统一映射为 422。

    单独用内部异常，避免 `binascii.Error` 或密钥库的 503 冒泡成 500/503。
    """


#: 内置连接器目录。GitHub 已完整接入；其余先占位，点击不发起任何连接。
_BUILTIN_CONNECTORS: tuple[dict[str, Any], ...] = (
    {
        "id": "github",
        "name": "GitHub",
        "kind": "builtin",
        "description": "读写仓库、提交代码与创建 Pull Request",
        "available": True,
        "status": _STATUS_DISCONNECTED,
        "featured": False,
        "action": "github",
    },
    {
        "id": "figma",
        "name": "Figma",
        "kind": "builtin",
        "description": "读取设计稿与组件信息",
        "available": False,
        "status": _STATUS_COMING_SOON,
        "featured": True,
        "action": "",
    },
    {
        "id": "gmail",
        "name": "Gmail",
        "kind": "builtin",
        "description": "搜索与读取邮件",
        "available": False,
        "status": _STATUS_COMING_SOON,
        "featured": True,
        "action": "",
    },
    {
        "id": "google-calendar",
        "name": "Google Calendar",
        "kind": "builtin",
        "description": "查看日程与安排会议",
        "available": False,
        "status": _STATUS_COMING_SOON,
        "featured": True,
        "action": "",
    },
    {
        "id": "google-drive",
        "name": "Google Drive",
        "kind": "builtin",
        "description": "读取云端文件与文档",
        "available": False,
        "status": _STATUS_COMING_SOON,
        "featured": True,
        "action": "",
    },
)


def _now_iso() -> str:
    return datetime.now(tz=timezone.utc).isoformat()


def _github_item(status: dict[str, Any] | None) -> dict[str, Any]:
    """把 GitHub 账号态映射成连接器状态；缺 repo scope 时提示重新连接。"""
    item = dict(_BUILTIN_CONNECTORS[0])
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


def _require_expected_version(value: Any) -> int:
    """校验 PATCH 的 `expected_version` 必须是真正的整数。

    `bool` 是 `int` 的子类，而 `int()` 会把 `1.0` / `"1"` 静默收窄成 1；
    直接类型判断可以避免客户端用错误类型绕过并发保护。
    """
    if type(value) is not int:
        raise ValidationError(
            "expected_version 必须是整数",
            details={"loc": ["body", "expected_version"]},
        )
    return value


def _mask_secret(secret: str) -> str:
    """生成展示用 hint。

    长度 >= 16 时保留末 4 位（前面掩码）；更短的密钥不暴露任何位，只提示已保存。
    长度按原文计算（不 strip），确保和落盘保存的值一致。
    """
    if len(secret) >= 16:
        return f"••••{secret[-4:]}"
    return "已保存"


def _request_secret(auth: Mapping[str, Any]) -> str:
    """请求里的 secret 原文；缺省 / null 视为空字符串。"""
    raw = auth.get("secret")
    return "" if raw is None else str(raw)


def _reject_secret_without_auth(auth_type: str, auth: Mapping[str, Any]) -> None:
    """`type=none` 却带了非空 secret 时直接拒绝，绝不静默丢弃。"""
    if auth_type == _AUTH_NONE and _request_secret(auth).strip():
        raise ValidationError("未启用认证时不能填写密钥")


def _validate_secret(secret: str) -> None:
    """校验 Bearer 认证密钥的字符边界；错误文案绝不包含密钥原文。

    HTTP 头值只能容纳可打印 ASCII：含空白、换行或非 ASCII 时 httpx/h11 会在
    构造请求头时抛异常（甚至会带上原文），必须在落库/探测前直接拒绝。
    """
    if not secret.strip():
        raise ValidationError("认证密钥不能全为空白字符")
    if secret != secret.strip():
        raise ValidationError("认证密钥首尾不能有空格或换行")
    if any(not (0x21 <= ord(ch) <= 0x7E) for ch in secret):
        raise ValidationError("认证密钥只能包含可打印的 ASCII 字符")
    if len(secret) > _MAX_SECRET_CHARS:
        raise ValidationError(f"认证密钥不能超过 {_MAX_SECRET_CHARS} 个字符")


def _normalize_auth(auth: Mapping[str, Any] | None) -> tuple[str, str]:
    """解析请求里的 `auth`，返回 `(type, secret)`；`type=none` 时 secret 恒为空。"""
    if not auth:
        return _AUTH_NONE, ""
    auth_type = str(auth.get("type") or _AUTH_NONE).strip().lower()
    if auth_type == _AUTH_NONE:
        # 无需认证时不允许携带密钥：静默丢弃会让用户误以为密钥已生效。
        _reject_secret_without_auth(auth_type, auth)
        return _AUTH_NONE, ""
    if auth_type != _AUTH_BEARER:
        raise ValidationError("认证方式只支持 none 或 bearer")
    secret = str(auth.get("secret") or "")
    if not secret:
        raise ValidationError("使用 Bearer 认证时请填写认证密钥")
    _validate_secret(secret)
    return _AUTH_BEARER, secret


def _auth_headers(auth_type: str, secret: str) -> dict[str, str]:
    if auth_type == _AUTH_BEARER and secret:
        return {"Authorization": f"Bearer {secret}"}
    return {}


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
    #: 配置版本：新建从 1 起；存量记录缺少该字段时按 1 读取。
    version: int = 1
    auth_type: str = _AUTH_NONE
    #: `KeyVaultService.seal_text` 产物的 base64，绝不写入明文。
    auth_sealed: str = ""
    #: 末 4 位掩码，供列表/详情展示，不参与解密。
    auth_hint: str = ""

    def public(self) -> dict[str, Any]:
        auth: dict[str, Any] = {"type": self.auth_type or _AUTH_NONE}
        if self.auth_type == _AUTH_BEARER:
            auth.update({"saved": True, "hint": self.auth_hint or "••••"})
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
            "created_at": self.created_at,
            "last_checked_at": self.last_checked_at,
            "version": self.version,
            "auth": auth,
        }

    def to_record(self) -> dict[str, Any]:
        auth: dict[str, Any] = {"type": self.auth_type or _AUTH_NONE}
        if self.auth_type == _AUTH_BEARER:
            auth.update({"secret": self.auth_sealed, "hint": self.auth_hint})
        return {
            "id": self.id,
            "name": self.name,
            "url": self.url,
            "status": self.status,
            "tools": list(self.tools or []),
            "error": self.error,
            "created_at": self.created_at,
            "last_checked_at": self.last_checked_at,
            "version": self.version,
            "auth": auth,
        }


def _version_of(raw: Any) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return 1
    return value if value >= 1 else 1


def _record_of(raw: Any) -> _StoredConnector | None:
    if not isinstance(raw, dict):
        return None
    connector_id = str(raw.get("id") or "").strip()
    name = str(raw.get("name") or "").strip()
    url = str(raw.get("url") or "").strip()
    if not connector_id or not name or not url:
        return None
    tools = raw.get("tools")
    auth = raw.get("auth")
    auth_type = _AUTH_NONE
    auth_sealed = ""
    auth_hint = ""
    if isinstance(auth, dict):
        candidate = str(auth.get("type") or _AUTH_NONE).strip().lower()
        sealed = str(auth.get("secret") or "")
        if candidate == _AUTH_BEARER and sealed:
            auth_type = _AUTH_BEARER
            auth_sealed = sealed
            auth_hint = str(auth.get("hint") or "") or "••••"
    return _StoredConnector(
        id=connector_id,
        name=name,
        url=url,
        status=str(raw.get("status") or _STATUS_CONNECTED),
        tools=[str(item) for item in tools] if isinstance(tools, list) else [],
        error=str(raw.get("error") or ""),
        created_at=str(raw.get("created_at") or ""),
        last_checked_at=str(raw.get("last_checked_at") or ""),
        version=_version_of(raw.get("version")),
        auth_type=auth_type,
        auth_sealed=auth_sealed,
        auth_hint=auth_hint,
    )


class McpConnectorService:
    """自定义 MCP 连接器的探测、持久化与运行时注入视图。"""

    def __init__(
        self,
        settings: Settings,
        *,
        prober: McpProbeClient | None = None,
        key_vault: KeyVaultService | None = None,
    ) -> None:
        self._settings = settings
        self._prober = prober or McpProbeClient()
        # 认证密钥复用密钥库的同一把主密钥；不在本服务里另读主密钥或另做加密。
        self._key_vault = key_vault
        # 串行化「读文件 → 改内存 → 写文件」这段同步逻辑，避免并发丢更新。
        # 仅覆盖单进程内的协程并发：桌面后端是单进程；多进程同时写同一文件
        # 不在这把锁的保护范围内。网络探测必须在锁外进行，锁内不允许出现 await。
        self._lock = asyncio.Lock()

    @property
    def path(self) -> Path:
        return self._settings.mcp_connectors_path

    # --- 认证密钥 ---

    def _seal_secret(self, secret: str) -> str:
        if self._key_vault is None:
            raise ConfigurationError("认证密钥加密未配置，无法保存认证信息")
        return base64.b64encode(self._key_vault.seal_text(secret)).decode("ascii")

    def _open_secret(self, sealed: str) -> str:
        if self._key_vault is None:
            raise ConfigurationError("认证密钥加密未配置，无法读取已保存的认证信息")
        try:
            return self._key_vault.open_text(base64.b64decode(sealed, validate=True))
        except (binascii.Error, ValueError, ConfigurationError) as exc:
            # 非法 base64、信封损坏或主密钥不匹配都归为同一种「凭据损坏」，
            # 由调用方决定是 422 还是标记坏记录；绝不让 binascii.Error 冒泡成 500。
            raise _CredentialCorrupted() from exc

    def _headers_for(self, record: _StoredConnector) -> dict[str, str]:
        """已保存连接器的探测/运行时认证头；无认证返回空字典。"""
        if record.auth_type != _AUTH_BEARER or not record.auth_sealed:
            return {}
        return _auth_headers(_AUTH_BEARER, self._open_secret(record.auth_sealed))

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

    def _mark_corrupted(self, record: _StoredConnector) -> bool:
        """把无法解密的连接器标成 error；返回是否修改了记录。"""
        if record.status == _STATUS_ERROR and record.error == _CORRUPTED_CREDENTIAL_MESSAGE:
            return False
        record.status = _STATUS_ERROR
        record.error = _CORRUPTED_CREDENTIAL_MESSAGE
        return True

    def _load_with_corruption_check(self) -> list[_StoredConnector]:
        """加载记录并标记凭据损坏项；坏记录不阻断其它连接器。

        单条坏记录不能拖垮整次列表/注入：只标记它本身（不增 version、
        不动 name/url/auth_sealed），其余记录原样返回。日志只记 id。
        """
        records = self._load()
        changed = False
        for record in records:
            if record.auth_type != _AUTH_BEARER or not record.auth_sealed:
                continue
            try:
                self._open_secret(record.auth_sealed)
            except _CredentialCorrupted:
                # 只记连接器 id，绝不写 name/url/secret/sealed/异常原文。
                logger.warning("自定义 MCP 连接器凭据损坏 connector=%s", record.id)
                if self._mark_corrupted(record):
                    changed = True
        if changed:
            try:
                self._save(records)
            except ValidationError:
                logger.warning("自定义 MCP 连接器凭据损坏状态写入失败")
        return records

    # --- 列表 ---

    def list_all(self, github_status: dict[str, Any] | None = None) -> dict[str, Any]:
        """返回内置目录 + 自定义连接器；GitHub 状态来自现有 GitHub 服务。"""
        items: list[dict[str, Any]] = []
        for builtin in _BUILTIN_CONNECTORS:
            if builtin["id"] == "github":
                items.append(_github_item(github_status))
            else:
                items.append(dict(builtin))
        items.extend(item.public() for item in self._load_with_corruption_check())
        return {"items": items}

    def list_custom(self) -> list[dict[str, Any]]:
        return [item.public() for item in self._load_with_corruption_check()]

    # --- 新增 / 探测 / 删除 ---

    async def add(
        self,
        name: str,
        url: str,
        auth: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """先探测，通过才保存；失败抛 ValidationError（带可读原因）。"""
        clean_name = validate_connector_name(name)
        clean_url = validate_connector_url(url)
        auth_type, secret = _normalize_auth(auth)
        records = self._load()
        if any(item.name.lower() == clean_name.lower() for item in records):
            raise ConflictError(f"已经有一个同名连接器：{clean_name}")
        # 网络探测不持锁：避免串行化慢服务器；锁内只做同步的文件读写。
        result = await self._prober.probe(clean_url, headers=_auth_headers(auth_type, secret))
        if not result.ok:
            # 不落盘：失败不能表现为「已连接」。
            raise ValidationError(
                f"连接器测试失败：{result.error}",
                details={"url": clean_url, "reason": result.error, "probe": result.public()},
            )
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
            version=1,
            auth_type=auth_type,
            auth_sealed=self._seal_secret(secret) if auth_type == _AUTH_BEARER else "",
            auth_hint=_mask_secret(secret) if auth_type == _AUTH_BEARER else "",
        )
        async with self._lock:
            # 探测期间可能有并发 add 写入同名连接器，必须重新在最新文件上检查。
            records = self._load()
            if any(item.name.lower() == clean_name.lower() for item in records):
                raise ConflictError(f"已经有一个同名连接器：{clean_name}")
            records.append(record)
            self._save(records)
        logger.info(
            "自定义 MCP 连接器已添加 name=%s url=%s tools=%d",
            record.name,
            record.url,
            len(record.tools or []),
        )
        return record.public()

    async def update(
        self,
        connector_id: str,
        *,
        expected_version: int,
        name: str | None = None,
        url: str | None = None,
        auth: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """原位修改自定义连接器：新配置探测通过后才替换并让 version 加 1。

        - `auth=None` 沿用旧认证；`auth.type=none` 清除密钥；`type=bearer` 可沿用旧密钥。
        - 已有保存密钥且地址变更时必须重新填写密钥，绝不把旧密钥发往新地址。
        - 失败时旧配置（name/url/auth/status/tools/version）保持不变，绝不「先新增再删除」。
        """
        # 版本号必须严格是 int；在读取文件/探测之前就拒绝，避免任何副作用。
        expected_version = _require_expected_version(expected_version)
        # 第一段锁：校验版本/重名/认证，并取出探测所需的快照；随后释放锁做网络探测。
        async with self._lock:
            records = self._load()
            record = next((item for item in records if item.id == connector_id), None)
            if record is None:
                raise NotFoundError(
                    f"连接器不存在：{connector_id}", details={"connector_id": connector_id}
                )
            if expected_version != record.version:
                raise ConflictError(
                    "连接器配置已被修改，请刷新后重试。",
                    details={
                        "connector_id": connector_id,
                        "expected_version": expected_version,
                        "current_version": record.version,
                    },
                )

            new_name = validate_connector_name(name) if name is not None else record.name
            new_url = validate_connector_url(url) if url is not None else record.url
            if any(
                item.id != record.id and item.name.lower() == new_name.lower() for item in records
            ):
                raise ConflictError(f"已经有一个同名连接器：{new_name}")

            # 旧密钥沿用是在快照记录上解析的；第二段锁里只要 version 未变，
            # 就说明记录没有被别人改过，可以直接使用这里算出的认证三元组。
            # 地址变更判断用规范化后的 url，纯格式差异不算换地址。
            url_changed = new_url != record.url
            auth_type, secret, auth_sealed, auth_hint = self._resolve_update_auth(
                record, auth, url_changed=url_changed
            )

        # 探测不持锁：慢服务器不能阻塞其它连接器的读写。
        result = await self._prober.probe(new_url, headers=_auth_headers(auth_type, secret))
        if not result.ok:
            # 不落盘：旧配置原样保留，草稿留给客户端表单。
            raise ValidationError(
                f"连接器测试失败：{result.error}",
                details={"url": new_url, "reason": result.error, "probe": result.public()},
            )

        now = _now_iso()
        # 第二段锁：在探测期间可能发生了 update/remove/add，必须基于最新文件重新校验。
        async with self._lock:
            records = self._load()
            current = next((item for item in records if item.id == connector_id), None)
            if current is None:
                # 探测期间已被删除：绝不能把旧的连接器写回文件。
                raise NotFoundError(
                    f"连接器不存在：{connector_id}", details={"connector_id": connector_id}
                )
            if expected_version != current.version:
                raise ConflictError(
                    "连接器配置已被修改，请刷新后重试。",
                    details={
                        "connector_id": connector_id,
                        "expected_version": expected_version,
                        "current_version": current.version,
                    },
                )
            if any(
                item.id != current.id and item.name.lower() == new_name.lower() for item in records
            ):
                raise ConflictError(f"已经有一个同名连接器：{new_name}")

            current.name = new_name
            current.url = new_url
            current.status = _STATUS_CONNECTED
            current.tools = list(result.tools)
            current.error = ""
            current.last_checked_at = now
            current.version += 1
            current.auth_type = auth_type
            current.auth_sealed = auth_sealed
            current.auth_hint = auth_hint
            self._save(records)
        logger.info(
            "自定义 MCP 连接器已更新 connector=%s name=%s version=%d tools=%d",
            current.id,
            current.name,
            current.version,
            len(current.tools or []),
        )
        return current.public()

    def _open_saved_secret(self, record: _StoredConnector) -> str:
        """读取旧密钥；损坏时统一返回 422，不让内部异常冒泡。"""
        try:
            return self._open_secret(record.auth_sealed)
        except _CredentialCorrupted as exc:
            raise ValidationError(
                _CORRUPTED_CREDENTIAL_MESSAGE,
                details={"loc": ["body", "auth", "secret"]},
            ) from exc

    def _resolve_update_auth(
        self,
        record: _StoredConnector,
        auth: Mapping[str, Any] | None,
        *,
        url_changed: bool,
    ) -> tuple[str, str, str, str]:
        """计算 PATCH 后的认证三元组 `(type, 明文 secret, 密文, hint)`。

        已有保存密钥且地址变更时，禁止沿用旧密钥：否则会把旧密钥的
        Authorization 头发往一个全新的地址。
        """
        has_saved_secret = record.auth_type == _AUTH_BEARER and bool(record.auth_sealed)

        if auth is None:
            # 省略 auth：保留旧认证；探测仍使用已保存的密钥。
            if not has_saved_secret:
                return _AUTH_NONE, "", "", ""
            if url_changed:
                raise ValidationError(
                    "更换地址后请重新填写密钥",
                    details={"loc": ["body", "auth", "secret"]},
                )
            secret = self._open_saved_secret(record)
            return _AUTH_BEARER, secret, record.auth_sealed, record.auth_hint

        auth_type = str(auth.get("type") or _AUTH_NONE).strip().lower()
        if auth_type == _AUTH_NONE:
            # 显式清除已保存的认证密钥；但带了密钥时拒绝，不能静默丢弃。
            _reject_secret_without_auth(auth_type, auth)
            return _AUTH_NONE, "", "", ""
        if auth_type != _AUTH_BEARER:
            raise ValidationError("认证方式只支持 none 或 bearer")

        # 只有缺省 / None / "" 才算「未提供新密钥」；0、False 等假值必须
        # 转成字符串后走校验，不能静默当作沿用旧密钥。
        raw_secret = auth.get("secret")
        if raw_secret is not None and str(raw_secret) != "":
            secret = str(raw_secret)
            # 非法密钥直接 422，不能静默回退到旧密钥。
            _validate_secret(secret)
            return _AUTH_BEARER, secret, self._seal_secret(secret), _mask_secret(secret)
        # bearer 但未提供新密钥：旧配置已有密钥则沿用，否则要求填写。
        if has_saved_secret:
            if url_changed:
                raise ValidationError(
                    "更换地址后请重新填写密钥",
                    details={"loc": ["body", "auth", "secret"]},
                )
            return (
                _AUTH_BEARER,
                self._open_saved_secret(record),
                record.auth_sealed,
                record.auth_hint,
            )
        raise ValidationError("使用 Bearer 认证时请填写认证密钥")

    async def probe(self, connector_id: str) -> dict[str, Any]:
        """重新探测已保存的连接器，并更新状态与工具清单。"""
        records = self._load()
        record = next((item for item in records if item.id == connector_id), None)
        if record is None:
            raise NotFoundError(
                f"连接器不存在：{connector_id}", details={"connector_id": connector_id}
            )
        # 探测期间配置可能被 PATCH/删除，先记下版本快照，回来后据此判断能否写回。
        probed_version = record.version
        try:
            headers = self._headers_for(record)
        except _CredentialCorrupted as exc:
            # 凭据损坏是可修复的用户错误：422 提示重新填写，而不是 500/503。
            raise ValidationError(
                _CORRUPTED_CREDENTIAL_MESSAGE,
                details={"loc": ["body", "auth", "secret"]},
            ) from exc
        result: McpProbeResult = await self._prober.probe(record.url, headers=headers)
        async with self._lock:
            records = self._load()
            current = next((item for item in records if item.id == connector_id), None)
            if current is None:
                raise NotFoundError(
                    f"连接器不存在：{connector_id}", details={"connector_id": connector_id}
                )
            if current.version != probed_version:
                # 探测期间配置已被修改：这次结果基于旧配置，丢弃且不写盘。
                logger.info(
                    "自定义 MCP 连接器探测期间配置已变更，丢弃结果 connector=%s", connector_id
                )
                return current.public()
            current.last_checked_at = _now_iso()
            if result.ok:
                current.status = _STATUS_CONNECTED
                current.tools = list(result.tools)
                current.error = ""
            else:
                current.status = _STATUS_ERROR
                current.error = result.error or "连接失败"
            self._save(records)
        logger.info(
            "自定义 MCP 连接器探测 connector=%s ok=%s tools=%d",
            current.name,
            result.ok,
            len(result.tools),
        )
        return current.public()

    async def remove(self, connector_id: str) -> dict[str, Any]:
        async with self._lock:
            records = self._load()
            kept = [item for item in records if item.id != connector_id]
            if len(kept) == len(records):
                raise NotFoundError(
                    f"连接器不存在：{connector_id}", details={"connector_id": connector_id}
                )
            self._save(kept)
        logger.info("自定义 MCP 连接器已移除 connector=%s", connector_id)
        return {"removed": True, "id": connector_id}

    # --- 运行时注入 ---

    def servers(self) -> dict[str, dict[str, Any]]:
        """Run 注入视图：只返回已连接的自定义服务器。

        无认证时是 `{name: {url}}`；带 Bearer 时额外注入
        `{"headers": {"Authorization": "Bearer …"}}`，供各运行时原样写入配置。
        失败（error）的连接器不注入，避免拖慢 Agent 启动；用户重新测试通过后自动恢复。
        """
        result: dict[str, dict[str, Any]] = {}
        records = self._load()
        changed = False
        for record in records:
            if record.status != _STATUS_CONNECTED:
                continue
            # 先解密再判断是否注入：坏记录即使名字不可用也要落盘标记。
            try:
                headers = self._headers_for(record)
            except _CredentialCorrupted:
                # 单条凭据损坏不能拖垮整个 Run：标记后跳过，其它连接器照常注入。
                # 日志只记 id，绝不写 name/url/密钥/密文/异常原文。
                logger.warning("自定义 MCP 连接器凭据损坏，跳过注入 connector=%s", record.id)
                if self._mark_corrupted(record):
                    changed = True
                continue
            except ConfigurationError:
                # 密钥库未配置属于部署问题，同样只跳过这一个连接器。
                logger.warning(
                    "自定义 MCP 连接器认证密钥无法读取，跳过注入 connector=%s", record.id
                )
                continue
            name = record.name.strip()
            if not name or name.lower() in _RESERVED_NAMES or name in result:
                continue
            item: dict[str, Any] = {"url": record.url}
            if headers:
                item["headers"] = headers
            result[name] = item
        if changed:
            try:
                self._save(records)
            except ValidationError:
                logger.warning("自定义 MCP 连接器凭据损坏状态写入失败")
        return result


__all__ = [
    "McpConnectorService",
    "validate_connector_name",
    "validate_connector_url",
]
