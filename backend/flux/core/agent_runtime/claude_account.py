"""Claude Code 订阅（claude.ai）登录态管理。

背景：Flux 的 Claude Code Run 直接调用用户机器上的 `claude` CLI。密钥库通道会给
子进程注入 `ANTHROPIC_API_KEY`；但如果用户想用 Claude 订阅额度，就必须让 CLI 进入
登录态。Flux 不读写用户全局 `~/.claude`，而是让官方 CLI 把订阅登录做成一份长期令牌，
存在 Flux 自己的隔离目录（`~/.flux/claude-account/token`，0600），Run 时只以
`CLAUDE_CODE_OAUTH_TOKEN` 注入子进程环境。

登录方式（官方、可在远程服务器使用）：`claude setup-token`。它会在终端打印一个
可在手机/任意浏览器打开的授权链接；用户登录 claude.ai 后，页面给出一段
`code#state`，粘回终端即可。CLI 随后打印一年期 OAuth 令牌。本模块只解析并保存这枚
令牌，绝不在日志、状态接口或异常信息里输出令牌本身。
"""

from __future__ import annotations

import asyncio
import contextlib
import hmac
import json
import os
import re
import shutil
import threading
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from flux.config import Settings
from flux.core.agent_runtime.platforms import secure_file
from flux.core.context.redact import redact
from flux.errors import ConfigurationError, NotFoundError, ValidationError
from flux.logging import get_logger

logger = get_logger(__name__)

#: 账号级被动标记（均为 0600、不含任何密钥）：
#: - `.auth_expired`：Run 收到鉴权错误时写入，重新登录成功后删除；
#: - `.last_used`：Run 注入该账号时更新时间戳，主账号提升时按它挑「最近使用」。
_AUTH_EXPIRED_FILE = ".auth_expired"
_LAST_USED_FILE = ".last_used"
#: 账号根目录下的显式主账号标记（内容是 account_id），不再按 mtime 推导。
_PRIMARY_FILE = "primary"
#: 槽内元数据（0600，仅非密钥字段）：created_at（Claude 令牌读不出服务方账号 id）。
_META_FILE = "meta.json"
#: 登录暂存目录前缀：完成前不进入账号列表，成功后按 UUID 归档。
_STAGING_PREFIX = ".staging-"

#: 官方 setup-token 产出的订阅令牌前缀（`sk-ant-oat01-...`）
_TOKEN_RE = re.compile(r"sk-ant-oat[0-9]*-[A-Za-z0-9._-]+")
#: 授权页链接（claude.ai OAuth，带 PKCE）；只取这两个官方域名
_AUTHORIZE_URL_RE = re.compile(
    r"https://(?:claude\.com/cai/oauth/authorize|platform\.claude\.com/oauth/authorize)"
    r"[^\s\x1b\x07\"'<>]*"
)
#: OSC 8 超链接：`ESC ] 8 ; params ; URL BEL`（CLI 会把授权链接做成可点击文本）
_OSC8_RE = re.compile(r"\x1b\]8;[^;]*;([^\x07\x1b]*)(?:\x07|\x1b\\)")
#: 其余 ANSI / OSC 控制序列
_ESCAPE_RE = re.compile(
    r"\x1b\][^\x07]*(?:\x07|\x1b\\)"  # OSC
    r"|\x1b\[[0-9;?]*[ -/]*[@-~]"  # CSI
    r"|\x1b[@-_]"  # 其它双字节转义
)
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

#: 等 CLI 打印授权链接的上限；正常网络下是秒级
_PROMPT_TIMEOUT_SECONDS = 25.0
#: 一次登录会话的最长寿命（OAuth 授权码通常 10 分钟过期，这里留余量兜底）
_LOGIN_MAX_SECONDS = 20 * 60.0
#: 已结束的登录会话在内存里保留多久（够前端轮询到终态）
_LOGIN_KEEP_SECONDS = 10 * 60.0
#: 令牌文件读取上限（正常只有几十字节）
_MAX_TOKEN_BYTES = 4096

_PENDING_STATUSES = ("starting", "pending")


def claude_account_home(settings: Settings) -> Path:
    """旧版单账号登录态目录（`FLUX_CLAUDE_ACCOUNT_HOME`）。

    新代码优先使用 `claude_accounts_root` 下的按账号隔离目录；本函数保留为
    旧登录态的迁移来源，并在没有账号时作为旧接口的兜底路径。
    """
    raw = (settings.claude_account_home or "").strip()
    if raw:
        return Path(raw).expanduser()
    return Path.home() / ".flux" / "claude-account"


def claude_accounts_root(settings: Settings) -> Path:
    """多账号根目录：`~/.flux/claude-accounts/<account_id>/`。"""
    return settings.claude_accounts_root_path


def primary_claude_account_id(settings: Settings) -> str | None:
    """旧接口 / Run 注入使用的「主账号」槽 UUID；没有账号返回 None。"""
    service = ClaudeAccountService(settings)
    service._ensure_migrated()  # noqa: SLF001 - 模块级 helper 与实例共用同一迁移逻辑
    return service.primary_account_id()


def primary_claude_account_home(settings: Settings) -> Path:
    """旧接口 / Run 注入使用的「主账号」目录；没有账号时退回旧单账号目录。"""
    service = ClaudeAccountService(settings)
    service._ensure_migrated()  # noqa: SLF001 - 模块级 helper 与实例共用同一迁移逻辑
    account_id = service.primary_account_id()
    return service.account_home(account_id) if account_id else claude_account_home(settings)


def strip_terminal_escapes(text: str) -> str:
    """去掉 ANSI / OSC 控制序列，保留可读文本（不含任何令牌清洗）。"""
    cleaned = _OSC8_RE.sub("", text or "")
    cleaned = _ESCAPE_RE.sub("", cleaned)
    cleaned = _CONTROL_RE.sub("", cleaned)
    return cleaned.replace("\r", "\n")


def parse_authorize_url(text: str) -> str:
    """从 CLI 输出里取官方授权页链接；取不到返回空串。

    优先读 OSC 8 超链接里的完整 URL（终端宽度较窄时可见文本会被折行），
    再退回到普通文本里的官方域名。取最长的一条，避免截断。
    """
    body = text or ""
    candidates: list[str] = []
    for match in _OSC8_RE.finditer(body):
        value = match.group(1).strip()
        if _AUTHORIZE_URL_RE.fullmatch(value):
            candidates.append(value)
    plain = strip_terminal_escapes(body)
    candidates.extend(match.group(0) for match in _AUTHORIZE_URL_RE.finditer(plain))
    if not candidates:
        return ""
    # 去掉链接末尾常见标点（终端输出里可能紧跟句号/引号）
    cleaned = [item.rstrip(".,;:)]}>") for item in candidates]
    return max(cleaned, key=len)


def parse_subscription_token(text: str) -> str:
    """从 CLI 输出里取长期令牌；取不到返回空串。"""
    match = _TOKEN_RE.search(text or "")
    return match.group(0) if match else ""


def _display_text(text: str, literals: Sequence[str] = ()) -> str:
    """把 CLI 原文清洗成可展示文本：先去控制序列，再走统一打码。

    顺序很重要：打码必须作用于**完整原文**，否则先截断会把跨边界的字面量切成
    片段、精确清单匹配不到。统一规则同时挡住 `sk-ant-oat…`、JWT 与配置字面量。
    """
    return redact(strip_terminal_escapes(text), literals=literals).text


def _redact(text: str, limit: int = 400, *, literals: Sequence[str] = ()) -> str:
    """给用户看的失败摘要：去控制序列、统一打码、只留最后几行。"""
    cleaned = _display_text(text, literals)
    lines = [line.strip() for line in cleaned.splitlines() if line.strip()]
    return " | ".join(lines[-4:])[-limit:]


@dataclass
class _LoginSession:
    login_id: str
    process: Any
    #: 本次登录实际写入的暂存槽（新 UUID，成功后归档；不同登录互不共享）
    account_id: str = ""
    #: 调用方要求重新登录的原槽 UUID；空 = 新账号。登录成功后才确定最终落点。
    target_account_id: str = ""
    #: 登录成功后的最终槽 UUID（新槽或就地更新的原槽）。
    final_account_id: str = ""
    #: 是否就地更新了已有槽（同一令牌再次登录 / 显式指定原槽）。
    updated: bool = False
    #: 旧接口（未指定槽、非新建）发起：成功前未绑定，复用/状态/退出按此识别。
    legacy: bool = False
    master_fd: int | None = None
    using_pty: bool = False
    created_at: float = field(default_factory=time.monotonic)
    status: str = "starting"
    url: str = ""
    message: str = ""
    output: str = ""
    code_submitted: bool = False
    token_captured: bool = False
    ready: asyncio.Event = field(default_factory=asyncio.Event)
    pump: asyncio.Task[None] | None = None
    watchdog: asyncio.Task[None] | None = None

    def public(self) -> dict[str, Any]:
        return {
            "login_id": self.login_id,
            "account_id": (
                self.final_account_id or self.target_account_id or self.account_id or None
            ),
            "updated": self.updated,
            "status": self.status,
            "url": self.url,
            "message": self.message,
            "needs_code": True,
            "expires_in": max(0, int(_LOGIN_MAX_SECONDS - (time.monotonic() - self.created_at))),
        }


class ClaudeAccountService:
    """Claude Code 订阅登录态、官方 setup-token 登录与退出。"""

    def __init__(self, settings: Settings, *, home: Path | None = None) -> None:
        self._settings = settings
        self._home = home
        self._logins: dict[str, _LoginSession] = {}

    @property
    def _literals(self) -> tuple[str, ...]:
        """配置的可控脱敏字面量（`FLUX_REDACTION_LITERALS`），与项目其余路径同口径。"""
        return self._settings.redaction_literal_list

    # --- 路径 / 令牌 ---

    @property
    def home(self) -> Path:
        """显式账号目录；未指定时退回旧版单账号目录。"""
        return self._home or claude_account_home(self._settings)

    @property
    def accounts_root(self) -> Path:
        """按账号隔离的根目录。"""
        return claude_accounts_root(self._settings)

    def account_home(self, account_id: str) -> Path:
        return self.accounts_root / _safe_account_id(account_id)

    def _account_token_path(self, account_id: str) -> Path:
        return self.account_home(account_id) / "token"

    def _account_cli_config_dir(self, account_id: str) -> Path:
        return self.account_home(account_id) / "cli-config"

    def _login_cli_config_dir(self, staging_id: str) -> Path:
        return self._staging_home(staging_id) / "cli-config"

    def _staging_token_path(self, staging_id: str) -> Path:
        return self._staging_home(staging_id) / "token"

    def _store_token(self, token: str, account_id: str) -> None:
        """把令牌原子写入最终账号槽（创建 / 就地更新都走这里）。"""
        value = (token or "").strip()
        if not value.startswith("sk-ant-") or len(value) < 24:
            raise ValidationError("Claude 返回的订阅令牌格式无法识别")
        home = self.account_home(account_id)
        _secure_dir(home, create=True)
        tmp = home / ".token.tmp"
        tmp.write_text(value + "\n", encoding="utf-8")
        secure_file(tmp)
        destination = self._account_token_path(account_id)
        os.replace(tmp, destination)
        secure_file(destination)

    @property
    def token_path(self) -> Path:
        """主账号的 token；没有账号时退回旧目录，兼容旧调用方。"""
        account_id = self.primary_account_id()
        return self._account_token_path(account_id) if account_id else self.home / "token"

    @property
    def cli_config_dir(self) -> Path:
        """登录过程给 CLI 的隔离配置目录，避免读写用户全局 `~/.claude`。"""
        account_id = self.primary_account_id()
        return self._account_cli_config_dir(account_id) if account_id else self.home / "cli-config"

    def binary_path(self) -> str:
        override = (os.environ.get("FLUX_CLAUDE_CODE_CLI_BINARY") or "").strip()
        if override:
            return override
        return shutil.which("claude") or "claude"

    def token(self, account_id: str | None = None) -> str | None:
        """读取订阅令牌；不存在或格式异常返回 None。绝不记录令牌内容。"""
        if self._home is not None and not account_id:
            wanted = None
        else:
            wanted = _safe_account_id(account_id) if account_id else self.primary_account_id()
        path = self._account_token_path(wanted) if wanted else self.home / "token"
        return self._read_token_path(path)

    def _read_token_path(self, path: Path) -> str | None:
        """按路径读令牌（不查 primary）：快照调用方已定账号时避免二次读主账号。"""
        try:
            if not path.is_file() or path.stat().st_size > _MAX_TOKEN_BYTES:
                return None
            value = path.read_text(encoding="utf-8").strip()
        except OSError:
            logger.warning("claude 订阅令牌不可读 path=%s", path)
            return None
        if not value.startswith("sk-ant-"):
            return None
        return value

    def has_token(self, account_id: str | None = None) -> bool:
        return self.token(account_id) is not None

    def _save_token(self, token: str, staging_id: str) -> None:
        """登录过程中先把令牌写进暂存槽；成功后再决定就地更新还是归档。"""
        value = (token or "").strip()
        if not value.startswith("sk-ant-") or len(value) < 24:
            raise ValidationError("Claude 返回的订阅令牌格式无法识别")
        home = self._staging_home(staging_id)
        _secure_dir(home, create=True)
        tmp = home / ".token.tmp"
        tmp.write_text(value + "\n", encoding="utf-8")
        secure_file(tmp)
        destination = self._staging_token_path(staging_id)
        os.replace(tmp, destination)
        secure_file(destination)

    # --- 账号目录 ---

    def _account_ids(self) -> list[str]:
        root = self.accounts_root
        try:
            names = [
                path.name
                for path in root.iterdir()
                if path.is_dir() and _valid_account_id(path.name)
            ]
        except (FileNotFoundError, NotADirectoryError, OSError):
            return []
        return sorted(names)

    def _staging_home(self, staging_id: str) -> Path:
        return self.accounts_root / f"{_STAGING_PREFIX}{_safe_account_id(staging_id)}"

    def _read_meta(self, account_id: str) -> dict[str, Any]:
        try:
            raw = (self.account_home(account_id) / _META_FILE).read_text(encoding="utf-8")
            data = json.loads(raw)
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _write_meta(self, account_id: str) -> None:
        """写槽内元数据（0600，只有创建时间；令牌绝不进元数据）。"""
        home = self.account_home(account_id)
        home.mkdir(parents=True, exist_ok=True)
        existing = self._read_meta(account_id)
        payload = {
            "created_at": existing.get("created_at") or datetime.now(timezone.utc).isoformat(),
        }
        if not _write_private_marker(home / _META_FILE, json.dumps(payload, ensure_ascii=False)):
            logger.warning("claude 账号元数据写入失败 account=%s", account_id)

    def _ensure_migrated(self) -> None:
        """把旧单账号 token 迁移成第一个隔离账号（可重复执行，已迁移则不再覆盖）。

        槽 id 固定为 UUID；Claude 令牌是不透明字符串，读不出服务方账号 id，
        迁移时同样生成新 UUID，不再使用 `default`。
        """
        if self._home is not None:
            # 显式目录 = 命名订阅档案，令牌就地存放，绝不迁移进账号槽串号。
            return
        legacy_token = self.home / "token"
        if not legacy_token.is_file() or self._account_ids():
            return
        account_id = str(uuid.uuid4())
        target = self.account_home(account_id)
        try:
            _secure_dir(self.accounts_root)
            _secure_dir(target, create=True)
            shutil.move(str(legacy_token), str(target / "token"))
            secure_file(target / "token")
        except OSError:
            logger.warning("claude 订阅登录态迁移失败 legacy=%s target=%s", legacy_token, target)
            with contextlib.suppress(OSError):
                if target.is_dir() and not any(target.iterdir()):
                    target.rmdir()
            return
        self._write_meta(account_id)
        logger.info("claude 订阅登录态已迁移 account=%s home=%s", account_id, target)
        # 旧单账号迁移成第一个账号时它就是主账号。
        self._ensure_primary_after_login(account_id)

    # --- 主账号标记 / 账号级被动标记 ---

    @property
    def primary_marker_path(self) -> Path:
        return self.accounts_root / _PRIMARY_FILE

    def _read_primary_marker(self) -> str:
        try:
            value = self.primary_marker_path.read_text(encoding="utf-8").strip()
        except (OSError, ValueError):
            return ""
        return value if _valid_account_id(value) else ""

    def _write_primary_marker(self, account_id: str) -> bool:
        if not _write_private_marker(self.primary_marker_path, account_id + "\n"):
            logger.warning("claude 主账号标记写入失败 account=%s", account_id)
            return False
        return True

    def _clear_primary_marker(self) -> None:
        with contextlib.suppress(OSError):
            self.primary_marker_path.unlink()

    def _login_rank(self, account_id: str) -> tuple[int, float, str]:
        """最近登录：token mtime 最新，同 mtime 取 id 字典序最大。"""
        token = self._account_token_path(account_id)
        try:
            mtime = token.stat().st_mtime
            has_token = token.is_file()
        except OSError:
            mtime, has_token = 0.0, False
        return (1 if has_token else 0, mtime, account_id)

    def _usage_rank(self, account_id: str) -> tuple[int, float, float, str]:
        """最近使用：`.last_used` 最新；没有使用记录的回退到登录 mtime。"""
        last_used = self.last_used_at(account_id)
        return (
            1 if last_used is not None else 0,
            last_used or 0.0,
            self._login_rank(account_id)[1],
            account_id,
        )

    def _is_logged_in_account(self, account_id: str) -> bool:
        return self.has_token(account_id)

    def _ensure_primary_after_login(self, account_id: str) -> None:
        """登录 / 首次迁移时初始化主账号：只有当前没有任何有效标记才写。"""
        marker = self._read_primary_marker()
        if marker and marker in self._account_ids():
            return
        self._write_primary_marker(account_id)

    def _promote_after_logout(self, removed: str) -> str | None:
        """删掉 primary 后，把「最近使用」的剩余账号提为 primary；没有则清除标记。"""
        remaining = [item for item in self._account_ids() if item != removed]
        candidates = [item for item in remaining if self._is_logged_in_account(item)]
        if not candidates:
            self._clear_primary_marker()
            return None
        promoted = max(candidates, key=self._usage_rank)
        self._write_primary_marker(promoted)
        return promoted

    def is_auth_expired(self, account_id: str) -> bool:
        """账号是否被 Run 的鉴权错误被动标记（不做任何主动探测）。"""
        wanted = _safe_account_id(account_id)
        return (self.account_home(wanted) / _AUTH_EXPIRED_FILE).is_file()

    def mark_auth_expired(self, account_id: str) -> None:
        """被动标记登录失效；写入失败只留 warning，绝不影响 Run。"""
        wanted = _safe_account_id(account_id)
        home = self.account_home(wanted)
        if not home.is_dir():
            return
        stamp = datetime.now(timezone.utc).isoformat()
        if not _write_private_marker(home / _AUTH_EXPIRED_FILE, stamp + "\n"):
            logger.warning("claude auth_expired 标记写入失败 account=%s", wanted)

    def clear_auth_expired(self, account_id: str) -> None:
        wanted = _safe_account_id(account_id)
        with contextlib.suppress(OSError):
            (self.account_home(wanted) / _AUTH_EXPIRED_FILE).unlink()

    def touch_last_used(self, account_id: str) -> None:
        """记录 Run 最近使用过该账号（只写时间戳，不含任何凭据）。"""
        wanted = _safe_account_id(account_id)
        home = self.account_home(wanted)
        if not home.is_dir():
            return
        if not _write_private_marker(home / _LAST_USED_FILE, f"{time.time():.6f}\n"):
            logger.warning("claude last_used 标记写入失败 account=%s", wanted)

    def last_used_at(self, account_id: str) -> float | None:
        wanted = _safe_account_id(account_id)
        try:
            raw = (self.account_home(wanted) / _LAST_USED_FILE).read_text(encoding="utf-8")
            return float(raw.strip())
        except (OSError, ValueError):
            return None

    def set_primary(self, account_id: str) -> str:
        """把某个已登录账号设为显式 primary（旧接口 / Run 注入都读这个标记）。"""
        wanted = _safe_account_id(account_id)
        self._ensure_migrated()
        if wanted not in self._account_ids():
            raise NotFoundError(f"账号 {wanted} 不存在", details={"account_id": wanted})
        if not self._is_logged_in_account(wanted):
            raise ValidationError(
                "该账号还没有完成登录，不能设为主账号",
                details={"account_id": wanted},
            )
        if not self._write_primary_marker(wanted):
            raise ConfigurationError("保存主账号标记失败", details={"account_id": wanted})
        logger.info("claude 主账号已切换 account=%s", wanted)
        return wanted

    def primary_account_id(self) -> str | None:
        """显式 primary 标记指向的账号；没有标记时按最近登录初始化一次并落盘。

        旧实现按 token mtime 推导，账号目录一变（重新登录 / touch）就会漂移；
        改为落盘后，用户设置的 primary 不再被登录时间影响。
        """
        self._ensure_migrated()
        account_ids = self._account_ids()
        if not account_ids:
            return None
        stored = self._read_primary_marker()
        if stored and stored in account_ids:
            return stored
        chosen = max(account_ids, key=self._login_rank)
        self._write_primary_marker(chosen)
        return chosen

    def list_accounts(self) -> list[dict[str, Any]]:
        """列出全部账号槽（含未登录），旧接口按 primary 取值。"""
        self._ensure_migrated()
        primary = self.primary_account_id()
        return [
            {**self.status(account_id), "primary": account_id == primary}
            for account_id in self._account_ids()
        ]

    def _allocate_account_id(self) -> str:
        """分配一个账号槽 id：固定 UUID，生成后永不改名。"""
        return str(uuid.uuid4())

    # --- 状态 ---

    def status(self, account_id: str | None = None) -> dict[str, Any]:
        """账号状态；不传 account_id 时读取主账号（旧接口语义）。

        显式目录（命名订阅档案）不走账号槽：直接读该目录的 token，与 codex 对称。
        """
        self._ensure_migrated()
        explicit = self._home is not None and not account_id
        wanted = (
            None
            if explicit
            else (_safe_account_id(account_id) if account_id else self.primary_account_id())
        )
        has_token = (
            self.token() is not None if explicit else bool(wanted and self.has_token(wanted))
        )
        payload: dict[str, Any] = {
            "logged_in": has_token,
            "auth_mode": "subscription" if has_token else None,
            "account_id": wanted,
            #: Run 收到鉴权错误后被动标记；重新登录成功清除（不做主动探测）。
            "auth_expired": bool(has_token and wanted is not None and self.is_auth_expired(wanted)),
            "home": str(self.account_home(wanted) if wanted else self.home),
            "binary": self.binary_path(),
            "binary_found": shutil.which(self.binary_path()) is not None,
            "created_at": None,
            "pending_login": self._latest_pending(
                wanted,
                include_legacy=not account_id,
                legacy_only=not account_id and wanted is None and not explicit,
            ),
        }
        if has_token:
            token_path = self.home / "token" if explicit else self._account_token_path(wanted)  # type: ignore[arg-type]
            with contextlib.suppress(OSError):
                payload["created_at"] = datetime.fromtimestamp(
                    token_path.stat().st_mtime, tz=timezone.utc
                ).isoformat()
        return payload

    # --- 登录 ---

    async def start_login(
        self, account_id: str | None = None, *, new_account: bool = False
    ) -> dict[str, Any]:
        """启动官方 `claude setup-token`，等到授权链接出现或进程提前退出。

        - `account_id` 指定账号槽（重新登录已有账号）；
        - `new_account=True` 新建一个账号槽（多账号入口）；
        - 都不传时沿用旧接口语义：作用于主账号，没有账号则新建。
        不同 account_id 的 pending 登录互不共享；同一账号进行中的登录返回同一会话。
        """
        self._reap()
        if self._home is not None and not account_id:
            existing = self._latest_pending()
            if existing is not None:
                return existing
        if not account_id and not new_account and self._home is None:
            existing = self._latest_pending(legacy_only=True)
            if existing is not None:
                return existing
        binary = self.binary_path()
        if shutil.which(binary) is None:
            raise ConfigurationError(
                "没有找到 Claude Code 命令行，无法登录订阅账号",
                details={
                    "binary": binary,
                    "hint": "安装 Claude Code，或设置 FLUX_CLAUDE_CODE_CLI_BINARY",
                },
            )
        self._ensure_migrated()
        if account_id:
            target_account = _safe_account_id(account_id)
        elif new_account:
            target_account = ""
        else:
            # Claude 令牌不透明、无法按服务方账号去重；旧接口必须就地刷新主账号。
            target_account = self.primary_account_id() or ""
        legacy = not account_id and not new_account and self._home is None
        if self._home is not None and not account_id:
            existing = self._latest_pending()
            if existing is not None:
                return existing
        # 同一槽/旧接口已有进行中的登录：直接复用；新开账号每次独立。
        if legacy:
            existing = self._latest_pending(legacy_only=True)
            if existing is not None:
                return existing
        elif target_account:
            existing = self._latest_pending(target_account)
            if existing is not None:
                return existing

        # 登录一律先落在新的暂存槽（新 UUID）；成功后按令牌是否重复决定就地更新还是归档。
        staging_id = str(uuid.uuid4())
        cli_config = self._login_cli_config_dir(staging_id)
        _secure_dir(cli_config, create=True)

        process, master_fd, using_pty = self._spawn(binary, staging_id)
        session = _LoginSession(
            login_id=uuid.uuid4().hex[:12],
            process=process,
            account_id=staging_id,
            target_account_id=target_account,
            legacy=legacy,
            master_fd=master_fd,
            using_pty=using_pty,
        )
        self._logins[session.login_id] = session
        logger.info(
            "claude 订阅登录开始 login=%s staging=%s target=%s home=%s pid=%s pty=%s",
            session.login_id,
            staging_id,
            target_account or "-",
            self.account_home(staging_id),
            getattr(process, "pid", None),
            using_pty,
        )
        session.pump = asyncio.create_task(self._pump(session))
        session.watchdog = asyncio.create_task(self._enforce_deadline(session))
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(session.ready.wait(), timeout=_PROMPT_TIMEOUT_SECONDS)
        if session.status in _PENDING_STATUSES and not session.url and not session.message:
            session.message = "等待 Claude Code 输出授权链接…"
        return session.public()

    def _spawn(self, binary: str, staging_id: str) -> tuple[Any, int | None, bool]:
        """启动登录进程。优先 PTY（CLI 的交互式授权页需要 TTY），失败回退管道。"""
        env = self._login_env(staging_id)
        argv = (binary, "setup-token")
        cwd = str(self._login_cli_config_dir(staging_id))
        try:
            import pty
            import subprocess

            master_fd, slave_fd = pty.openpty()
            os.set_blocking(master_fd, False)
            process = subprocess.Popen(
                argv,
                stdin=slave_fd,
                stdout=slave_fd,
                stderr=slave_fd,
                env=env,
                cwd=cwd,
                start_new_session=True,
                close_fds=True,
            )
            os.close(slave_fd)
            return process, master_fd, True
        except (ImportError, OSError, ValueError) as exc:
            logger.warning("claude setup-token 无法创建 PTY，回退管道模式：%s", exc)
        try:
            import subprocess

            process = subprocess.Popen(
                argv,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                env=env,
                cwd=cwd,
                start_new_session=os.name != "nt",
                close_fds=True,
            )
            return process, None, False
        except OSError as exc:
            raise ConfigurationError(
                f"claude setup-token 进程启动失败：{exc}",
                details={"binary": binary},
            ) from exc

    def _login_env(self, staging_id: str) -> dict[str, str]:
        # 清掉所有 Anthropic / Claude Code 凭据变量：否则 CLI 会判定"已登录"而跳过
        # setup-token，或让父进程的密钥通道混进订阅登录。
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("ANTHROPIC_", "CLAUDE_CODE_"))
        }
        env.update(
            {
                "CLAUDE_CONFIG_DIR": str(self._login_cli_config_dir(staging_id)),
                "TERM": "dumb",
                "NO_COLOR": "1",
                "BROWSER": "/bin/false" if os.name != "nt" else "",
            }
        )
        return env

    def login_state(self, login_id: str) -> dict[str, Any] | None:
        session = self._logins.get((login_id or "").strip())
        if session is None:
            return None
        if session.status in _PENDING_STATUSES and session.process.poll() is not None:
            self._settle(session, session.process.returncode)
        return session.public()

    def _latest_pending(
        self,
        account_id: str | None = None,
        *,
        include_legacy: bool = False,
        legacy_only: bool = False,
    ) -> dict[str, Any] | None:
        pending = [
            item
            for item in self._logins.values()
            if item.status in _PENDING_STATUSES
            and (
                getattr(item, "legacy", False)
                if legacy_only
                else account_id is None
                or item.target_account_id == account_id
                or (include_legacy and getattr(item, "legacy", False))
            )
        ]
        if not pending:
            return None
        return max(pending, key=lambda item: item.created_at).public()

    def _session_account_id(self, session: _LoginSession) -> str:
        """给旧会话（未带 account_id）补一个账号槽，保证令牌写入隔离目录。"""
        account_id = getattr(session, "account_id", "")
        if not account_id:
            account_id = self.primary_account_id() or self._allocate_account_id()
            session.account_id = account_id
        return account_id

    async def submit_code(self, login_id: str, code: str) -> dict[str, Any]:
        """把用户在浏览器里拿到的 `code#state` 粘回 CLI 的授权提示。"""
        session = self._logins.get((login_id or "").strip())
        if session is None:
            raise NotFoundError(
                f"登录会话不存在或已过期：{login_id}", details={"login_id": login_id}
            )
        value = (code or "").strip()
        if not value:
            raise ValidationError("授权码不能为空")
        if session.status not in _PENDING_STATUSES:
            raise ValidationError("这次登录已经结束，请重新发起")
        if self._write_input(session, value + "\r") is False:
            raise ConfigurationError("登录进程已退出，无法提交授权码")
        session.code_submitted = True
        if session.status == "starting":
            session.status = "pending"
        session.message = "已提交授权码，等待 Claude 验证…"
        session.ready.set()
        logger.info("claude 订阅登录已提交授权码 login=%s", session.login_id)
        return session.public()

    def _write_input(self, session: _LoginSession, text: str) -> bool:
        process = session.process
        try:
            if session.master_fd is not None:
                os.write(session.master_fd, text.encode("utf-8"))
                return True
            stdin = getattr(process, "stdin", None)
            if stdin is None:
                return False
            stdin.write(text.encode("utf-8"))
            stdin.flush()
            return True
        except (OSError, ValueError):
            return False

    async def _pump(self, session: _LoginSession) -> None:
        process = session.process
        try:
            while True:
                if session.master_fd is not None:
                    chunk = self._read_pty(session.master_fd)
                    if chunk:
                        self._consume(session, chunk)
                else:
                    stream = getattr(process, "stdout", None)
                    if stream is not None:
                        line = await asyncio.to_thread(stream.readline)
                        if line:
                            self._consume(session, line.decode("utf-8", errors="replace"))
                returncode = process.poll()
                if returncode is not None:
                    # 退出前把 PTY 里剩余的输出读干净
                    if session.master_fd is not None:
                        while True:
                            chunk = self._read_pty(session.master_fd)
                            if not chunk:
                                break
                            self._consume(session, chunk)
                    self._settle(session, returncode)
                    return
                await asyncio.sleep(0.05)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - 读流出错也要给前端落终态
            logger.exception("claude 订阅登录输出读取失败 login=%s", session.login_id)
            if session.status in _PENDING_STATUSES:
                session.status = "failed"
                session.message = "登录进程异常退出"
        finally:
            session.ready.set()
            if session.watchdog is not None:
                session.watchdog.cancel()

    @staticmethod
    def _read_pty(master_fd: int) -> str:
        try:
            data = os.read(master_fd, 65536)
        except BlockingIOError:
            return ""
        except OSError:
            return ""
        return data.decode("utf-8", errors="replace") if data else ""

    def _consume(self, session: _LoginSession, chunk: str) -> None:
        if not chunk:
            return
        # 只保留最近一段输出用于解析；令牌在保存后立刻从可展示文本里抹掉。
        session.output = (session.output + chunk)[-8000:]
        if not session.url:
            url = parse_authorize_url(session.output)
            if url:
                session.url = url
                if session.status == "starting":
                    session.status = "pending"
                    session.message = ""
                session.ready.set()
        if not session.token_captured:
            token = parse_subscription_token(session.output)
            if token:
                try:
                    self._save_token(token, self._session_account_id(session))
                except (OSError, ValidationError) as exc:
                    session.status = "failed"
                    session.message = f"订阅令牌保存失败：{exc}"
                    session.output = _display_text(session.output, self._literals)
                    session.ready.set()
                    return
                session.token_captured = True
                try:
                    final_id, updated, message = self._finalize_login(session, token)
                except (OSError, ValidationError) as exc:
                    session.status = "failed"
                    session.message = f"订阅令牌保存失败：{exc}"
                    session.output = _display_text(session.output, self._literals)
                    self._discard_staging(session.account_id)
                    session.ready.set()
                    return
                session.final_account_id = final_id
                session.updated = updated
                session.status = "success"
                session.message = message
                # 重新登录成功：清掉被动 auth_expired 标记；没有 primary 时由它补上。
                if final_id:
                    self.clear_auth_expired(final_id)
                    self._ensure_primary_after_login(final_id)
                # 成功输出里可能还带着令牌：不要留在内存/日志的可见文本里。
                session.output = _display_text(session.output, self._literals)
                session.ready.set()
                logger.info(
                    "claude 订阅登录成功 login=%s account=%s updated=%s",
                    session.login_id,
                    final_id,
                    updated,
                )
                asyncio.create_task(self._stop_after_success(session))

    def _finalize_login(self, session: _LoginSession, token: str) -> tuple[str, bool, str]:
        """登录成功后的落点：同一令牌就地更新原槽，否则暂存槽归档为新槽。

        Claude 的 setup-token 是不透明字符串，读不出服务方账号 id；因此"同一账号"
        只能靠令牌完全一致来判断（常量时间比较）。显式指定原槽时无法校验服务方
        身份，按调用方意图就地更新该槽。
        """
        if self._home is not None:
            # 命名订阅档案：令牌落回档案目录，不进账号槽、不改主账号。
            value = (token or "").strip()
            if not value.startswith("sk-ant-") or len(value) < 24:
                raise ValidationError("Claude 返回的订阅令牌格式无法识别")
            _secure_dir(self.home, create=True)
            tmp = self.home / ".token.tmp"
            tmp.write_text(value + "\n", encoding="utf-8")
            secure_file(tmp)
            os.replace(tmp, self.home / "token")
            secure_file(self.home / "token")
            return "", True, ""
        staging_id = getattr(session, "account_id", "") or self._session_account_id(session)
        existing = self._slot_with_token(token, exclude=staging_id)
        if existing is not None:
            self._store_token(token, existing)
            self._write_meta(existing)
            return existing, True, ""
        target = getattr(session, "target_account_id", "")
        if target:
            self._store_token(token, target)
            self._write_meta(target)
            return target, True, ""
        # 新账号：令牌落到最终 UUID 槽；暂存目录保留到登录进程退出后再清理，
        # 避免 CLi 的 cwd / CLAUDE_CONFIG_DIR 在进程仍在运行时被移走。
        self._store_token(token, staging_id)
        self._write_meta(staging_id)
        return staging_id, False, ""

    def _slot_with_token(self, token: str, *, exclude: str = "") -> str | None:
        if not token:
            return None
        for account_id in self._account_ids():
            if account_id == exclude:
                continue
            try:
                raw = self._account_token_path(account_id).read_text(encoding="utf-8").strip()
            except OSError:
                continue
            if raw and hmac.compare_digest(raw, token):
                return account_id
        return None

    def _discard_staging(self, staging_id: str) -> None:
        with contextlib.suppress(OSError):
            shutil.rmtree(self._staging_home(staging_id))

    async def _stop_after_success(self, session: _LoginSession) -> None:
        """令牌已落盘，给 CLI 一点时间收尾后结束进程，避免登录进程常驻。"""
        try:
            await asyncio.sleep(1.0)
            if session.process.poll() is None:
                with contextlib.suppress(ProcessLookupError, OSError):
                    session.process.terminate()
                await asyncio.sleep(1.0)
            if session.process.poll() is None:
                with contextlib.suppress(ProcessLookupError, OSError):
                    session.process.kill()
        finally:
            # 登录进程已收尾，暂存槽（隐藏目录）可以删掉；令牌已落到最终 UUID 槽。
            self._discard_staging(session.account_id)

    def _settle(self, session: _LoginSession, returncode: int | None) -> None:
        if session.status not in _PENDING_STATUSES:
            return
        staging_id = self._session_account_id(session)
        staging_token = self._staging_token_path(staging_id)
        captured = ""
        if session.token_captured:
            with contextlib.suppress(OSError):
                captured = staging_token.read_text(encoding="utf-8").strip()
        if captured:
            try:
                final_id, updated, message = self._finalize_login(session, captured)
            except (OSError, ValidationError) as exc:
                session.status = "failed"
                detail = _redact(session.output, literals=self._literals)
                session.output = _display_text(session.output, self._literals)
                session.message = f"订阅令牌保存失败：{exc}" + (f"；{detail}" if detail else "")
                self._discard_staging(staging_id)
                return
            session.final_account_id = final_id
            session.updated = updated
            session.status = "success"
            session.message = message
            if final_id:
                self.clear_auth_expired(final_id)
                self._ensure_primary_after_login(final_id)
            self._discard_staging(staging_id)
            return
        # 有些 CLI 版本在退出前才打印令牌；再扫一遍完整输出。
        token = parse_subscription_token(session.output)
        if token:
            try:
                self._save_token(token, staging_id)
                session.token_captured = True
                final_id, updated, message = self._finalize_login(session, token)
                session.final_account_id = final_id
                session.updated = updated
                session.status = "success"
                session.message = message
                if final_id:
                    self.clear_auth_expired(final_id)
                    self._ensure_primary_after_login(final_id)
                session.output = _display_text(session.output, self._literals)
                logger.info(
                    "claude 订阅登录成功 login=%s account=%s updated=%s rc=%s",
                    session.login_id,
                    final_id,
                    updated,
                    returncode,
                )
                self._discard_staging(staging_id)
                return
            except (OSError, ValidationError) as exc:
                session.status = "failed"
                detail = _redact(session.output, literals=self._literals)
                session.output = _display_text(session.output, self._literals)
                session.message = f"订阅令牌保存失败：{exc}" + (f"；{detail}" if detail else "")
                self._discard_staging(staging_id)
                return
        self._discard_staging(staging_id)
        session.status = "failed"
        literals = self._literals
        session.message = _redact(session.output, literals=literals) or (
            f"claude setup-token 退出码 {returncode}"
        )
        logger.warning(
            "claude 订阅登录失败 login=%s rc=%s tail=%s",
            session.login_id,
            returncode,
            _redact(session.output, literals=literals),
        )

    async def _enforce_deadline(self, session: _LoginSession) -> None:
        with contextlib.suppress(asyncio.CancelledError):
            await asyncio.sleep(_LOGIN_MAX_SECONDS)
            if session.status not in _PENDING_STATUSES:
                return
            logger.warning("claude 订阅登录超时 login=%s", session.login_id)
            session.message = "登录超时（20 分钟），请重新发起"
            with contextlib.suppress(ProcessLookupError, OSError):
                session.process.terminate()
            with contextlib.suppress(asyncio.TimeoutError, ProcessLookupError, OSError):
                await asyncio.wait_for(asyncio.to_thread(session.process.wait), timeout=5)
            with contextlib.suppress(ProcessLookupError, OSError):
                session.process.kill()
            self._settle(session, -1)

    def _reap(self) -> None:
        now = time.monotonic()
        for login_id, session in list(self._logins.items()):
            finished = session.status not in _PENDING_STATUSES
            if finished and now - session.created_at > _LOGIN_KEEP_SECONDS:
                self._logins.pop(login_id, None)

    def _cancel_logins(
        self,
        account_id: str | None = None,
        *,
        include_legacy: bool = False,
        legacy_only: bool = False,
    ) -> None:
        for session in list(self._logins.values()):
            if session.status not in _PENDING_STATUSES:
                continue
            if legacy_only:
                if not getattr(session, "legacy", False):
                    continue
            elif (
                account_id is not None
                and session.target_account_id != account_id
                and not (include_legacy and getattr(session, "legacy", False))
            ):
                continue
            session.status = "cancelled"
            session.message = "已退出登录"
            with contextlib.suppress(ProcessLookupError, OSError, AttributeError):
                session.process.terminate()
            if session.master_fd is not None:
                with contextlib.suppress(OSError):
                    os.close(session.master_fd)
                session.master_fd = None
            self._discard_staging(session.account_id)

    # --- 退出 ---

    async def logout(self, account_id: str | None = None) -> dict[str, Any]:
        """删除指定账号（默认主账号）的订阅令牌，只终止该账号进行中的登录。"""
        self._ensure_migrated()
        if self._home is not None and not account_id:
            # 命名订阅档案：取消进行中登录，只删自己目录的令牌。
            self._cancel_logins()
            removed = False
            token_path = self.home / "token"
            try:
                if token_path.exists():
                    token_path.unlink()
                    removed = True
            except OSError as exc:
                raise ConfigurationError(
                    "删除 Claude 订阅登录态失败", details={"path": str(token_path)}
                ) from exc
            return {"removed": removed, "status": self.status()}
        wanted = _safe_account_id(account_id) if account_id else self.primary_account_id()
        if wanted is None:
            self._cancel_logins(legacy_only=True)
            return {"removed": False, "status": self.status()}
        self._cancel_logins(wanted, include_legacy=not account_id)
        was_primary = self.primary_account_id() == wanted
        removed = False
        token_path = self._account_token_path(wanted)
        try:
            if token_path.exists():
                token_path.unlink()
                removed = True
        except OSError as exc:
            raise ConfigurationError(
                "删除 Claude 订阅登录态失败", details={"path": str(token_path)}
            ) from exc
        # 账号目录（登录配置、元数据、被动标记）随退出一起删除。
        with contextlib.suppress(OSError):
            shutil.rmtree(self.account_home(wanted))
        body: dict[str, Any] = {"removed": removed, "status": self.status(wanted)}
        if was_primary:
            promoted = self._promote_after_logout(wanted)
            body["primary_changed"] = {
                "from": wanted,
                "to": promoted,
                "message": (
                    f"已将账号 {promoted} 设为主账号"
                    if promoted
                    else "已没有其他订阅账号，主账号标记已清除"
                ),
            }
        logger.info("claude 订阅已退出 account=%s removed=%s path=%s", wanted, removed, token_path)
        return body


def _valid_account_id(value: str) -> bool:
    """槽 id 只接受 UUID 形态：既满足产品契约，也天然挡住路径穿越。"""
    text = str(value or "").strip()
    if not text or text in {".", ".."} or "/" in text or "\\" in text:
        return False
    try:
        parsed = uuid.UUID(text)
    except ValueError:
        return False
    return text.lower() == str(parsed)


def _safe_account_id(value: str) -> str:
    text = str(value or "").strip()
    if not _valid_account_id(text):
        raise ValidationError(
            f"非法的账号 id：{value!r}",
            details={"field": "account_id", "value": str(value)},
        )
    return text.lower()


def _secure_dir(path: Path, *, create: bool = False) -> None:
    """创建（可选）并把目录权限收紧到 0700；失败由调用方按需处理。"""
    if create:
        path.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(path, 0o700)


_MARKER_LOCKS: dict[str, threading.Lock] = {}
_MARKER_LOCKS_GUARD = threading.Lock()


def _marker_lock(path: Path) -> threading.Lock:
    """同一标记文件的进程内串行锁（跨进程靠 os.replace 重试兜底）。"""
    key = os.path.normcase(os.path.abspath(path))
    with _MARKER_LOCKS_GUARD:
        return _MARKER_LOCKS.setdefault(key, threading.Lock())


def _write_private_marker(path: Path, content: str) -> bool:
    """原子写入 0600 的账号标记文件；失败返回 False（调用方决定是否只记 warning）。

    tmp 名带 uuid 唯一后缀：并发写同一标记时互不踩踏，失败只清理自己的 tmp。
    Windows 上并发 os.replace 同一目标会抛 PermissionError（WinError 5/32，
    目标正被另一写者替换 / icacls 收紧权限），故同进程先串行、跨进程对
    replace 做退避重试（上限约 5 秒），而不是直接报失败。
    """
    tmp = path.parent / f".{path.name}.{uuid.uuid4().hex}.tmp"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(content, encoding="utf-8")
        secure_file(tmp)
        with _marker_lock(path):
            delay = 0.005
            deadline = time.monotonic() + 5.0
            while True:
                try:
                    os.replace(tmp, path)
                    break
                except PermissionError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(delay)
                    delay = min(delay * 2, 0.1)
            secure_file(path)
        return True
    except OSError:
        with contextlib.suppress(OSError):
            tmp.unlink()
        return False


def claude_account_env_with_account(
    settings: Settings, *, home: Path | None = None
) -> tuple[dict[str, str], str | None]:
    """Run 注入 + 本次实际注入的账号槽 id（无令牌 / 显式档案时 id 为 None）。

    这是 Claude Code 官方支持的无头/无人值守订阅通道。令牌只进子进程环境，
    不写 run 配置、不进日志。调用方用返回的 id 做 auth_expired 标记，不要在
    注入后二次读 primary——期间主账号可能已被切换，标记会落到错误账号上。

    - 显式 `home`（命名订阅档案）：只读该档案，不读 / 不迁移全局账号槽，
      也不 touch 全局 primary 的 last_used；
    - 默认路径：primary 只读一次，(account_id, token) 取同一快照，
      touch 的也是同一 id。无账号槽时退回旧单账号目录（迁移失败兜底）。
    """
    if home is not None:
        token = ClaudeAccountService(settings, home=home).token()
        if not token:
            return {}, None
        return {"CLAUDE_CODE_OAUTH_TOKEN": token}, None
    service = ClaudeAccountService(settings)
    account_id = service.primary_account_id()
    if account_id:
        token = service.token(account_id)
    else:
        token = service._read_token_path(service.home / "token")  # noqa: SLF001
    if not token:
        return {}, None
    if account_id:
        # Run 注入主账号即记录「最近使用」：删掉 primary 时按它挑下一个主账号。
        service.touch_last_used(account_id)
    return {"CLAUDE_CODE_OAUTH_TOKEN": token}, account_id


def claude_account_env(settings: Settings, *, home: Path | None = None) -> dict[str, str]:
    """Run 注入环境变量（兼容入口；需要账号 id 的调用方用 `_with_account` 版）。"""
    env, _account_id = claude_account_env_with_account(settings, home=home)
    return env


__all__ = [
    "ClaudeAccountService",
    "claude_account_env",
    "claude_account_env_with_account",
    "claude_account_home",
    "claude_accounts_root",
    "parse_authorize_url",
    "parse_subscription_token",
    "primary_claude_account_home",
    "primary_claude_account_id",
    "strip_terminal_escapes",
]
