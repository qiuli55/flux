"""ChatGPT 账号（Codex 订阅通道）的登录态管理。

背景：Flux 每次 codex Run 都用隔离的 `CODEX_HOME`（`<FLUX_DSH_HOME>/runs/<run_id>/codex-home`），
里面只有 Flux 生成的 config.toml。隔离目录没有 `auth.json`，codex 在 Run 里就判定「未登录」，
ChatGPT 订阅额度因此用不上。本模块把账号登录态收在 Flux 自己的账号目录
（默认 `~/.flux/codex-account`），Run 时只复制 `auth.json` 过去，不碰用户的全局 `~/.codex`。

登录走官方 `codex login --device-auth`（设备码授权），Flux 只解析它打印的授权链接与设备码，
不在本地保存任何 token 副本；`status()` 也只从 id_token 里读展示字段（邮箱 / 套餐 / 过期时间），
绝不下发 access / refresh / id token 本身。
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from flux.config import Settings
from flux.core.agent_runtime.platforms import executable_argv, popen_kwargs, secure_file
from flux.core.billing.plans import PLAN_CODEX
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
#: 槽内元数据（0600，仅非密钥字段）：provider_account_id / created_at。
_META_FILE = "meta.json"
#: 登录暂存目录前缀：完成前不进入账号列表，成功后按 UUID 归档。
_STAGING_PREFIX = ".staging-"

#: 设备码形如 XXXX-XXXXX（OpenAI 设备授权页的格式）
_DEVICE_CODE_RE = re.compile(r"\b([A-Z0-9]{4,8}-[A-Z0-9]{4,8})\b")
_URL_RE = re.compile(r"https://[^\s\"'<>]+")
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")

#: 登录进程最多等这么久才拿到授权链接/设备码（网络正常时应在秒级返回）
_PROMPT_TIMEOUT_SECONDS = 25.0
#: 一次设备码登录的最长寿命：OpenAI 侧 15 分钟过期，这里留余量兜底
_LOGIN_MAX_SECONDS = 20 * 60.0
#: 已结束的登录会话在内存里保留多久（够前端轮询到终态即可）
_LOGIN_KEEP_SECONDS = 10 * 60.0
#: auth.json 上限：正常只有几 KB，防止异常文件被整段读进内存
_MAX_AUTH_BYTES = 1 << 20

_PENDING_STATUSES = ("starting", "pending")
_AUTH_REFRESH_LOCK = threading.Lock()


def codex_account_home(settings: Settings) -> Path:
    """旧版单账号登录态目录（`FLUX_CODEX_ACCOUNT_HOME`）。

    新代码优先使用 `codex_accounts_root` 下的按账号隔离目录；本函数保留为
    旧登录态的迁移来源，并在没有账号时作为旧接口的兜底路径。
    """
    raw = (settings.codex_account_home or "").strip()
    if raw:
        return Path(raw).expanduser()
    return Path.home() / ".flux" / "codex-account"


def codex_accounts_root(settings: Settings) -> Path:
    """多账号根目录：`~/.flux/codex-accounts/<account_id>/`。"""
    return settings.codex_accounts_root_path


def primary_codex_account_id(settings: Settings) -> str | None:
    """旧接口 / Run 注入使用的「主账号」槽 UUID；没有账号返回 None。"""
    service = CodexAccountService(settings)
    service._ensure_migrated()  # noqa: SLF001 - 模块级 helper 与实例共用同一迁移逻辑
    return service.primary_account_id()


def primary_codex_account_snapshot(settings: Settings) -> tuple[str | None, Path]:
    """主账号 (account_id, home) 一次快照：primary 只读一次，两者必然同槽。

    Run 注入用它：先读 home 复制 auth、再读 id 做 last_used / auth_expired 标记
    的两次读法之间主账号可能被切换，标记会落到错误账号上。无账号时 id 为
    None、home 退回旧单账号目录（迁移失败兜底，与旧接口一致）。
    """
    service = CodexAccountService(settings)
    account_id = service.primary_account_id()
    home = service.account_home(account_id) if account_id else codex_account_home(settings)
    return account_id, home


def primary_codex_account_home(settings: Settings) -> Path:
    """旧接口 / Run 注入使用的「主账号」目录；没有账号时退回旧单账号目录。"""
    service = CodexAccountService(settings)
    service._ensure_migrated()  # noqa: SLF001 - 模块级 helper 与实例共用同一迁移逻辑
    account_id = service.primary_account_id()
    return service.account_home(account_id) if account_id else codex_account_home(settings)


def parse_device_auth_output(text: str) -> tuple[str, str]:
    """从 `codex login --device-auth` 的输出里取 (授权链接, 设备码)；取不到返回空串。

    codex 报错时也会打印 `https://auth.openai.com/api/accounts/deviceauth/...` 这类接口地址，
    所以优先取带 device 的授权页，避免把用户导到 API 端点。
    """
    body = text or ""
    candidates: list[str] = []
    for match in _URL_RE.finditer(body):
        candidate = match.group(0).rstrip(".,;:)]}>")
        if "openai.com" in candidate or "chatgpt.com" in candidate:
            candidates.append(candidate)
    url = next((item for item in candidates if "/codex/device" in item), "")
    if not url:
        url = next((item for item in candidates if item.rstrip("/").endswith("/device")), "")
    if not url and candidates:
        url = candidates[0]
    code_match = _DEVICE_CODE_RE.search(body)
    return url, code_match.group(1) if code_match else ""


def decode_jwt_claims(token: str) -> dict[str, Any]:
    """读 JWT 的 payload（**不验签**）：只用于展示邮箱 / 套餐 / 过期时间。"""
    parts = (token or "").split(".")
    if len(parts) < 2:
        return {}
    payload = parts[1]
    padding = "=" * (-len(payload) % 4)
    try:
        raw = base64.urlsafe_b64decode(payload + padding)
        claims = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {}
    return claims if isinstance(claims, dict) else {}


def codex_proxy_env(settings: Settings) -> dict[str, str]:
    """代理环境变量；未配置返回空字典（继承 Flux 进程环境）。"""
    proxy = (settings.codex_proxy or "").strip()
    if not proxy:
        return {}
    return {
        "HTTP_PROXY": proxy,
        "HTTPS_PROXY": proxy,
        "ALL_PROXY": proxy,
        "http_proxy": proxy,
        "https_proxy": proxy,
        "all_proxy": proxy,
    }


def sync_account_auth(source_home: Path | str, target_home: Path | str) -> bool:
    """把账号目录的 `auth.json` 以 0600 原子复制进目标 CODEX_HOME。

    源不存在时返回 False（调用方据此决定是否回退或报错），不创建空文件。
    """
    source = Path(source_home).expanduser() / "auth.json"
    if not source.is_file():
        return False
    try:
        data = source.read_bytes()
    except OSError:
        logger.warning("codex 账号登录态读取失败 path=%s", source)
        return False
    destination_home = Path(target_home).expanduser()
    destination = destination_home / "auth.json"
    tmp = None
    try:
        destination_home.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=destination_home, prefix=".auth-", delete=False) as fp:
            tmp = Path(fp.name)
            fp.write(data)
        secure_file(tmp)
        os.replace(tmp, destination)
        secure_file(destination)
    except OSError:
        logger.warning("codex 账号登录态注入失败 target=%s", destination_home)
        if tmp is not None:
            with contextlib.suppress(OSError):
                tmp.unlink()
        return False
    return True


def save_refreshed_account_auth(run_home: str, account_home: Path, revision: int) -> None:
    """把 CLI 刷新的副本写回来源，跳过已重登、已退出或并发更新的账号。"""
    original = account_home / "auth.json"
    updated = Path(run_home) / "auth.json"
    with _AUTH_REFRESH_LOCK, contextlib.suppress(OSError, ValueError, TypeError, KeyError):
        if original.stat().st_mtime_ns != revision:
            return
        before = original.read_bytes()
        after = updated.read_bytes()
        if before == after or len(after) > _MAX_AUTH_BYTES:
            return
        old_tokens = json.loads(before)["tokens"]
        new_tokens = json.loads(after)["tokens"]
        old_id = old_tokens.get("account_id")
        if (
            not old_id
            or new_tokens.get("account_id") != old_id
            or not new_tokens.get("refresh_token")
        ):
            return
        if original.stat().st_mtime_ns == revision:
            sync_account_auth(updated.parent, account_home)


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
    #: 是否就地更新了已有槽（同一服务方账号再次登录 / 显式指定原槽）。
    updated: bool = False
    #: 旧接口（未指定槽、非新建）发起：成功前未绑定，复用/状态/退出按此识别。
    legacy: bool = False
    created_at: float = field(default_factory=time.monotonic)
    status: str = "starting"
    url: str = ""
    code: str = ""
    message: str = ""
    output: str = ""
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
            "code": self.code,
            "message": self.message,
            "expires_in": max(0, int(_LOGIN_MAX_SECONDS - (time.monotonic() - self.created_at))),
        }


class CodexAccountService:
    """账号登录态、设备码登录与退出。登录会话只存内存，进程重启即失效。"""

    def __init__(self, settings: Settings, *, home: Path | None = None) -> None:
        self._settings = settings
        self._home = home
        self._logins: dict[str, _LoginSession] = {}
        #: 计费服务（容器装配后注入）：登录成功立刻补一次 Codex 额度快照
        self._billing: Any = None
        self._billing_jobs: set[asyncio.Task[None]] = set()

    def set_billing(self, billing: Any) -> None:
        """注入计费服务；避免 codex_account ↔ billing.sources 的循环导入，用 Any。"""
        self._billing = billing

    def _schedule_billing_snapshot(self) -> None:
        """登录成功后异步采集一次 ChatGPT 额度，失败不影响登录结果。"""
        billing = self._billing
        if billing is None:
            return

        async def snapshot() -> None:
            try:
                await billing.refresh(PLAN_CODEX)
            except Exception:  # noqa: BLE001 - 采集失败不改变登录态
                logger.warning("登录后采集 Codex 额度失败", exc_info=True)

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:  # 没有运行中的事件循环（同步调用场景）时跳过
            logger.warning("没有事件循环，跳过登录后的 Codex 额度采集")
            return
        task = loop.create_task(snapshot())
        self._billing_jobs.add(task)
        task.add_done_callback(self._billing_jobs.discard)

    # --- 路径 ---

    @property
    def home(self) -> Path:
        """显式账号目录；未指定时退回旧版单账号目录。"""
        return self._home or codex_account_home(self._settings)

    @property
    def accounts_root(self) -> Path:
        """按账号隔离的根目录。"""
        return codex_accounts_root(self._settings)

    def account_home(self, account_id: str) -> Path:
        """某个账号的隔离目录（`<root>/<account_id>/`）。"""
        return self.accounts_root / _safe_account_id(account_id)

    @property
    def auth_path(self) -> Path:
        """主账号的 auth.json；没有账号时退回旧目录，兼容旧调用方。"""
        if self._home is not None:
            return self.home / "auth.json"
        account_id = self.primary_account_id()
        return self._account_auth_path(account_id) if account_id else self.home / "auth.json"

    def _account_auth_path(self, account_id: str) -> Path:
        return self.account_home(account_id) / "auth.json"

    def binary_path(self) -> str:
        """codex 可执行文件：`FLUX_CODEX_CLI_BINARY` 覆盖优先，否则查 PATH。"""
        override = (os.environ.get("FLUX_CODEX_CLI_BINARY") or "").strip()
        if override:
            return override
        return shutil.which("codex") or "codex"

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

    def _write_meta(self, account_id: str, *, provider_account_id: str = "") -> None:
        """写槽内元数据（0600，仅服务方账号 id 与创建时间，不含任何凭据）。"""
        home = self.account_home(account_id)
        home.mkdir(parents=True, exist_ok=True)
        existing = self._read_meta(account_id)
        payload = {
            "provider_account_id": (provider_account_id or "").strip() or None,
            "created_at": existing.get("created_at") or datetime.now(timezone.utc).isoformat(),
        }
        if not _write_private_marker(home / _META_FILE, json.dumps(payload, ensure_ascii=False)):
            logger.warning("codex 账号元数据写入失败 account=%s", account_id)

    def _ensure_migrated(self) -> None:
        """把旧单账号登录态迁移成第一个隔离账号（可重复执行，已迁移则不再覆盖）。

        第一轮曾用服务方账号 id 当槽名；本轮起槽 id 固定为 UUID，服务方 id 只进
        `meta.json`。旧单目录迁移同样生成一个新的 UUID，绝不用 auth 里的 id 命名目录。
        """
        if self._home is not None:
            # 显式目录 = 命名订阅档案（key_vault profiles/<id>），登录态就地存放，
            # 绝不能当旧单账号迁移进账号槽，否则档案与主账号串号。
            return
        legacy_auth = self.home / "auth.json"
        if not legacy_auth.is_file() or self._account_ids():
            return
        auth = _load_json_dict(legacy_auth)
        account_id = str(uuid.uuid4())
        target = self.account_home(account_id)
        try:
            _secure_dir(self.accounts_root)
            _secure_dir(target, create=True)
            shutil.move(str(legacy_auth), str(target / "auth.json"))
            secure_file(target / "auth.json")
        except OSError:
            logger.warning("codex 账号登录态迁移失败 legacy=%s target=%s", legacy_auth, target)
            with contextlib.suppress(OSError):
                if target.is_dir() and not any(target.iterdir()):
                    target.rmdir()
            return
        self._write_meta(account_id, provider_account_id=_derive_provider_account_id(auth))
        logger.info("codex 账号登录态已迁移 account=%s home=%s", account_id, target)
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
            logger.warning("codex 主账号标记写入失败 account=%s", account_id)
            return False
        return True

    def _clear_primary_marker(self) -> None:
        with contextlib.suppress(OSError):
            self.primary_marker_path.unlink()

    def _login_rank(self, account_id: str) -> tuple[int, float, str]:
        """最近登录：auth.json mtime 最新，同 mtime 取 id 字典序最大。"""
        auth = self._account_auth_path(account_id)
        try:
            mtime = auth.stat().st_mtime
            has_auth = auth.is_file()
        except OSError:
            mtime, has_auth = 0.0, False
        return (1 if has_auth else 0, mtime, account_id)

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
        return self._account_auth_path(account_id).is_file()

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
            logger.warning("codex auth_expired 标记写入失败 account=%s", wanted)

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
            logger.warning("codex last_used 标记写入失败 account=%s", wanted)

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
        logger.info("codex 主账号已切换 account=%s", wanted)
        return wanted

    def primary_account_id(self) -> str | None:
        """显式 primary 标记指向的账号；没有标记时按最近登录初始化一次并落盘。

        旧实现按 auth.json mtime 推导，账号目录一变（重新登录 / touch）就会漂移；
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
        """列出全部账号槽（含未登录 / 授权失效），旧接口按 primary 取值。"""
        self._ensure_migrated()
        primary = self.primary_account_id()
        return [
            {**self.status(account_id), "primary": account_id == primary}
            for account_id in self._account_ids()
        ]

    # --- 状态 ---

    def status(self, account_id: str | None = None) -> dict[str, Any]:
        """账号状态；不传 account_id 时读取主账号（旧接口语义）。

        显式目录（命名订阅档案）不走账号槽：直接读该目录的 auth.json。
        """
        self._ensure_migrated()
        explicit = self._home is not None and not account_id
        wanted = (
            None
            if explicit
            else (_safe_account_id(account_id) if account_id else self.primary_account_id())
        )
        binary = self.binary_path()
        payload: dict[str, Any] = {
            "logged_in": False,
            "auth_mode": None,
            "email": None,
            "plan": None,
            "account_id": wanted,
            "provider_account_id": None,
            #: 仅展示字段：不参与 auth_expired 判断（后者只看被动标记）。
            "expires_at": None,
            #: Run 收到鉴权错误后被动标记；重新登录成功清除（不做主动探测）。
            "auth_expired": False,
            "home": str(self.account_home(wanted) if wanted else self.home),
            "binary": binary,
            "binary_found": shutil.which(binary) is not None,
            "pending_login": self._latest_pending(
                wanted,
                include_legacy=not account_id,
                legacy_only=not account_id and wanted is None and not explicit,
            ),
        }
        if wanted is None and not explicit:
            return payload
        auth = (
            self._read_auth_path(self.home / "auth.json") if explicit else self._read_auth(wanted)
        )  # type: ignore[arg-type]
        if auth is None:
            return payload
        tokens = auth.get("tokens")
        tokens = tokens if isinstance(tokens, dict) else {}
        id_token = str(tokens.get("id_token") or "")
        claims = decode_jwt_claims(id_token)
        auth_claims = claims.get("https://api.openai.com/auth")
        auth_claims = auth_claims if isinstance(auth_claims, dict) else {}
        profile = claims.get("https://api.openai.com/profile")
        profile = profile if isinstance(profile, dict) else {}
        email = str(profile.get("email") or claims.get("email") or "").strip()
        api_key = str(auth.get("OPENAI_API_KEY") or "").strip()
        expires_at = _iso_or_none(claims.get("exp"))
        meta = self._read_meta(wanted) if wanted else {}
        provider_account_id = str(
            meta.get("provider_account_id") or ""
        ).strip() or _derive_provider_account_id(auth)
        payload.update(
            {
                "logged_in": True,
                "auth_mode": "chatgpt" if id_token else ("api_key" if api_key else "unknown"),
                "email": email or None,
                "plan": str(auth_claims.get("chatgpt_plan_type") or "").strip() or None,
                "provider_account_id": provider_account_id or None,
                # expires_at 只用于界面展示；过期与否不再由 id_token.exp 推导。
                "expires_at": expires_at,
                # 只认 Run 鉴权失败后的被动标记（重新登录成功即清除）。
                "auth_expired": bool(wanted and self.is_auth_expired(wanted)),
            }
        )
        return payload

    def _read_auth(self, account_id: str) -> dict[str, Any] | None:
        return self._read_auth_path(self._account_auth_path(account_id))

    def _read_auth_path(self, path: Path) -> dict[str, Any] | None:
        try:
            if not path.is_file() or path.stat().st_size > _MAX_AUTH_BYTES:
                return None
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            logger.warning("codex 账号登录态不可读 path=%s", path)
            return None
        return data if isinstance(data, dict) else None

    # --- 登录 ---

    async def start_login(
        self, account_id: str | None = None, *, new_account: bool = False
    ) -> dict[str, Any]:
        """启动设备码登录：等到授权链接与设备码出现，或进程提前退出。

        - `account_id` 指定账号槽（重新登录已有账号）；
        - `new_account=True` 新建一个账号槽（多账号入口）；
        - 都不传时沿用旧接口语义：不预先绑定主账号，成功后按服务方账号去重。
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
                "没有找到 codex 命令行，无法登录 ChatGPT 账号",
                details={
                    "binary": binary,
                    "hint": "安装 @openai/codex 或设置 FLUX_CODEX_CLI_BINARY",
                },
            )
        self._ensure_migrated()
        if account_id:
            target_account = _safe_account_id(account_id)
        elif new_account:
            target_account = ""
        else:
            target_account = ""
        legacy = not account_id and not new_account and self._home is None
        if self._home is not None and not account_id:
            existing = self._latest_pending()
            if existing is not None:
                return existing
        if legacy:
            existing = self._latest_pending(legacy_only=True)
            if existing is not None:
                return existing
        elif target_account:
            existing = self._latest_pending(target_account)
            if existing is not None:
                return existing

        staging_id = str(uuid.uuid4())
        home = self._staging_home(staging_id)
        try:
            _secure_dir(home, create=True)
            storage = ("-c", 'cli_auth_credentials_store="file"') if self._home else ()
            process = await asyncio.create_subprocess_exec(
                *executable_argv((binary, *storage, "login", "--device-auth")),
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
                env=self._login_env(staging_id),
                cwd=str(home),
                **popen_kwargs(),
            )
        except OSError as exc:
            raise ConfigurationError(
                f"codex 登录进程启动失败：{exc}", details={"binary": binary}
            ) from exc

        session = _LoginSession(
            login_id=uuid.uuid4().hex[:12],
            process=process,
            account_id=staging_id,
            target_account_id=target_account,
            legacy=legacy,
        )
        self._logins[session.login_id] = session
        logger.info(
            "codex 账号登录开始 login=%s staging=%s target=%s home=%s pid=%s",
            session.login_id,
            staging_id,
            target_account or "-",
            home,
            getattr(process, "pid", None),
        )
        session.pump = asyncio.create_task(self._pump(session))
        session.watchdog = asyncio.create_task(self._enforce_deadline(session))
        with contextlib.suppress(asyncio.TimeoutError):
            await asyncio.wait_for(session.ready.wait(), timeout=_PROMPT_TIMEOUT_SECONDS)
        if session.status in _PENDING_STATUSES and not session.message:
            session.message = "等待 codex 输出授权信息…"
        return session.public()

    async def available_models(self) -> list[str]:
        from flux.core.agent_runtime.runtimes.codex_server import CodexAppServerSession

        home = self.home if self._home is not None else primary_codex_account_home(self._settings)
        env = {**os.environ, "CODEX_HOME": str(home), "TERM": "dumb", "NO_COLOR": "1"}
        env.pop("OPENAI_API_KEY", None)
        env.pop("OPENAI_BASE_URL", None)
        env.update(codex_proxy_env(self._settings))
        argv = executable_argv(
            (
                self.binary_path(),
                "-c",
                'cli_auth_credentials_store="file"',
                "app-server",
                "--listen",
                "stdio://",
            )
        )
        process = subprocess.Popen(
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            env=env,
            cwd=home,
            **popen_kwargs(),
        )
        try:
            return await asyncio.wait_for(
                CodexAppServerSession(SimpleNamespace(popen=process)).list_models(),
                timeout=10,
            )
        finally:
            with contextlib.suppress(ProcessLookupError, OSError):
                process.terminate()
            try:
                await asyncio.to_thread(process.wait, 2)
            except subprocess.TimeoutExpired:
                process.kill()
                await asyncio.to_thread(process.wait)

    def login_state(self, login_id: str) -> dict[str, Any] | None:
        session = self._logins.get((login_id or "").strip())
        if session is None:
            return None
        # 进程已退出但 pump 还没收尾：以 auth.json 的存在为准补一次终态
        if session.status in _PENDING_STATUSES and session.process.returncode is not None:
            self._settle(session, session.process.returncode)
        return session.public()

    def _allocate_account_id(self) -> str:
        """分配一个账号槽 id：固定 UUID，生成后永不改名。"""
        return str(uuid.uuid4())

    def _latest_pending(
        self,
        account_id: str | None = None,
        *,
        include_legacy: bool = False,
        legacy_only: bool = False,
    ) -> dict[str, Any] | None:
        pending = [
            session
            for session in self._logins.values()
            if session.status in _PENDING_STATUSES
            and (
                getattr(session, "legacy", False)
                if legacy_only
                else account_id is None
                or session.target_account_id == account_id
                or (include_legacy and getattr(session, "legacy", False))
            )
        ]
        if not pending:
            return None
        return max(pending, key=lambda item: item.created_at).public()

    def _login_env(self, account_id: str) -> dict[str, str]:
        env = {
            **os.environ,
            "CODEX_HOME": str(self._staging_home(account_id)),
            "TERM": "dumb",
            "NO_COLOR": "1",
        }
        if self._home is not None:
            for name in ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL"):
                env.pop(name, None)
        # 设备码流程不需要本地浏览器；禁掉防止 CLI 调起桌面浏览器
        env.setdefault("BROWSER", "/bin/false")
        env.update(codex_proxy_env(self._settings))
        return env

    async def _pump(self, session: _LoginSession) -> None:
        """读登录进程输出、解析授权信息，并在进程退出后落终态。"""
        process = session.process
        try:
            stream = process.stdout
            while stream is not None:
                raw = await stream.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", errors="replace")
                session.output = (session.output + _ANSI_RE.sub("", line))[-4000:]
                url, code = parse_device_auth_output(session.output)
                if url:
                    session.url = url
                if code:
                    session.code = code
                if session.url and session.code and session.status == "starting":
                    session.status = "pending"
                    session.message = ""
                    session.ready.set()
            returncode = await process.wait()
            self._settle(session, returncode)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - 读流出错也要给会话落终态，不能让前端一直轮询
            logger.exception("codex 账号登录输出读取失败 login=%s", session.login_id)
            session.status = "failed"
            session.message = "登录进程异常退出"
        finally:
            if not session.ready.is_set():
                session.ready.set()
            if session.watchdog is not None:
                session.watchdog.cancel()

    def _settle(self, session: _LoginSession, returncode: int | None) -> None:
        if session.status not in _PENDING_STATUSES:
            return
        if not getattr(session, "account_id", ""):
            # 兼容旧会话（未带账号槽）：登录态已在主账号目录 / 旧单账号目录里，
            # 直接按成功收尾；不再新建空槽。
            existing = self.primary_account_id()
            if existing and self._account_auth_path(existing).is_file():
                session.account_id = existing
                session.final_account_id = existing
                session.status = "success"
                session.message = ""
                self.clear_auth_expired(existing)
                self._ensure_primary_after_login(existing)
                self._schedule_billing_snapshot()
                return
        staging_id = getattr(session, "account_id", "") or self._allocate_account_id()
        session.account_id = staging_id
        staging_auth = self._staging_home(staging_id) / "auth.json"
        if self._home is not None and returncode == 0 and staging_auth.is_file():
            # 命名订阅档案：登录态落回档案目录，不进账号槽、不改主账号。
            try:
                _secure_dir(self.home, create=True)
                shutil.move(str(staging_auth), str(self.home / "auth.json"))
                secure_file(self.home / "auth.json")
            except OSError:
                logger.warning("codex 档案登录态落盘失败 home=%s", self.home)
                session.status = "failed"
                session.message = "登录态保存失败"
                self._discard_staging(staging_id)
                return
            self._discard_staging(staging_id)
            session.status = "success"
            session.message = ""
            return
        if returncode == 0 and staging_auth.is_file():
            auth = _load_json_dict(staging_auth)
            try:
                final_id, updated, message = self._finalize_login(
                    session, staging_id, _derive_provider_account_id(auth)
                )
            except (OSError, ValidationError) as exc:
                session.status = "failed"
                session.message = f"登录态保存失败：{exc}"
                self._discard_staging(staging_id)
                logger.warning("codex 账号登录态保存失败 login=%s", session.login_id)
                return
            session.final_account_id = final_id
            session.updated = updated
            session.status = "success"
            session.message = message
            # 重新登录成功：清掉被动 auth_expired 标记；没有 primary 时由它补上。
            self.clear_auth_expired(final_id)
            self._ensure_primary_after_login(final_id)
            logger.info(
                "codex 账号登录成功 login=%s account=%s updated=%s",
                session.login_id,
                final_id,
                updated,
            )
            # 登录即采集一次套餐额度，账单系统立刻有 ChatGPT 的官方口径
            self._schedule_billing_snapshot()
            return
        session.status = "failed"
        session.message = _tail(session.output) or f"codex 登录进程退出码 {returncode}"
        self._discard_staging(staging_id)
        logger.warning(
            "codex 账号登录失败 login=%s staging=%s rc=%s tail=%s",
            session.login_id,
            staging_id,
            returncode,
            _tail(session.output),
        )

    def _finalize_login(
        self, session: _LoginSession, staging_id: str, provider_account_id: str
    ) -> tuple[str, bool, str]:
        """登录成功后的落点：同一服务方账号就地更新原槽，否则暂存槽成为新槽。

        返回 (最终槽 UUID, 是否就地更新, 给用户看的中文说明)。
        绝不覆盖一个服务方账号不同的已有槽——即使调用方显式指定了它。
        """
        staging_home = self._staging_home(staging_id)
        source_auth = staging_home / "auth.json"
        existing = self._slot_for_provider_account(provider_account_id, exclude=staging_id)
        if existing is not None:
            self._overwrite_auth(existing, source_auth)
            self._write_meta(existing, provider_account_id=provider_account_id)
            self._discard_staging(staging_id)
            return existing, True, ""
        # 暂存槽归档为新的账号槽：槽 id 就是登录开始时分配的 UUID，生成后永不改名。
        target = self.account_home(staging_id)
        # 归档失败向上抛：调用方落 failed，绝不能在凭据未保存时记 success。
        _secure_dir(self.accounts_root)
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
        shutil.move(str(staging_home), str(target))
        secure_file(target / "auth.json")
        self._write_meta(staging_id, provider_account_id=provider_account_id)
        message = ""
        target_account_id = getattr(session, "target_account_id", "")
        if target_account_id and target_account_id != staging_id:
            # 显式指定了原槽，但登录出来的服务方账号与它记录的不一致：不能覆盖原槽。
            message = "登录得到的 ChatGPT 账号与指定账号不一致，已作为新账号保存"
        return staging_id, False, message

    def _slot_for_provider_account(
        self, provider_account_id: str, *, exclude: str = ""
    ) -> str | None:
        if not provider_account_id:
            return None
        for account_id in self._account_ids():
            if account_id == exclude:
                continue
            meta_id = str(self._read_meta(account_id).get("provider_account_id") or "").strip()
            if not meta_id:
                auth = self._read_auth(account_id)
                meta_id = _derive_provider_account_id(auth)
            if meta_id and meta_id == provider_account_id:
                return account_id
        return None

    def _overwrite_auth(self, account_id: str, source: Path) -> None:
        """把新 auth 原子写入原槽（0600），不改变槽 UUID。"""
        destination_home = self.account_home(account_id)
        _secure_dir(destination_home)
        target = destination_home / "auth.json"
        tmp = destination_home / ".auth.json.tmp"
        tmp.write_bytes(source.read_bytes())
        secure_file(tmp)
        os.replace(tmp, target)
        secure_file(target)

    def _discard_staging(self, staging_id: str) -> None:
        with contextlib.suppress(OSError):
            shutil.rmtree(self._staging_home(staging_id))

    async def _enforce_deadline(self, session: _LoginSession) -> None:
        """兜底：OpenAI 侧设备码 15 分钟过期，这里 20 分钟仍未退出就杀掉。"""
        with contextlib.suppress(asyncio.CancelledError):
            await asyncio.sleep(_LOGIN_MAX_SECONDS)
            if session.status not in _PENDING_STATUSES:
                return
            logger.warning("codex 账号登录超时 login=%s", session.login_id)
            session.message = "登录超时（20 分钟），请重新发起"
            with contextlib.suppress(ProcessLookupError, OSError):
                session.process.terminate()
            with contextlib.suppress(asyncio.TimeoutError, ProcessLookupError, OSError):
                await asyncio.wait_for(session.process.wait(), timeout=5)
            with contextlib.suppress(ProcessLookupError, OSError):
                session.process.kill()
            self._settle(session, -1)

    def _reap(self) -> None:
        now = time.monotonic()
        for login_id, session in list(self._logins.items()):
            finished = session.status not in _PENDING_STATUSES
            if finished and now - session.created_at > _LOGIN_KEEP_SECONDS:
                self._logins.pop(login_id, None)

    # --- 退出 ---

    async def logout(self, account_id: str | None = None) -> dict[str, Any]:
        """删除指定账号（默认主账号）的 auth.json；只终止该账号进行中的登录。"""
        self._ensure_migrated()
        if self._home is not None and not account_id:
            # 命名订阅档案：只删自己目录的 auth.json，不动账号槽与主账号标记。
            self._cancel_logins()
            removed = False
            path = self.home / "auth.json"
            try:
                if path.exists():
                    path.unlink()
                    removed = True
            except OSError as exc:
                raise ConfigurationError(
                    "删除 ChatGPT 登录态失败",
                    details={"path": str(path)},
                ) from exc
            return {"removed": removed, "status": self.status()}
        wanted = _safe_account_id(account_id) if account_id else self.primary_account_id()
        if wanted is None:
            self._cancel_logins(legacy_only=True)
            return {"removed": False, "status": self.status()}
        self._cancel_logins(wanted, include_legacy=not account_id)
        # 先确认它是不是 primary：删掉 primary 才需要提升剩余账号。
        was_primary = self.primary_account_id() == wanted
        removed = False
        path = self._account_auth_path(wanted)
        try:
            if path.exists():
                path.unlink()
                removed = True
        except OSError as exc:
            raise ConfigurationError(
                "删除 ChatGPT 登录态失败",
                details={"path": str(path)},
            ) from exc
        # 账号目录及其被动标记一起删除（标记不含凭据，但也不该留在已退出的账号上）。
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
        logger.info("codex 账号已退出 account=%s removed=%s path=%s", wanted, removed, path)
        return body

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
            self._discard_staging(session.account_id)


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


def _derive_provider_account_id(auth: dict[str, Any] | None) -> str:
    """从 auth.json 读服务方 ChatGPT 账号 id（只作为槽内元数据，不参与目录名）。"""
    if not isinstance(auth, dict):
        return ""
    tokens = auth.get("tokens")
    tokens = tokens if isinstance(tokens, dict) else {}
    claims = decode_jwt_claims(str(tokens.get("id_token") or ""))
    auth_claims = claims.get("https://api.openai.com/auth")
    auth_claims = auth_claims if isinstance(auth_claims, dict) else {}
    raw = auth_claims.get("chatgpt_account_id") or tokens.get("account_id") or ""
    return str(raw or "").strip()[:128]


def _load_json_dict(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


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


def _iso_or_none(value: Any) -> str | None:
    try:
        timestamp = float(value)
    except (TypeError, ValueError):
        return None
    try:
        return datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat()
    except (OverflowError, OSError, ValueError):
        return None


def _tail(text: str, limit: int = 400) -> str:
    """失败原因的短摘要：去掉空行，取最后几行，绝不包含 token（codex 登录输出不含）。"""
    lines = [line.strip() for line in (text or "").splitlines() if line.strip()]
    return " | ".join(lines[-4:])[-limit:]


__all__ = [
    "CodexAccountService",
    "codex_account_home",
    "codex_accounts_root",
    "codex_proxy_env",
    "decode_jwt_claims",
    "parse_device_auth_output",
    "primary_codex_account_home",
    "primary_codex_account_snapshot",
    "primary_codex_account_id",
    "sync_account_auth",
]
