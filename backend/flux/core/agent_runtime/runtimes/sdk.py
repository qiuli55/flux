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
import uuid
from collections.abc import AsyncIterator
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

from flux.core.agent_runtime.claude_account import claude_account_env
from flux.core.agent_runtime.context_window import (
    codex_context_scope,
    effective_token_budget,
    record_codex_window,
    window_sample_scope,
)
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
from flux.core.agent_runtime.runtimes.routing import (
    FULL_CAPABILITY_SDK_RUNTIMES,
    build_execution_snapshot,
    resolve_node_binary,
)
from flux.core.agent_runtime.runtimes.runtime_support import (
    custom_mcp_servers,
    evaluate_sdk_approval,
    issue_run_mcp_token,
    revoke_run_mcp_token,
)
from flux.core.agent_runtime.thinking import normalize_level
from flux.core.context.projection import redact_assistant_text, redact_projection, safe_cut
from flux.core.event.bus import Events
from flux.core.permissions.capabilities import supported_permission_modes
from flux.core.permissions.modes import normalize_mode
from flux.enums import DshRunStatus
from flux.errors import ConfigurationError, ConflictError
from flux.logging import get_logger

logger = get_logger(__name__)
WORKER_PACKAGE = "flux.core.agent_runtime.sdk_workers"
MAX_PACKET = 2 * 1024 * 1024
SDK_EVENTS = frozenset({EVENT_MESSAGE, EVENT_THINKING, EVENT_TOOL_CALL, EVENT_TOOL_RESULT})
#: 工具 stdout 增量包：不属于统一事件词表，只转发到任务流（追加语义），不进 Run 事件队列
TOOL_OUTPUT_PACKET = "tool_output"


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
        node_bin = os.environ.get("FLUX_NODE_BINARY", "").strip() or shutil.which("node")
        if installed != provider.version or not node_bin:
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
    """按稳定的身份（key_id / account_identity + 端点）隔离会话目录。

    有意不包含 `api_key` 明文与 `account_revision`：轮换 API Key 或刷新 OAuth 令牌
    不应丢失同账号会话；而切换账号（account_identity / key_id 变化）必然落入新目录。
    """
    channel = launch.channel
    if channel is not None:
        stable_id = channel.key_id or channel.account_identity
        ephemeral_id = (
            ""
            if stable_id
            else hashlib.sha256((channel.api_key or "").encode("utf-8")).hexdigest()[:16]
        )
        channel_key: list[Any] = [
            channel.provider,
            channel.base_url,
            channel.anthropic_base_url,
            channel.key_id,
            channel.wire_api,
            channel.account_identity,
            ephemeral_id,
        ]
    else:
        channel_key = [key for key in provider.environment if os.environ.get(key)]
    route = [
        launch.runtime_id,
        launch.task_id,
        launch.agent_id,
        launch.cwd,
        launch.model,
        channel_key,
    ]
    # OpenCode sessions persist their agent and tool permissions at creation.
    if launch.runtime_id == "opencode":
        route.append(launch.permission_mode)
    key = hashlib.sha256(json.dumps(route, ensure_ascii=False).encode()).hexdigest()
    task_bucket = (launch.task_id or "global").strip() or "global"
    path = root / "sdk-state" / task_bucket / key
    try:
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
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
        if self.runtime_id == "cursor" and channel is not None:
            raise ConflictError(
                "Cursor SDK 当前仅支持节点配置的 Cursor API Key",
                code="sdk_channel_unsupported",
            )
        require_sdk(self.runtime_id)
        mode = normalize_mode(task.permission_mode)
        allowed_modes = supported_permission_modes(self.runtime_id, sdk_only=True)
        if mode not in allowed_modes:
            raise ConflictError(
                "此 SDK 通道已验证的权限模式为只读计划", code="permission_mode_unsupported"
            )
        raw_thinking = str(getattr(task, "thinking_level", "") or "").strip()
        thinking_level = normalize_level(raw_thinking) if raw_thinking else ""
        if (
            thinking_level
            and thinking_level != "none"
            and self.runtime_id not in FULL_CAPABILITY_SDK_RUNTIMES
        ):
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
            permission_mode=mode,
            thinking_level=thinking_level,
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

        mcp_token_id, mcp_token_raw = await issue_run_mcp_token(
            self._container,
            agent_id=launch.agent_id,
            run_id=launch.run_id,
            mode=launch.permission_mode,
        )
        mcp_payload: dict[str, Any] = {}
        if mcp_token_raw:
            mcp_url = str(self._settings.dsh_mcp_url or "").strip()
            mcp_payload["flux"] = {
                "url": mcp_url,
                "headers": {
                    "Authorization": f"Bearer {mcp_token_raw}",
                    "X-Flux-Run-Id": launch.run_id,
                },
            }
        custom_mcp = custom_mcp_servers(self._container)
        if custom_mcp:
            mcp_payload["custom"] = custom_mcp

        uploads_dir = str(getattr(self._settings, "uploads_dir", "") or "").strip()
        context_policy: dict[str, Any] = {}
        runtime_sessions = getattr(self._container, "runtime_sessions", None)
        if self.runtime_id == "codex" and previous and launch.task_id and runtime_sessions:
            scope = codex_context_scope(launch.channel, launch.model, sdk=True)
            observed = (
                await runtime_sessions.read_window(
                    uuid.UUID(launch.task_id),
                    scope,
                    uuid.UUID(launch.agent_id) if launch.agent_id else None,
                )
                or {}
            )
            if observed.get("scope_id") == window_sample_scope(scope, previous):
                budget = effective_token_budget(
                    launch.channel,
                    observed.get("runtime_window_tokens"),
                    getattr(self._settings, "model_max_output_tokens", None),
                )
                explicit_budget = bool(
                    launch.channel
                    and (
                        launch.channel.context_window_tokens is not None
                        or launch.channel.context_budget_tokens is not None
                    )
                )
                threshold = launch.limits.context_compact_tokens if launch.limits else 0
                if explicit_budget and budget is not None:
                    threshold = (
                        max(1, budget * 80 // 100) if not observed.get("compaction_latched") else 0
                    )
                context_policy = {
                    "used_tokens": observed.get("used_tokens"),
                    "compact_threshold": threshold,
                    "token_budget": budget if explicit_budget else None,
                }
        start_packet = {
            "type": "start",
            "data": {
                "run_id": launch.run_id,
                "task_id": launch.task_id,
                "instruction": launch.instruction,
                "cwd": launch.cwd,
                "uploads_dir": uploads_dir,
                "session_id": previous,
                "context_policy": context_policy,
                "direct_images": launch.direct_images,
                "state_dir": str(state),
                "model": launch.model,
                "permission_mode": launch.permission_mode,
                "thinking_level": launch.thinking_level or "",
                "channel": channel,
                "mcp": mcp_payload,
            },
        }
        request = (json.dumps(start_packet, ensure_ascii=False) + "\n").encode("utf-8")
        if len(request) > MAX_PACKET:
            await revoke_run_mcp_token(self._container, mcp_token_id)
            raise ConfigurationError("SDK 执行请求过大")

        snapshot = build_execution_snapshot(
            execution_backend="sdk",
            runtime_id=self.runtime_id,
            agent_id=launch.agent_id,
            model=launch.model,
            permission_mode=launch.permission_mode,
            thinking_level=launch.thinking_level or "",
            channel=launch.channel,
        )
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
                execution_snapshot=snapshot,
            )
            await self._supervisor.mark_starting(run_id)
            env = _working_environment(state, provider, launch.channel)
            if launch.channel is None and self.runtime_id == "claude-code":
                # 原生账号通道：与 CLI runtime 一样，只把 Flux 隔离目录里的订阅令牌
                # 交给子进程环境；worker 在 channel 为空时读取它，不落盘、不进日志。
                env.update(claude_account_env(self._settings))
            node_bin = resolve_node_binary(self._settings) or "node"
            command = (
                (node_bin, str(provider.node_entrypoint))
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
                stderr=subprocess.PIPE,
                **popen_kwargs(),
            )
            await self._supervisor.mark_running(run_id, pid=process.pid, pgid=process.pid)
            self._supervisor.register_interrupt(
                run_id, lambda: signal_group_graceful(process.pid, owns_group=True)
            )
        except BaseException as exc:
            if process is not None:
                await self._stop(process)
            await revoke_run_mcp_token(self._container, mcp_token_id)
            await self._supervisor.finish(run_id, DshRunStatus.FAILED, error="SDK 工作进程未能启动")
            self._supervisor.release(run_id)
            if isinstance(exc, asyncio.CancelledError):
                raise
            raise ConfigurationError("SDK 工作进程未能启动") from exc

        queue: asyncio.Queue[RuntimeEvent | None] = asyncio.Queue(maxsize=128)
        asyncio.create_task(
            self._consume(
                process,
                launch,
                request,
                session_file,
                queue,
                env,
                mcp_token_id=mcp_token_id,
                mcp_token_raw=mcp_token_raw or "",
            ),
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
        with contextlib.suppress(asyncio.TimeoutError, TimeoutError):
            await asyncio.wait_for(process.wait(), timeout=5)

    async def _consume(
        self,
        process: asyncio.subprocess.Process,
        launch: RuntimeLaunch,
        request: bytes,
        session_file: Path,
        queue: asyncio.Queue,
        env: dict[str, str],
        *,
        mcp_token_id: str | None = None,
        mcp_token_raw: str = "",
    ) -> None:
        run_id = launch.run_id
        channel_secret = launch.channel.api_key if launch.channel else ""
        literals = (
            *self._settings.redaction_literal_list,
            *filter(
                None,
                (
                    channel_secret,
                    mcp_token_raw,
                    env.get("CLAUDE_CODE_OAUTH_TOKEN"),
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
        stdin_lock = asyncio.Lock()
        chat_turns = getattr(self._container, "chat_turns", None)
        finish_reason = None
        approval_tasks: set[asyncio.Task[None]] = set()
        stderr_chunks: list[bytes] = []

        async def drain_stderr() -> None:
            if process.stderr is None:
                return
            total = 0
            while data := await process.stderr.read(1024):
                if total < 4096:
                    stderr_chunks.append(data)
                    total += len(data)

        stderr_task = asyncio.create_task(drain_stderr(), name=f"sdk-stderr-{run_id}")

        async def send_stdin(payload: dict[str, Any]) -> None:
            if process.stdin is None or process.stdin.is_closing():
                return
            line = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
            async with stdin_lock:
                if process.stdin.is_closing():
                    return
                process.stdin.write(line)
                with contextlib.suppress(BrokenPipeError, ConnectionResetError, OSError):
                    await process.stdin.drain()

        async def handle_approval(data: dict[str, Any]) -> None:
            req_id = str(data.get("id") or "")
            if not req_id:
                return
            try:
                allow, reason = await evaluate_sdk_approval(
                    self._container,
                    runtime_id=self.runtime_id,
                    run_id=run_id,
                    mode=launch.permission_mode,
                    payload=data,
                )
            except Exception:  # noqa: BLE001 - fail-closed
                allow, reason = False, "审批服务异常，已拒绝"
            await send_stdin(
                {
                    "type": "approval_response",
                    "data": {"id": req_id, "allow": allow, "reason": reason},
                }
            )

        async def record_usage(data: dict[str, Any]) -> None:
            billing = getattr(self._container, "billing", None)
            if billing is None:
                return
            try:
                await billing.record_step(
                    run_id=run_id,
                    model=launch.model,
                    runtime_id=self.runtime_id,
                    input_tokens=int(data.get("input_tokens") or 0),
                    output_tokens=int(data.get("output_tokens") or 0),
                    cache_read_tokens=int(data.get("cache_read_tokens") or 0),
                )
            except Exception:  # noqa: BLE001
                logger.warning("记录 SDK 用量失败 run=%s", run_id, exc_info=True)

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

        async def publish_tool_output(
            run_id: str, data: dict[str, Any], literals: tuple[str, ...]
        ) -> None:
            """命令 stdout 增量：转成任务流事件并刷新空闲计时。

            不走 `event_output`：增量包不是统一事件词表里的类型，进 Run 事件队列只会
            挤占容量；但它是真实进展，必须刷新看护器的空闲计时，否则长命令会被误判超时。
            只给 output 打码，`call_id` 原样保留（转发层按它把片段拼回同一条命令）。
            """
            call_id = str(data.get("call_id") or "")
            output = data.get("output")
            if not call_id or not isinstance(output, str) or not output:
                return
            await self._container.bus.publish(
                Events.DSH_EVENT,
                {
                    "run_id": run_id,
                    "event_type": TOOL_OUTPUT_PACKET,
                    "runtime_id": self.runtime_id,
                    "call_id": call_id,
                    "output": redact_assistant_text(literals, output),
                },
            )
            await self._supervisor.note_output(
                run_id, {"event_type": TOOL_OUTPUT_PACKET, "runtime_id": self.runtime_id}
            )

        async def flush_pending() -> None:
            for kind, tail in list(pending.items()):
                pending[kind] = ""
                cleaned = redact_assistant_text(literals, tail)
                if cleaned:
                    await event_output(kind, {"text": cleaned})

        try:
            assert process.stdin is not None and process.stdout is not None
            async with stdin_lock:
                process.stdin.write(request)
                await process.stdin.drain()
            while raw := await process.stdout.readline():
                if self._supervisor.is_settled(run_id):
                    break
                packet = json.loads(raw)
                kind, data = packet["type"], packet["data"]
                if kind == "error":
                    # 终态包：worker 已给出真实失败原因，继续等进程退出只会把错误拖成 idle 超时
                    error = redact_assistant_text(literals, str(data.get("message", ""))) or error
                    break
                if kind == "result":
                    result = data if isinstance(data, dict) else {}
                    break
                if kind == "approval_request":
                    await self._supervisor.note_output(
                        run_id, {"event_type": "approval_request", "runtime_id": self.runtime_id}
                    )
                    task = asyncio.create_task(
                        handle_approval(data if isinstance(data, dict) else {}),
                        name=f"sdk-approval-{run_id}",
                    )
                    approval_tasks.add(task)
                    task.add_done_callback(approval_tasks.discard)
                elif (
                    kind == "followup_interrupt_ready" and self.runtime_id == "codex" and chat_turns
                ):
                    chat_turns.followup_interrupts[run_id] = lambda: send_stdin(
                        {"type": "yield_to_followup"}
                    )
                elif kind == "context_window" and self.runtime_id == "codex":
                    thread_id = data.get("thread_id") if isinstance(data, dict) else None
                    values = data.get("values") if isinstance(data, dict) else None
                    if isinstance(thread_id, str) and isinstance(values, dict):
                        try:
                            await record_codex_window(
                                self._container, launch, thread_id, values, sdk=True
                            )
                        except Exception:
                            logger.warning(
                                "无法保存 Codex SDK 上下文读数 run=%s", run_id, exc_info=True
                            )
                elif kind == "usage" and isinstance(data, dict):
                    await record_usage(data)
                elif kind == "progress":
                    # 工具过程输出等"有动静但还不是最终事件"的进展：只刷新空闲计时，不投影给 UI
                    await self._supervisor.note_output(
                        run_id, {"event_type": "progress", "runtime_id": self.runtime_id}
                    )
                elif kind == TOOL_OUTPUT_PACKET:
                    # 命令 stdout 增量：只进任务流（同一 call_id 追加），不进 Run 事件队列，
                    # 否则一帧一个事件会把 128 条的队列冲爆并拖慢收尾。
                    await publish_tool_output(run_id, data, literals)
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
            if not self._supervisor.is_settled(run_id) and result is not None:
                await flush_pending()
                text = redact_assistant_text(literals, str(result.get("text") or "".join(chunks)))
                session = result.get("session_id")
                if isinstance(session, str) and redact_assistant_text(literals, session) == session:
                    try:
                        _write_session(session_file, session, run_id)
                    except OSError:
                        logger.warning("SDK 会话无法保存 run=%s", run_id)
                if (
                    self.runtime_id == "codex"
                    and result.get("finish_reason") == "followup_interrupt"
                ):
                    status = DshRunStatus.CANCELLED
                    finish_reason = "followup_interrupt"
                else:
                    status = DshRunStatus.COMPLETED
        except Exception:
            logger.warning("SDK 事件读取失败 run=%s runtime=%s", run_id, self.runtime_id)
        finally:
            if chat_turns is not None:
                chat_turns.followup_interrupts.pop(run_id, None)
            for task in list(approval_tasks):
                task.cancel()
            if approval_tasks:
                # 等审批任务真正收尾：否则它可能在 stdin 关闭后继续写，收尾顺序不确定
                await asyncio.gather(*approval_tasks, return_exceptions=True)
            if process.stdin is not None and not process.stdin.is_closing():
                with contextlib.suppress(OSError):
                    process.stdin.close()
            try:
                # 先等 worker 自己退出（结果/错误包之后通常几十毫秒），超时才 SIGKILL
                with contextlib.suppress(asyncio.TimeoutError, TimeoutError):
                    await asyncio.wait_for(process.wait(), timeout=1)
                await self._stop(process)
            except Exception:
                # 清理失败也必须落终态，不能把已收到的真实错误拖成 idle 超时
                logger.warning("SDK 工作进程清理失败 run=%s", run_id, exc_info=True)
            if finish_reason == "followup_interrupt" and (
                process.returncode is None or is_group_alive(process.pid)
            ):
                status = DshRunStatus.FAILED
                finish_reason = None
                error = "Codex SDK 旧轮次尚未退出"
            with contextlib.suppress(Exception):
                await asyncio.wait_for(stderr_task, timeout=1.0)
            if status != DshRunStatus.COMPLETED and stderr_chunks:
                stderr_tail = redact_assistant_text(
                    literals, b"".join(stderr_chunks).decode("utf-8", errors="replace")
                ).strip()
                if stderr_tail:
                    logger.warning(
                        "SDK worker stderr run=%s runtime=%s: %s",
                        run_id,
                        self.runtime_id,
                        stderr_tail[-500:],
                    )
            await revoke_run_mcp_token(self._container, mcp_token_id)
            try:
                await self._supervisor.finish(
                    run_id,
                    status,
                    final_response=text or "".join(chunks),
                    error=error if status == DshRunStatus.FAILED else None,
                    finish_reason=finish_reason,
                )
            finally:
                offer(None)
                self._supervisor.release(run_id)
