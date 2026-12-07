"""Official SDK execution in an isolated, supervised Flux Python worker."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import importlib.metadata
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from collections.abc import AsyncIterator
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

from flux.core.agent_runtime.platforms import (
    is_group_alive,
    kill_group,
    popen_kwargs,
    secure_file,
    signal_group_graceful,
)
from flux.core.agent_runtime.runtimes.base import (
    EVENT_MESSAGE,
    EVENT_THINKING,
    EVENT_TOOL_CALL,
    EVENT_TOOL_RESULT,
    ModelChannel,
    RuntimeEvent,
    RuntimeLaunch,
    RuntimeProcess,
)
from flux.core.context.projection import redact_assistant_text, redact_projection, safe_cut
from flux.core.event.bus import Events
from flux.core.permissions.modes import normalize_mode
from flux.enums import DshRunStatus
from flux.errors import ConfigurationError, ConflictError
from flux.logging import get_logger

logger = get_logger(__name__)
WORKER_PACKAGE = "flux.core.agent_runtime.sdk_workers"
MAX_PACKET = 2 * 1024 * 1024
SDK_EVENTS = frozenset({EVENT_MESSAGE, EVENT_THINKING, EVENT_TOOL_CALL, EVENT_TOOL_RESULT})


@dataclass(frozen=True, slots=True)
class SdkProvider:
    module: str
    distribution: str
    version: str
    environment: tuple[str, ...] = ()
    node_entrypoint: Path | None = None


_SDK_WORKERS = Path(__file__).resolve().parent.parent / "sdk_workers"


SDK_PROVIDERS = {
    "opencode": SdkProvider(
        "opencode",
        "@opencode/sdk",
        "2.4.5",
        ("FLUX_OPENCODE_GO_API_KEY", "FLUX_OPENCODE_GO_MODEL"),
        _SDK_WORKERS / "opencode" / "worker.mjs",
    ),
    "codex": SdkProvider("codex", "openai-codex", "0.174.0"),
    "claude-code": SdkProvider("claude_code", "claude-agent-sdk", "0.2.190"),
    "cursor": SdkProvider(
        "cursor", "cursor-sdk", "1.5.5", ("CURSOR_API_KEY", "FLUX_CURSOR_SDK_MODEL")
    ),
    "copilot": SdkProvider(
        "copilot", "microsoft-copilot-sdk", "2.0.8", ("FLUX_COPILOT_GITHUB_TOKEN",)
    ),
    "antigravity": SdkProvider("antigravity", "google-antigravity", "0.1.24"),
}

_SYSTEM_ENV = (
    "PATH",
    "LANG",
    "LC_ALL",
    "SYSTEMROOT",
    "WINDIR",
    "PATHEXT",
    "COMSPEC",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "REQUESTS_CA_BUNDLE",
)


def require_sdk(runtime_id: str) -> SdkProvider:
    provider = SDK_PROVIDERS.get(runtime_id)
    if provider is None:
        raise ConflictError(f"{runtime_id} 暂无可验收的官方 SDK 接入", code="sdk_unavailable")
    if getattr(sys, "frozen", False):
        raise ConflictError(
            "此桌面后端未配置独立 SDK 工作进程，请使用 Python 工作节点", code="sdk_unavailable"
        )
    if provider.node_entrypoint is not None:
        manifest = (
            provider.node_entrypoint.parent
            / "node_modules"
            / provider.distribution
            / "package.json"
        )
        try:
            installed = json.loads(manifest.read_text(encoding="utf-8")).get("version")
        except (OSError, ValueError, AttributeError):
            installed = None
        if installed != provider.version or shutil.which("node") is None:
            raise ConflictError(
                "OpenCode SDK 需要 Node.js 24+。"
                f"请在 {provider.node_entrypoint.parent} 安装锁定的依赖",
                code="sdk_unavailable",
            )
        return provider
    if importlib.util.find_spec(f"{WORKER_PACKAGE}.{provider.module}") is None:
        raise ConflictError(f"{runtime_id} 的 SDK 接入尚未启用", code="sdk_unavailable")
    try:
        installed = importlib.metadata.version(provider.distribution)
    except importlib.metadata.PackageNotFoundError:
        installed = ""
    if installed != provider.version:
        raise ConflictError(
            f"请在工作节点安装 {provider.distribution}=={provider.version}",
            code="sdk_unavailable",
        )
    return provider


def _working_environment(
    state_dir: Path, provider: SdkProvider, channel: ModelChannel | None
) -> dict[str, str]:
    env = {key: os.environ[key] for key in _SYSTEM_ENV if key in os.environ}
    if channel is None:
        env.update({key: os.environ[key] for key in provider.environment if key in os.environ})
    env.update(
        HOME=str(state_dir),
        USERPROFILE=str(state_dir),
        XDG_CONFIG_HOME=str(state_dir / ".config"),
        XDG_CACHE_HOME=str(state_dir / ".cache"),
        XDG_DATA_HOME=str(state_dir / ".local" / "share"),
        TEMP=str(state_dir),
        TMP=str(state_dir),
        TMPDIR=str(state_dir),
        PYTHONPATH=str(Path(__file__).resolve().parents[4]),
        PYTHONUTF8="1",
        PYTHONNOUSERSITE="1",
        DO_NOT_TRACK="1",
    )
    return env


def _state_directory(root: Path, launch: RuntimeLaunch, provider: SdkProvider) -> Path:
    channel = launch.channel
    route = [
        launch.runtime_id,
        launch.task_id,
        launch.agent_id,
        launch.cwd,
        launch.model,
        [
            getattr(channel, field)
            for field in (
                "provider",
                "base_url",
                "anthropic_base_url",
                "key_id",
                "wire_api",
                "account_identity",
                "account_revision",
                "api_key",
            )
        ]
        if channel
        else [os.environ.get(key, "") for key in provider.environment],
    ]
    key = hashlib.sha256(json.dumps(route, ensure_ascii=False).encode()).hexdigest()
    path = root / "sdk-state" / key
    try:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.parent.mkdir(mode=0o700, exist_ok=True)
        path.mkdir(mode=0o700, exist_ok=True)
        if path.is_symlink() or path.parent.is_symlink():
            raise OSError("state is a symlink")
        if os.name != "nt" and any(p.stat().st_mode & 0o077 for p in (path, path.parent)):
            raise OSError("state access is not private")
    except OSError as exc:
        raise ConfigurationError("Flux 无法建立私有 SDK 会话目录") from exc
    return path


def _read_session(path: Path) -> str:
    if not path.is_file() or path.is_symlink() or path.stat().st_size > 800:
        return ""
    return path.read_text(encoding="utf-8").strip()


def _write_session(path: Path, value: str, run_id: str) -> None:
    if not value or len(value) > 200 or any(ord(char) < 32 for char in value):
        return
    pending = path.with_name(f"session-{run_id}.tmp")
    try:
        with pending.open("x", encoding="utf-8") as handle:
            if not secure_file(pending):
                raise OSError("session access is not private")
            handle.write(value)
        os.replace(pending, path)
    finally:
        pending.unlink(missing_ok=True)


class SdkRuntime:
    native_streaming = True

    def __init__(self, runtime_id: str, container: Any) -> None:
        self.runtime_id = runtime_id
        self._container = container
        self._settings = container.settings
        self._supervisor = container.dsh.supervisor

    async def prepare(
        self,
        *,
        task: Any,
        agent: Any,
        run_id: str,
        instruction: str,
        channel: ModelChannel | None = None,
    ) -> RuntimeLaunch:
        require_sdk(self.runtime_id)
        if normalize_mode(task.permission_mode) != "plan":
            raise ConflictError(
                "此 SDK 通道已验证的权限模式为只读计划", code="permission_mode_unsupported"
            )
        if getattr(task, "thinking_level", None) not in (None, "", "none"):
            raise ConflictError("此 SDK 通道暂未接入思考档位切换", code="sdk_thinking_unsupported")
        return RuntimeLaunch(
            runtime_id=self.runtime_id,
            run_id=run_id,
            instruction=instruction,
            cwd=str(
                Path(
                    task.workspace_root
                    or self._settings.workspace_root
                    or self._settings.dsh_workspace
                )
                .expanduser()
                .resolve()
            ),
            model=task.model or "",
            agent_id=str(agent.id_str),
            task_id=str(task.id),
            session_id=run_id,
            permission_mode="plan",
            channel=channel,
            limits=replace(self._settings.agent_limits(self.runtime_id), reusable_process=False),
        )

    async def start(self, launch: RuntimeLaunch) -> RuntimeProcess:
        provider = require_sdk(self.runtime_id)
        state = _state_directory(Path(self._settings.dsh_home).expanduser(), launch, provider)
        session_file = state / "session"
        try:
            previous = _read_session(session_file)
        except (OSError, UnicodeError) as exc:
            raise ConfigurationError("无法读取 SDK 会话记录") from exc
        channel = asdict(launch.channel) if launch.channel else None
        if channel and channel["account_home"]:
            channel["account_home"] = str(channel["account_home"])
        request = json.dumps(
            {
                "instruction": launch.instruction,
                "cwd": launch.cwd,
                "session_id": previous,
                "state_dir": str(state),
                "model": launch.model,
                "permission_mode": launch.permission_mode,
                "channel": channel,
            }
        ).encode()
        if len(request) > MAX_PACKET:
            raise ConfigurationError("SDK 执行请求过大")
        run_id = launch.run_id
        process = None
        try:
            await self._supervisor.create_run(
                run_id=run_id,
                session_id=launch.session_id,
                instruction=launch.instruction,
                agent_id=launch.agent_id,
                task_id=launch.task_id,
                permission_mode=launch.permission_mode,
                limits=launch.limits,
            )
            await self._supervisor.mark_starting(run_id)
            env = _working_environment(state, provider, launch.channel)
            command = (
                ("node", str(provider.node_entrypoint))
                if provider.node_entrypoint is not None
                else (sys.executable, "-m", WORKER_PACKAGE, provider.module)
            )
            process = await asyncio.create_subprocess_exec(
                *command,
                cwd=state,
                env=env,
                limit=MAX_PACKET,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                **popen_kwargs(),
            )
            await self._supervisor.mark_running(run_id, pid=process.pid, pgid=process.pid)
            self._supervisor.register_interrupt(
                run_id, lambda: signal_group_graceful(process.pid, owns_group=True)
            )
        except BaseException as exc:
            if process is not None:
                await self._stop(process)
            await self._supervisor.finish(run_id, DshRunStatus.FAILED, error="SDK 工作进程未能启动")
            self._supervisor.release(run_id)
            if isinstance(exc, asyncio.CancelledError):
                raise
            raise ConfigurationError("SDK 工作进程未能启动") from exc

        queue: asyncio.Queue[RuntimeEvent | None] = asyncio.Queue(maxsize=128)
        asyncio.create_task(
            self._consume(process, launch, request, session_file, queue, env),
            name=f"sdk-run-{run_id}",
        )
        return RuntimeProcess(
            self.runtime_id,
            run_id,
            process.pid,
            process.pid,
            handle=queue,
            snapshot={
                "run_id": run_id,
                "session_id": launch.session_id,
                "status": "running",
                "instruction": launch.instruction,
                "events": [],
                "final_response": "",
                "runtime": self.runtime_id,
                "pid": process.pid,
                "pgid": process.pid,
                "agent_id": launch.agent_id,
                "task_id": launch.task_id,
            },
        )

    async def events(self, proc: RuntimeProcess) -> AsyncIterator[RuntimeEvent]:
        while (event := await proc.handle.get()) is not None:
            yield event

    async def cancel(self, proc: RuntimeProcess) -> None:
        await self._supervisor.cancel(proc.run_id)

    @staticmethod
    async def _stop(process: asyncio.subprocess.Process) -> None:
        if is_group_alive(process.pid):
            await asyncio.to_thread(kill_group, process.pid)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(process.wait(), timeout=5)

    async def _consume(
        self,
        process: asyncio.subprocess.Process,
        launch: RuntimeLaunch,
        request: bytes,
        session_file: Path,
        queue: asyncio.Queue,
        env: dict[str, str],
    ) -> None:
        run_id = launch.run_id
        channel_secret = launch.channel.api_key if launch.channel else ""
        literals = (
            *self._settings.redaction_literal_list,
            *filter(
                None,
                (
                    channel_secret,
                    env.get("CURSOR_API_KEY"),
                    env.get("FLUX_COPILOT_GITHUB_TOKEN"),
                    env.get("FLUX_OPENCODE_GO_API_KEY"),
                ),
            ),
        )
        chunks: list[str] = []
        pending: dict[str, str] = {}
        result: dict[str, Any] | None = None
        error = "SDK 工作进程在返回结果前关闭"
        status = DshRunStatus.FAILED
        text = ""

        def offer(event: RuntimeEvent | None) -> None:
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(event)

        async def event_output(kind: str, body: dict[str, Any]) -> None:
            safe = redact_projection(literals, body)
            if kind == EVENT_MESSAGE:
                chunks.append(safe["text"])
            event = RuntimeEvent(kind, run_id, safe)
            offer(event)
            await self._container.bus.publish(
                Events.DSH_EVENT,
                {
                    **safe,
                    "run_id": run_id,
                    "event_type": kind,
                    "runtime_id": self.runtime_id,
                },
            )
            await self._supervisor.note_output(
                run_id, {"event_type": kind, "runtime_id": self.runtime_id}
            )

        self._supervisor.register_partial_output(run_id, lambda: "".join(chunks))
        try:
            assert process.stdin is not None and process.stdout is not None
            process.stdin.write(request)
            await process.stdin.drain()
            process.stdin.close()
            while raw := await process.stdout.readline():
                if self._supervisor.is_settled(run_id):
                    break
                packet = json.loads(raw)
                kind, data = packet["type"], packet["data"]
                if kind == "error":
                    error = redact_assistant_text(literals, str(data.get("message", ""))) or error
                elif kind == "result":
                    result = data
                elif kind in (EVENT_MESSAGE, EVENT_THINKING):
                    value = data.get("delta") or data.get("text") or ""
                    buffered = pending.get(kind, "") + value
                    cut = safe_cut(buffered, literals)
                    if cut:
                        await event_output(kind, {"text": buffered[:cut]})
                    pending[kind] = buffered[cut:]
                    if len(pending[kind]) > MAX_PACKET:
                        raise ValueError("invalid stream")
                elif kind in SDK_EVENTS:
                    await event_output(kind, data)
            if (
                not self._supervisor.is_settled(run_id)
                and await process.wait() == 0
                and result is not None
            ):
                for kind, tail in pending.items():
                    cleaned = redact_assistant_text(literals, tail)
                    if cleaned:
                        await event_output(kind, {"text": cleaned})
                text = redact_assistant_text(literals, str(result.get("text") or "".join(chunks)))
                session = result.get("session_id")
                if isinstance(session, str) and redact_assistant_text(literals, session) == session:
                    try:
                        _write_session(session_file, session, run_id)
                    except OSError:
                        logger.warning("SDK 会话无法保存 run=%s", run_id)
                status = DshRunStatus.COMPLETED
        except Exception:
            logger.warning("SDK 事件读取失败 run=%s runtime=%s", run_id, self.runtime_id)
        finally:
            await self._stop(process)
            try:
                await self._supervisor.finish(
                    run_id,
                    status,
                    final_response=text or "".join(chunks),
                    error=error if status == DshRunStatus.FAILED else None,
                )
            finally:
                offer(None)
                self._supervisor.release(run_id)
