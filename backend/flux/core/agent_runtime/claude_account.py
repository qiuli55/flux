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
import os
import re
import shutil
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
from flux.errors import BadRequestError, ConfigurationError, NotFoundError, ValidationError
from flux.logging import get_logger

logger = get_logger(__name__)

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
    #: 本次登录写入哪个账号目录（不同账号的 pending 状态互不共享）
    account_id: str = ""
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
            "account_id": self.account_id or None,
            "status": self.status,
            "url": self.url,
            "message": self.message,
            "needs_code": True,
            "expires_in": max(0, int(_LOGIN_MAX_SECONDS - (time.monotonic() - self.created_at))),
        }


class ClaudeAccountService:
    """Claude Code 订阅登录态、官方 setup-token 登录与退出。"""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._logins: dict[str, _LoginSession] = {}

    @property
    def _literals(self) -> tuple[str, ...]:
        """配置的可控脱敏字面量（`FLUX_REDACTION_LITERALS`），与项目其余路径同口径。"""
        return self._settings.redaction_literal_list

    # --- 路径 / 令牌 ---

    @property
    def home(self) -> Path:
        """旧版单账号目录（兼容旧接口与迁移来源）。"""
        return claude_account_home(self._settings)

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
        wanted = _safe_account_id(account_id) if account_id else self.primary_account_id()
        path = self._account_token_path(wanted) if wanted else self.home / "token"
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

    def _save_token(self, token: str, account_id: str) -> None:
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

    def _ensure_migrated(self) -> None:
        """把旧单账号 token 迁移成第一个隔离账号（可重复执行，已迁移则不再覆盖）。"""
        legacy_token = self.home / "token"
        if not legacy_token.is_file() or self._account_ids():
            return
        # Claude 的 OAuth 令牌是不透明字符串，读不出服务方账号 id：用稳定的 default。
        account_id = "default"
        target = self.account_home(account_id)
        if target.exists():
            return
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
        logger.info("claude 订阅登录态已迁移 account=%s home=%s", account_id, target)

    def primary_account_id(self) -> str | None:
        """旧接口 / Run 注入使用的主账号：唯一账号，或最近登录（文件最新）的账号。"""
        self._ensure_migrated()
        account_ids = self._account_ids()
        if not account_ids:
            return None

        def rank(account_id: str) -> tuple[int, float, str]:
            token = self._account_token_path(account_id)
            try:
                mtime = token.stat().st_mtime
                has_token = token.is_file()
            except OSError:
                mtime, has_token = 0.0, False
            return (1 if has_token else 0, mtime, account_id)

        return max(account_ids, key=rank)

    def list_accounts(self) -> list[dict[str, Any]]:
        """列出全部账号槽（含未登录），旧接口按 primary 取值。"""
        self._ensure_migrated()
        primary = self.primary_account_id()
        return [
            {**self.status(account_id), "primary": account_id == primary}
            for account_id in self._account_ids()
        ]

    def _allocate_account_id(self) -> str:
        self._ensure_migrated()
        existing = set(self._account_ids())
        if "default" not in existing:
            return "default"
        for _ in range(10):
            candidate = f"account-{uuid.uuid4().hex[:12]}"
            if candidate not in existing:
                return candidate
        return f"account-{uuid.uuid4().hex}"

    # --- 状态 ---

    def status(self, account_id: str | None = None) -> dict[str, Any]:
        """账号状态；不传 account_id 时读取主账号（旧接口语义）。"""
        self._ensure_migrated()
        wanted = _safe_account_id(account_id) if account_id else self.primary_account_id()
        has_token = self.has_token(wanted) if wanted else False
        payload: dict[str, Any] = {
            "logged_in": has_token,
            "auth_mode": "subscription" if has_token else None,
            "account_id": wanted,
            "home": str(self.account_home(wanted) if wanted else self.home),
            "binary": self.binary_path(),
            "binary_found": shutil.which(self.binary_path()) is not None,
            "created_at": None,
            "pending_login": self._latest_pending(wanted),
        }
        if has_token and wanted is not None:
            with contextlib.suppress(OSError):
                payload["created_at"] = datetime.fromtimestamp(
                    self._account_token_path(wanted).stat().st_mtime, tz=timezone.utc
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
        binary = self.binary_path()
        if shutil.which(binary) is None:
            raise ConfigurationError(
                "没有找到 Claude Code 命令行，无法登录订阅账号",
                details={
                    "binary": binary,
                    "hint": "安装 Claude Code，或设置 FLUX_CLAUDE_CODE_CLI_BINARY",
                },
            )
        if account_id:
            target_account = _safe_account_id(account_id)
        elif new_account:
            target_account = self._allocate_account_id()
        else:
            target_account = self.primary_account_id() or self._allocate_account_id()
        existing = self._latest_pending(target_account)
        if existing is not None:
            return existing

        cli_config = self._account_cli_config_dir(target_account)
        _secure_dir(cli_config, create=True)

        process, master_fd, using_pty = self._spawn(binary, target_account)
        session = _LoginSession(
            login_id=uuid.uuid4().hex[:12],
            process=process,
            account_id=target_account,
            master_fd=master_fd,
            using_pty=using_pty,
        )
        self._logins[session.login_id] = session
        logger.info(
            "claude 订阅登录开始 login=%s account=%s home=%s pid=%s pty=%s",
            session.login_id,
            target_account,
            self.account_home(target_account),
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

    def _spawn(self, binary: str, account_id: str) -> tuple[Any, int | None, bool]:
        """启动登录进程。优先 PTY（CLI 的交互式授权页需要 TTY），失败回退管道。"""
        env = self._login_env(account_id)
        argv = (binary, "setup-token")
        cwd = str(self._account_cli_config_dir(account_id))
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

    def _login_env(self, account_id: str) -> dict[str, str]:
        # 清掉所有 Anthropic / Claude Code 凭据变量：否则 CLI 会判定"已登录"而跳过
        # setup-token，或让父进程的密钥通道混进订阅登录。
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("ANTHROPIC_", "CLAUDE_CODE_"))
        }
        env.update(
            {
                "CLAUDE_CONFIG_DIR": str(self._account_cli_config_dir(account_id)),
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

    def _latest_pending(self, account_id: str | None = None) -> dict[str, Any] | None:
        pending = [
            item
            for item in self._logins.values()
            if item.status in _PENDING_STATUSES
            and (account_id is None or item.account_id == account_id)
        ]
        if not pending:
            return None
        return max(pending, key=lambda item: item.created_at).public()

    def _session_account_id(self, session: _LoginSession) -> str:
        """给旧会话（未带 account_id）补一个账号槽，保证令牌写入隔离目录。"""
        if not session.account_id:
            session.account_id = self.primary_account_id() or self._allocate_account_id()
        return session.account_id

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
                session.status = "success"
                session.message = ""
                # 成功输出里可能还带着令牌：不要留在内存/日志的可见文本里。
                session.output = _display_text(session.output, self._literals)
                session.ready.set()
                logger.info("claude 订阅登录成功 login=%s", session.login_id)
                asyncio.create_task(self._stop_after_success(session))

    async def _stop_after_success(self, session: _LoginSession) -> None:
        """令牌已落盘，给 CLI 一点时间收尾后结束进程，避免登录进程常驻。"""
        await asyncio.sleep(1.0)
        if session.process.poll() is None:
            with contextlib.suppress(ProcessLookupError, OSError):
                session.process.terminate()
            await asyncio.sleep(1.0)
        if session.process.poll() is None:
            with contextlib.suppress(ProcessLookupError, OSError):
                session.process.kill()

    def _settle(self, session: _LoginSession, returncode: int | None) -> None:
        if session.status not in _PENDING_STATUSES:
            return
        account_id = self._session_account_id(session)
        if session.token_captured and self.has_token(account_id):
            session.status = "success"
            session.message = ""
            return
        # 有些 CLI 版本在退出前才打印令牌；再扫一遍完整输出。
        token = parse_subscription_token(session.output)
        if token:
            try:
                self._save_token(token, account_id)
                session.token_captured = True
                session.status = "success"
                session.message = ""
                session.output = _display_text(session.output, self._literals)
                logger.info(
                    "claude 订阅登录成功 login=%s account=%s rc=%s",
                    session.login_id,
                    account_id,
                    returncode,
                )
                return
            except (OSError, ValidationError):
                pass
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

    # --- 退出 ---

    async def logout(self, account_id: str | None = None) -> dict[str, Any]:
        """删除指定账号（默认主账号）的订阅令牌，只终止该账号进行中的登录。"""
        self._ensure_migrated()
        wanted = _safe_account_id(account_id) if account_id else self.primary_account_id()
        if wanted is None:
            return {"removed": False, "status": self.status()}
        for session in list(self._logins.values()):
            if session.status in _PENDING_STATUSES and session.account_id == wanted:
                with contextlib.suppress(ProcessLookupError, OSError):
                    session.process.terminate()
                session.status = "cancelled"
                session.message = "已退出登录"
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
        # 登录过程的隔离配置也一并清掉（只删 Flux 自己的目录）。
        with contextlib.suppress(OSError):
            shutil.rmtree(self._account_cli_config_dir(wanted))
        logger.info("claude 订阅已退出 account=%s removed=%s path=%s", wanted, removed, token_path)
        return {"removed": removed, "status": self.status(wanted)}


def _valid_account_id(value: str) -> bool:
    text = str(value or "")
    return (
        bool(text)
        and len(text) <= 64
        and text not in {".", ".."}
        and re.fullmatch(r"[A-Za-z0-9._-]+", text) is not None
    )


def _safe_account_id(value: str) -> str:
    text = str(value or "").strip()
    if not _valid_account_id(text):
        raise BadRequestError(
            f"非法的账号 id：{value!r}",
            details={"field": "account_id", "value": str(value)},
        )
    return text


def _secure_dir(path: Path, *, create: bool = False) -> None:
    """创建（可选）并把目录权限收紧到 0700；失败由调用方按需处理。"""
    if create:
        path.mkdir(parents=True, exist_ok=True)
    with contextlib.suppress(OSError):
        os.chmod(path, 0o700)


def claude_account_env(settings: Settings) -> dict[str, str]:
    """Run 注入：有订阅令牌时返回 `CLAUDE_CODE_OAUTH_TOKEN` 环境变量。

    这是 Claude Code 官方支持的无头/无人值守订阅通道。令牌只进子进程环境，
    不写 run 配置、不进日志。
    """
    token = ClaudeAccountService(settings).token()
    if not token:
        return {}
    return {"CLAUDE_CODE_OAUTH_TOKEN": token}


__all__ = [
    "ClaudeAccountService",
    "claude_account_env",
    "claude_account_home",
    "claude_accounts_root",
    "parse_authorize_url",
    "parse_subscription_token",
    "primary_claude_account_home",
    "strip_terminal_escapes",
]
