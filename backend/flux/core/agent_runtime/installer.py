"""执行 Agent 的官方安装器生命周期（R1）。

Flux 不托管、不镜像、不内置任何 Agent 安装包：这里只负责**唤起各 Agent 官方的安装 /
升级 / 卸载方式**，把过程日志原样收集给前端，结束后重新扫描本机事实。

支持范围与当前扫描适配器一致：Codex / OpenCode / Claude Code。
内置 dsh 是 Flux 自带的运行时，不走本机官方安装器。

安装来源判断（决定升级 / 卸载走哪条官方路径）来自已扫描到的可执行文件路径：
Homebrew（Cellar / homebrew）、npm 全局目录、WinGet（WindowsApps）、官方 standalone
安装目录，其余按 PATH 上的普通安装处理。判断不出来时不猜——沿用该 Agent 官方推荐的
升级命令；卸载若无法确定来源，按扫描到的可执行文件路径移除（不碰用户凭据目录）。
"""

from __future__ import annotations

import asyncio
import contextlib
import shlex
import sys
import time
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from flux.logging import get_logger

logger = get_logger(__name__)

#: 本批支持官方安装器生命周期的 Agent（与扫描适配器一致）
SUPPORTED_AGENTS: tuple[str, ...] = ("codex", "opencode", "claude-code")

#: 用户可见名称
AGENT_TITLES: dict[str, str] = {
    "codex": "Codex",
    "opencode": "OpenCode",
    "claude-code": "Claude Code",
}

#: 允许的生命周期动作
SUPPORTED_ACTIONS: tuple[str, ...] = ("install", "upgrade", "uninstall")

#: 官方安装器可能较慢（下载 + 安装）；给足上限，但绝不无限等待
DEFAULT_TIMEOUT_SECONDS = 15 * 60.0

#: 保留给前端查看的日志行上限（避免长安装把内存撑爆）
MAX_LOG_LINES = 4000

#: 命令执行器签名：argv + 单行日志回调 + 超时 → 退出码
CommandRunner = Callable[[Sequence[str], Callable[[str], None], float], Awaitable[int]]


@dataclass(frozen=True, slots=True)
class LifecycleRecipe:
    """一条官方命令配方（命令 + 给用户看的来源说明）。"""

    argv: tuple[str, ...]
    source: str
    note: str = ""

    @property
    def display(self) -> str:
        return " ".join(shlex.quote(part) for part in self.argv)


class LifecycleError(Exception):
    """生命周期动作无法开始时抛出的可展示错误（中文原因）。"""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass
class LifecycleJob:
    """一次安装 / 升级 / 卸载任务（日志可轮询）。"""

    job_id: str
    agent: str
    action: str
    source: str
    command: str
    status: str = "running"
    logs: list[str] = field(default_factory=list)
    error: str = ""
    exit_code: int | None = None
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    task: asyncio.Task[None] | None = field(default=None, repr=False)

    def log(self, line: str) -> None:
        text = str(line).rstrip("\r\n")
        if not text:
            return
        self.logs.append(text)
        if len(self.logs) > MAX_LOG_LINES:
            del self.logs[: len(self.logs) - MAX_LOG_LINES]

    @property
    def settled(self) -> bool:
        return self.status in ("succeeded", "failed")

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "agent": self.agent,
            "action": self.action,
            "source": self.source,
            "command": self.command,
            "status": self.status,
            "logs": list(self.logs),
            "error": self.error,
            "exit_code": self.exit_code,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "settled": self.settled,
        }


def detect_source(path: str | None) -> str:
    """从可执行文件路径判断安装来源（只影响升级 / 卸载走哪条官方命令）。"""
    text = (path or "").replace("\\", "/").lower()
    if not text:
        return "path"
    if "/cellar/" in text or "/homebrew/" in text:
        return "brew"
    if "node_modules" in text or "/npm/" in text or "appdata/roaming/npm" in text:
        return "npm"
    if "windowsapps" in text or "/winget/" in text:
        return "winget"
    if "/.opencode/" in text or "/.local/bin/" in text or "/.codex/" in text:
        return "standalone"
    return "path"


def _shell(cmd: str, os_name: str) -> tuple[str, ...]:
    """把官方文档里的单行安装脚本包成 argv（不经 Python 的 shell=True）。"""
    if os_name == "win32":
        return (
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            cmd,
        )
    return ("/bin/sh", "-c", cmd)


def _remove_binary_argv(path: str | None, os_name: str) -> tuple[str, ...] | None:
    """官方 standalone 没有明确卸载命令时，只移除扫描到的可执行文件本身。

    绝不删除 `~/.claude` / `~/.codex` 等凭据 / 会话目录——那是用户数据，官方文档
    也没有要求在卸载 CLI 时清掉。
    """
    if not path:
        return None
    if os_name == "win32":
        return ("cmd", "/c", "del", "/f", "/q", path)
    return ("rm", "-f", path)


def build_recipe(
    agent: str,
    action: str,
    *,
    os_name: str,
    source: str = "path",
    executable_path: str | None = None,
) -> LifecycleRecipe:
    """按官方文档为该 Agent 的安装 / 升级 / 卸载选择命令。"""
    if agent == "claude-code":
        if action == "install":
            if source == "brew":
                return LifecycleRecipe(("brew", "install", "claude-code"), "Homebrew")
            return LifecycleRecipe(
                _shell("curl -fsSL https://claude.ai/install.sh | bash", os_name)
                if os_name != "win32"
                else _shell("irm https://claude.ai/install.ps1 | iex", os_name),
                "官方安装脚本",
            )
        if action == "upgrade":
            if source == "brew":
                return LifecycleRecipe(("brew", "upgrade", "claude-code"), "Homebrew")
            if source == "winget":
                return LifecycleRecipe(("winget", "upgrade", "Anthropic.ClaudeCode"), "WinGet")
            return LifecycleRecipe(("claude", "update"), "官方 native 更新")
        if action == "uninstall":
            if source == "brew":
                return LifecycleRecipe(("brew", "uninstall", "claude-code"), "Homebrew")
            if source == "winget":
                return LifecycleRecipe(("winget", "uninstall", "Anthropic.ClaudeCode"), "WinGet")
            argv = _remove_binary_argv(executable_path, os_name)
            if argv is None:
                raise LifecycleError(
                    "无法确定 Claude Code 的本机安装位置，请按官方 setup 文档手动卸载"
                )
            return LifecycleRecipe(argv, "官方 native 安装（仅移除可执行文件）")
    if agent == "codex":
        if action == "install":
            if source == "brew":
                return LifecycleRecipe(("brew", "install", "--cask", "codex"), "Homebrew")
            if source == "npm":
                return LifecycleRecipe(("npm", "install", "-g", "@openai/codex"), "npm")
            return LifecycleRecipe(
                _shell("curl -fsSL https://chatgpt.com/codex/install.sh | sh", os_name)
                if os_name != "win32"
                else _shell("irm https://chatgpt.com/codex/install.ps1 | iex", os_name),
                "官方 standalone 安装脚本",
            )
        if action == "upgrade":
            if source == "brew":
                return LifecycleRecipe(("brew", "upgrade", "--cask", "codex"), "Homebrew")
            if source == "npm":
                return LifecycleRecipe(("npm", "install", "-g", "@openai/codex"), "npm")
            return LifecycleRecipe(
                _shell("curl -fsSL https://chatgpt.com/codex/install.sh | sh", os_name)
                if os_name != "win32"
                else _shell("irm https://chatgpt.com/codex/install.ps1 | iex", os_name),
                "重跑官方 standalone 安装脚本",
            )
        if action == "uninstall":
            if source == "brew":
                return LifecycleRecipe(("brew", "uninstall", "--cask", "codex"), "Homebrew")
            if source == "npm":
                return LifecycleRecipe(("npm", "uninstall", "-g", "@openai/codex"), "npm")
            argv = _remove_binary_argv(executable_path, os_name)
            if argv is None:
                raise LifecycleError(
                    "无法确定 Codex 的本机安装位置，请按官方文档手动卸载；不会删除 ~/.codex 登录态"
                )
            return LifecycleRecipe(argv, "官方 standalone 安装（仅移除可执行文件）")
    if agent == "opencode":
        if action == "install":
            if source == "brew":
                return LifecycleRecipe(("brew", "install", "anomalyco/tap/opencode-v2"), "Homebrew")
            if source == "npm":
                return LifecycleRecipe(("npm", "install", "-g", "@opencode/cli"), "npm")
            return LifecycleRecipe(
                _shell("curl -fsSL https://opencode.ai/v2/install | bash", os_name)
                if os_name != "win32"
                else _shell("irm https://opencode.ai/install.ps1 | iex", os_name),
                "官方安装脚本",
            )
        if action == "upgrade":
            return LifecycleRecipe(("opencode", "upgrade"), "官方 upgrade 命令")
        if action == "uninstall":
            # 官方非交互卸载；不删除会话 / 配置目录。
            return LifecycleRecipe(("opencode", "uninstall", "--force"), "官方 uninstall 命令")
    raise LifecycleError(f"暂不支持该 Agent 的生命周期动作：{AGENT_TITLES.get(agent, agent)}")


async def run_official_command(
    argv: Sequence[str], on_line: Callable[[str], None], timeout: float
) -> int:
    """执行官方命令并逐行收集输出；超时按失败返回非零退出码。"""
    process = await asyncio.create_subprocess_exec(
        *argv,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )

    async def _pump() -> None:
        assert process.stdout is not None
        while True:
            raw = await process.stdout.readline()
            if not raw:
                return
            on_line(raw.decode("utf-8", "replace"))

    reader = asyncio.create_task(_pump())
    try:
        code = await asyncio.wait_for(process.wait(), timeout=timeout)
    except TimeoutError:
        on_line(f"官方命令超过 {int(timeout)} 秒仍未结束，已终止")
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        with contextlib.suppress(Exception):
            await process.wait()
        reader.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await reader
        return 124
    with contextlib.suppress(asyncio.CancelledError):
        await reader
    return int(code)


class AgentLifecycleService:
    """编排「执行官方命令 → 收集日志 → 重新扫描 → 更新登记」。"""

    def __init__(
        self,
        installations: Any,
        *,
        runner: CommandRunner | None = None,
        os_name: str | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self._installations = installations
        self._runner = runner or run_official_command
        self._os_name = os_name or sys.platform
        self._timeout = timeout
        self._jobs: dict[str, LifecycleJob] = {}

    # --- 查询 ---

    def get_job(self, job_id: str) -> LifecycleJob | None:
        return self._jobs.get(job_id)

    # --- 启动 ---

    async def start(self, agent: str, action: str) -> LifecycleJob:
        if agent not in SUPPORTED_AGENTS:
            raise LifecycleError(f"暂不支持该执行 Agent 的安装生命周期：{agent}")
        if action not in SUPPORTED_ACTIONS:
            raise LifecycleError(f"不支持的安装操作：{action}")
        record = await self._installations.get(agent)
        source = detect_source(getattr(record, "path", None))
        recipe = build_recipe(
            agent,
            action,
            os_name=self._os_name,
            source=source,
            executable_path=getattr(record, "path", None),
        )
        job = LifecycleJob(
            job_id=uuid.uuid4().hex,
            agent=agent,
            action=action,
            source=recipe.source,
            command=recipe.display,
        )
        self._jobs[job.job_id] = job
        job.log(f"$ {recipe.display}")
        if recipe.note:
            job.log(f"来源：{recipe.note}")
        job.task = asyncio.create_task(self._run(job, recipe))
        return job

    async def _run(self, job: LifecycleJob, recipe: LifecycleRecipe) -> None:
        succeeded = False
        error = ""
        try:
            code = await self._runner(recipe.argv, job.log, self._timeout)
            job.exit_code = code
            if code != 0:
                raise LifecycleError(f"官方命令执行失败（退出码 {code}）")
            succeeded = True
        except LifecycleError as exc:
            error = exc.message
        except FileNotFoundError as exc:
            error = f"未找到官方安装器或系统命令：{exc}"
        except TimeoutError:
            error = "官方安装器执行超时，请检查网络后重试"
        except Exception as exc:  # noqa: BLE001 - 网络中断 / 安装器异常都要落成可读失败
            logger.warning("agent.lifecycle 执行失败 agent=%s action=%s", job.agent, job.action)
            error = f"安装过程中出错：{exc}"
        finally:
            # 状态在收尾动作全部完成后才置位：客户端看到 succeeded 时，扫描与登记
            # 清理都已经落定，不会读到「任务成功但登记还在」的中间态。
            # 无论成败都以扫描事实为准：失败时保留登记，只刷新版本 / 安装事实。
            await self._rescan(job)
            if succeeded and job.action == "uninstall":
                # 卸载成功：登记同步清除（安装 / 升级成功不自动接入，等用户点「接入」）
                with contextlib.suppress(Exception):
                    await self._installations.remove(job.agent)
            job.status = "succeeded" if succeeded else "failed"
            job.error = error
            job.finished_at = time.time()
            if error:
                job.log(f"失败：{error}")
            job.log("完成：" + ("成功" if succeeded else f"失败（{error}）"))

    async def _rescan(self, job: LifecycleJob) -> None:
        try:
            rows = await self._installations.scan()
        except Exception:  # noqa: BLE001 - 扫描失败不能改写命令本身的结论
            logger.warning("agent.lifecycle 结束后扫描失败 agent=%s", job.agent, exc_info=True)
            job.log("提示：安装结束后重新扫描失败，请稍后手动点「重新扫描」")
            return
        for row in rows:
            if getattr(row, "name", "") == job.agent:
                job.log(
                    f"重新扫描：{AGENT_TITLES.get(job.agent, job.agent)} "
                    f"{getattr(row, 'status', '')} · 版本 {getattr(row, 'version', None) or '未知'}"
                )
                return


__all__ = [
    "AGENT_TITLES",
    "AgentLifecycleService",
    "DEFAULT_TIMEOUT_SECONDS",
    "LifecycleError",
    "LifecycleJob",
    "LifecycleRecipe",
    "SUPPORTED_ACTIONS",
    "SUPPORTED_AGENTS",
    "build_recipe",
    "detect_source",
    "run_official_command",
]
