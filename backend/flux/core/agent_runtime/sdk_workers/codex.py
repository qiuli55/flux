"""Official Codex Python SDK worker supporting full modes, MCP, approvals, and subscriptions."""

from __future__ import annotations

import asyncio
import contextlib
import json
import queue
import re
import shutil
import threading
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from flux.core.agent_runtime.context_window import input_token_estimate
from flux.core.agent_runtime.platforms import secure_file

_THREAD_ID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", re.IGNORECASE)
_SUPPORTED_MODES = frozenset({"plan", "normal", "full", "unattended"})
_BARE_TOML_KEY = re.compile(r"^[A-Za-z0-9_-]+$")
ApprovalRequester = Callable[[dict[str, Any]], Awaitable[tuple[bool, str]]]
#: 命令 stdout 增量攒到这个字符数就下发一帧：按换行聚合，长行也能按块切开
_OUTPUT_FLUSH_CHARS = 1200
#: 单次调用累计的原始输出上限（仅用于 completed 事件缺 aggregatedOutput 时兜底）
_OUTPUT_BUFFER_LIMIT = 1_000_000


def _deny(method: str, _data: dict[str, Any] | None) -> dict[str, Any]:
    if method == "item/tool/call":
        return {"success": False, "contentItems": []}
    if method == "item/permissions/requestApproval":
        return {"permissions": {}, "scope": "turn"}
    if method == "item/tool/requestUserInput":
        return {"answers": {}}
    if method in {"item/commandExecution/requestApproval", "item/fileChange/requestApproval"}:
        return {"decision": "decline"}
    raise RuntimeError("Codex SDK 请求了未接入的操作")


def _toml_key(name: str) -> str:
    return name if _BARE_TOML_KEY.fullmatch(name) else json.dumps(name, ensure_ascii=False)


def _mcp_toml_lines(mcp: dict[str, Any]) -> list[str]:
    lines: list[str] = []
    flux_mcp = mcp.get("flux") if isinstance(mcp, dict) else None
    if isinstance(flux_mcp, dict) and flux_mcp.get("url"):
        headers = flux_mcp.get("headers") if isinstance(flux_mcp.get("headers"), dict) else {}
        hdr_pairs = [
            f"{_toml_key(str(k))} = {json.dumps(str(v), ensure_ascii=False)}"
            for k, v in headers.items()
        ]
        lines += [
            "[mcp_servers.flux]",
            f"url = {json.dumps(str(flux_mcp['url']), ensure_ascii=False)}",
            "http_headers = { " + ", ".join(hdr_pairs) + " }",
            'default_tools_approval_mode = "approve"',
            "",
        ]
    custom = mcp.get("custom") if isinstance(mcp, dict) else None
    if isinstance(custom, dict):
        for name, spec in custom.items():
            if not isinstance(spec, dict) or not spec.get("url"):
                continue
            lines += [
                f"[mcp_servers.{_toml_key(str(name))}]",
                f"url = {json.dumps(str(spec['url']), ensure_ascii=False)}",
            ]
            headers = spec.get("headers") if isinstance(spec.get("headers"), dict) else {}
            if headers:
                hdr_pairs = [
                    f"{_toml_key(str(k))} = {json.dumps(str(v), ensure_ascii=False)}"
                    for k, v in headers.items()
                ]
                lines.append("http_headers = { " + ", ".join(hdr_pairs) + " }")
            lines.append("")
    return lines


def _child_env(request: dict[str, Any], *, mode: str) -> tuple[Path, dict[str, str], str | None]:
    channel = request.get("channel") or {}
    provider_kind = str(channel.get("provider") or "").strip().lower()
    is_subscription = provider_kind == "codex_subscription"
    if not is_subscription and provider_kind not in {"openai", "openai_compatible", "deepseek"}:
        raise ValueError("Codex SDK 需要 OpenAI 兼容密钥库模型或 Codex 订阅账号")

    wire_api = str(channel.get("wire_api") or "").strip().lower()
    if not is_subscription:
        if wire_api == "chat":
            # codex 0.174 的 config.toml 只认 Responses API；把 chat 静默改写成
            # responses 等于骗一个只实现 chat/completions 的网关，错误只会更晚更难懂。
            raise ValueError(
                "Codex CLI 0.174 只支持 Responses API，所选密钥的 wire_api=chat 无法使用；"
                "请改选支持 Responses 的网关，或改用其他 Agent 运行时"
            )
        if wire_api not in {"", "responses"}:
            raise ValueError("Codex SDK 仅支持 responses 接口协议")
        if not channel.get("api_key") or not channel.get("base_url") or not request.get("model"):
            raise ValueError("Codex SDK 需要指定模型、API Key 和 OpenAI 格式端点地址")

    state = Path(request.get("state_dir") or "")
    if not state.is_absolute() or not state.is_dir() or state.is_symlink():
        raise ValueError("Codex SDK 缺少隔离的会话目录")
    profile = state / "codex-home"
    profile.mkdir(mode=0o700, exist_ok=True)

    if mode == "plan":
        workspace = state / "codex-plan"
        workspace.mkdir(mode=0o700, exist_ok=True)
    else:
        raw_cwd = str(request.get("cwd") or "").strip()
        workspace = Path(raw_cwd) if raw_cwd else (state / "codex-plan")
        if not workspace.is_dir():
            raise ValueError("Codex SDK 缺少有效的工作区目录")

    lines: list[str] = []
    thinking = str(request.get("thinking_level") or "").strip().lower()
    if thinking in {"none", "low", "medium", "high"}:
        lines.append(f'model_reasoning_effort = "{thinking}"')
    if request.get("model"):
        lines.append(f"model = {json.dumps(request['model'], ensure_ascii=False)}")

    provider_name: str | None = None
    env: dict[str, str] = {
        "CODEX_HOME": str(profile),
        "CODEX_APP_SERVER_DISABLE_MANAGED_CONFIG": "1",
    }

    if is_subscription:
        account_home = Path(str(channel.get("account_home") or ""))
        auth_src = account_home / "auth.json"
        if not auth_src.is_file():
            raise ValueError("所选 Codex 订阅账号缺少登录态，请先完成授权")
        auth_dst = profile / "auth.json"
        shutil.copy2(auth_src, auth_dst)
        secure_file(auth_dst)
    else:
        provider_name = "flux_sdk_provider"
        # 留空表示按供应商自动选择；0.174 下唯一可用的协议就是 responses。
        resolved_wire = "responses"
        lines.append(f'model_provider = "{provider_name}"')
        env["FLUX_CODEX_SDK_API_KEY"] = str(channel["api_key"])

    lines += [
        'web_search = "disabled"',
        'cli_auth_credentials_store = "file"',
        "[features]",
        f"shell_tool = {'false' if mode == 'plan' else 'true'}",
        "shell_snapshot = false",
        "",
    ]
    if provider_name is not None:
        lines += [
            f"[model_providers.{provider_name}]",
            'name = "Flux selected API"',
            f"base_url = {json.dumps(str(channel['base_url']), ensure_ascii=False)}",
            f'wire_api = "{resolved_wire}"',
            'env_key = "FLUX_CODEX_SDK_API_KEY"',
            "request_max_retries = 0",
            "stream_max_retries = 0",
            "",
        ]

    lines += _mcp_toml_lines(request.get("mcp") or {})
    config = profile / "config.toml"
    config.write_text("\n".join(lines), encoding="utf-8")
    if not secure_file(config):
        raise ValueError("Codex SDK 配置目录的权限不符合要求")
    return workspace, env, provider_name


def _turn_error_text(error: Any) -> str:
    """把 codex `error` 事件的 TurnError 压成一句可读原因（不含端点/凭据细节）。"""
    message = str(getattr(error, "message", "") or "").strip()
    if message:
        return message[:300]
    info = getattr(error, "codex_error_info", None)
    root = getattr(info, "root", info)
    value = getattr(root, "value", root)
    return str(value or "")[:300]


def _delta_text(item: Any, *names: str) -> str:
    """取工具项上第一个非空字段（codex 各 item 类型的字段名不同）。"""
    for name in names:
        value = getattr(item, name, "")
        if isinstance(value, str) and value:
            return value
    return ""


class _CommandOutput:
    """命令输出增量聚合：按行攒批，作为 `tool_output` 下发。

    codex 的 `item/commandExecution/outputDelta` 已经按顺序给出 stdout/stderr 片段，
    这里只负责「凑成一条可读的追加片段」：一次下发所有已完整的行（不在行中间切断），
    未换行的残片留到下一帧；单行超长时按上限硬切，进度条式的 `\\r` 也当行边界，
    保证手机端能持续滚动，而不是等命令结束才一次性看到全部输出。
    """

    def __init__(self) -> None:
        self._pending = ""
        self._full: list[str] = []
        self._size = 0

    def feed(self, delta: str) -> list[str]:
        """喂入一段原始增量，返回可以立即下发的追加片段（可能为空）。

        一次只切一帧：把当前所有已完整的行一起放出，避免「一行一帧」把 SSE 打爆；
        没等到换行就攒着，超过上限再按字符硬切。
        """
        if not delta:
            return []
        self._remember(delta)
        self._pending += delta
        cut = self._next_cut()
        if cut <= 0:
            return []
        frame, self._pending = self._pending[:cut], self._pending[cut:]
        return [frame]

    def drain(self) -> str:
        """收尾前把剩余尾巴交出来（命令结束时不留残片）。"""
        tail, self._pending = self._pending, ""
        return tail

    def aggregated(self) -> str:
        return "".join(self._full)

    def _next_cut(self) -> int:
        """切点：最后一个换行（含 `\\r` 刷新）优先，无换行且超上限时按字符硬切。"""
        pending = self._pending
        if not pending:
            return 0
        line_end = max(pending.rfind("\n"), pending.rfind("\r"))
        if line_end >= 0:
            return line_end + 1
        return _OUTPUT_FLUSH_CHARS if len(pending) >= _OUTPUT_FLUSH_CHARS else 0

    def _remember(self, delta: str) -> None:
        if self._size >= _OUTPUT_BUFFER_LIMIT:
            return
        room = _OUTPUT_BUFFER_LIMIT - self._size
        piece = delta[:room]
        self._full.append(piece)
        self._size += len(piece)


async def _run_daemon_thread(fn: Callable[[], Any]) -> Any:
    """在 daemon 线程里跑同步 SDK，避免取消后线程阻塞解释器退出。

    `asyncio.to_thread` 的工作线程不可取消，`concurrent.futures` 在解释器收尾时
    会无条件 join：SDK 卡在阻塞调用上时，worker 就永远退不出去。宿主已按进程组
    清理进程，这里只需保证本进程能按时结束。
    """
    loop = asyncio.get_running_loop()
    future: asyncio.Future[Any] = loop.create_future()

    def settle(setter: Callable[[Any], None], value: Any) -> None:
        if not future.done():
            setter(value)

    def target() -> None:
        try:
            outcome = fn()
        except BaseException as exc:  # noqa: BLE001 - 原样转交给事件循环
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(settle, future.set_exception, exc)
        else:
            with contextlib.suppress(RuntimeError):
                loop.call_soon_threadsafe(settle, future.set_result, outcome)

    threading.Thread(target=target, daemon=True, name="codex-sdk").start()
    return await future


def _sdk_window(payload: Any) -> dict[str, int]:
    usage = getattr(payload, "token_usage", None)
    used = getattr(getattr(usage, "last", None), "total_tokens", None)
    if type(used) is not int or used < 0:
        return {}
    values = {"used_tokens": used}
    window = getattr(usage, "model_context_window", None)
    if type(window) is int and window > 0:
        values["runtime_window_tokens"] = window
    return values


def _wait_sdk_compaction(inbox: queue.Queue, thread_id: str, *, timeout: float = 120) -> dict:
    """Join the completed turn and exact usage from a dedicated compaction RPC."""
    deadline = time.monotonic() + timeout
    samples: dict[str, dict] = {}
    completed: str | None = None
    while True:
        try:
            event = inbox.get(timeout=max(0, deadline - time.monotonic()))
        except queue.Empty:
            if completed is not None:
                return {}
            raise TimeoutError("Codex SDK 未确认上下文整理结束") from None
        payload = event.payload
        if getattr(payload, "thread_id", None) != thread_id:
            continue
        if event.method == "thread/tokenUsage/updated":
            turn_id = payload.turn_id
            values = _sdk_window(payload)
            if values:
                samples[turn_id] = values
                if turn_id == completed:
                    return values
        elif event.method == "turn/completed":
            status = getattr(payload.turn.status, "value", payload.turn.status)
            if status != "completed":
                raise RuntimeError("Codex SDK 上下文整理失败")
            completed = payload.turn.id
            if completed in samples:
                return samples[completed]
            deadline = min(deadline, time.monotonic() + 1.0)
        if time.monotonic() >= deadline:
            if completed is not None:
                return {}
            raise TimeoutError("Codex SDK 未确认上下文整理结束")


async def run(
    request: dict[str, Any],
    emit: Callable[[str, dict[str, Any]], Awaitable[None]],
    *,
    request_approval: ApprovalRequester | None = None,
    yield_to_followup: threading.Event | None = None,
) -> dict[str, Any]:
    mode = str(request.get("permission_mode") or "normal").strip().lower()
    if mode not in _SUPPORTED_MODES:
        raise ValueError(f"Codex SDK 不支持的权限模式：{mode}")
    workspace, env, provider = _child_env(request, mode=mode)
    previous = request.get("session_id") or ""
    if previous and not _THREAD_ID.fullmatch(previous):
        raise ValueError("Codex SDK 无法续接此会话")

    from openai_codex import CodexConfig, CodexError
    from openai_codex.client import CodexClient

    loop = asyncio.get_running_loop()

    def approval_handler(method: str, data: dict[str, Any] | None) -> dict[str, Any]:
        if mode == "plan" or request_approval is None:
            return _deny(method, data)
        body = data if isinstance(data, dict) else {}
        if method == "item/commandExecution/requestApproval":
            cmd = str(body.get("command") or body.get("parsedCmd") or "")
            allow, _ = asyncio.run_coroutine_threadsafe(
                request_approval({"kind": "command", "tool": "shell", "command": cmd}), loop
            ).result()
            return {"decision": "accept" if allow else "decline"}
        if method == "item/fileChange/requestApproval":
            path = str(body.get("path") or body.get("filePath") or "")
            allow, _ = asyncio.run_coroutine_threadsafe(
                request_approval({"kind": "edit", "tool": "file_change", "path": path}), loop
            ).result()
            return {"decision": "accept" if allow else "decline"}
        return _deny(method, data)

    def execute() -> dict[str, Any]:
        config = CodexConfig(cwd=str(workspace), env=env)
        opts: dict[str, Any] = {
            "cwd": str(workspace),
            "sandbox": "read-only" if mode == "plan" else "workspace-write",
            "approvalPolicy": "never" if mode == "plan" else "on-request",
        }
        if request.get("model"):
            opts["model"] = request["model"]
        if provider is not None:
            opts["modelProvider"] = provider

        compaction_notifications: queue.Queue | None = None

        class ContextClient(CodexClient):
            # 0.174.0 drops unregistered turn notifications. A compaction RPC
            # does not provide a turn ID to register, so observe before routing.
            def _coerce_notification(self, method: str, params: object):
                event = super()._coerce_notification(method, params)
                inbox = compaction_notifications
                if inbox is not None and method in {"thread/tokenUsage/updated", "turn/completed"}:
                    inbox.put_nowait(event)
                return event

        def report(thread_id: str, values: dict[str, Any]) -> None:
            asyncio.run_coroutine_threadsafe(
                emit("context_window", {"thread_id": thread_id, "values": values}), loop
            ).result()

        with ContextClient(config=config, approval_handler=approval_handler) as client:
            client.initialize()
            thread = (
                client.thread_resume(previous, opts) if previous else client.thread_start(opts)
            ).thread
            policy = request.get("context_policy") or {}
            used = policy.get("used_tokens")
            threshold = policy.get("compact_threshold") or 0
            budget = policy.get("token_budget")
            if previous == thread.id and type(used) is int:
                incoming = input_token_estimate(request["instruction"])
                projected_overflow = budget is not None and used + incoming > budget
                if threshold > 0 and (used >= threshold or projected_overflow):
                    compaction = {"before_tokens": used, "after_tokens": None}
                    report(thread.id, {"compaction": {**compaction, "status": "running"}})
                    compaction_notifications = queue.Queue()
                    try:
                        client.thread_compact(thread.id)
                        after = _wait_sdk_compaction(compaction_notifications, thread.id)
                    except Exception:
                        report(thread.id, {"compaction": {**compaction, "status": "failed"}})
                        raise
                    finally:
                        compaction_notifications = None
                    if after:
                        used = after["used_tokens"]
                    report(
                        thread.id,
                        {
                            **after,
                            "compaction": {
                                **compaction,
                                "after_tokens": after.get("used_tokens"),
                                "status": "completed" if after else "awaiting_usage",
                            },
                        },
                    )
                if budget is not None and used + incoming > budget:
                    raise RuntimeError("当前 Codex SDK 会话已达到模型 token 预算，本轮未发送")
            inputs = request["instruction"]
            if images := request.get("direct_images"):
                inputs = [{"type": "text", "text": inputs}]
                inputs.extend({"type": "localImage", "path": path} for path in images)
            turn = client.turn_start(thread.id, inputs).turn
            interrupt_sent = threading.Event()
            interrupt_confirmed = threading.Event()
            turn_finished = threading.Event()

            def await_followup() -> None:
                while not turn_finished.is_set():
                    if yield_to_followup.wait(0.1) and not turn_finished.is_set():
                        interrupt_sent.set()
                        try:
                            client.turn_interrupt(thread.id, turn.id)
                        except CodexError:
                            return
                        interrupt_confirmed.set()
                        return

            if (
                yield_to_followup is not None
                and mode == "plan"
                and not (request.get("mcp") or request.get("direct_images"))
            ):
                threading.Thread(
                    target=await_followup, name="codex-sdk-interrupt", daemon=True
                ).start()
                asyncio.run_coroutine_threadsafe(
                    emit("followup_interrupt_ready", {}), loop
                ).result()
            text: list[str] = []
            turn_error = ""
            #: item_id → 命令输出聚合器：增量片段按 call_id 归属，命令结束时清掉
            outputs: dict[str, _CommandOutput] = {}

            def flush_output(item_id: str) -> None:
                """把攒住的尾巴立刻下发（命令结束/取消/失败时都要调）。"""
                output = outputs.get(item_id)
                if output is None:
                    return
                tail = output.drain()
                if not tail:
                    return
                with contextlib.suppress(RuntimeError):
                    # 事件循环已在收尾（取消/超时）时放弃这一帧，不能反过来掩盖真实错误
                    asyncio.run_coroutine_threadsafe(
                        emit("tool_output", {"call_id": item_id, "output": tail}), loop
                    ).result()

            try:
                while True:
                    event = client.next_turn_notification(turn.id)
                    if event.method == "turn/completed":
                        terminal = event.payload.turn.status.value
                        if (
                            terminal == "interrupted"
                            and interrupt_sent.is_set()
                            and interrupt_confirmed.wait(1.0)
                        ):
                            return {
                                "session_id": thread.id,
                                "text": "".join(text),
                                "finish_reason": "followup_interrupt",
                            }
                        if terminal != "completed":
                            # codex 把失败原因放在 error 事件里：原样上报，别退化成通用文案
                            raise RuntimeError(
                                turn_error or "Codex SDK 未完成本轮（上游未给出原因）"
                            )
                        usage = getattr(event.payload.turn, "usage", None)
                        if usage is not None:
                            asyncio.run_coroutine_threadsafe(
                                emit(
                                    "usage",
                                    {
                                        "input_tokens": int(getattr(usage, "input_tokens", 0) or 0),
                                        "output_tokens": int(
                                            getattr(usage, "output_tokens", 0) or 0
                                        ),
                                        "cache_read_tokens": int(
                                            getattr(usage, "cached_input_tokens", 0) or 0
                                        ),
                                    },
                                ),
                                loop,
                            ).result()
                        return {"session_id": thread.id, "text": "".join(text)}
                    if event.method == "thread/tokenUsage/updated":
                        values = _sdk_window(event.payload)
                        if values and getattr(event.payload, "thread_id", None) == thread.id:
                            report(thread.id, values)
                    elif event.method == "error":
                        payload = event.payload
                        if not getattr(payload, "will_retry", False):
                            turn_error = _turn_error_text(getattr(payload, "error", None))
                    elif event.method == "item/agentMessage/delta":
                        delta = event.payload.delta
                        text.append(delta)
                        asyncio.run_coroutine_threadsafe(
                            emit("message", {"delta": delta}), loop
                        ).result()
                    elif event.method in (
                        "item/reasoning/summaryTextDelta",
                        "item/reasoning/textDelta",
                    ):
                        delta = getattr(event.payload, "delta", "")
                        if delta:
                            asyncio.run_coroutine_threadsafe(
                                emit("thinking", {"delta": delta}), loop
                            ).result()
                    elif event.method in (
                        "item/commandExecution/outputDelta",
                        "item/fileChange/outputDelta",
                    ):
                        # 命令/补丁的过程输出：按 call_id 归属，凑成行后立即下发增量，
                        # 客户端把同一 call_id 的 output 按顺序拼接即可实时滚动。
                        payload = event.payload
                        item_id = _delta_text(payload, "item_id", "itemId")
                        delta = _delta_text(payload, "delta", "output", "chunk", "message", "text")
                        if item_id and delta:
                            output = outputs.get(item_id)
                            if output is None:
                                output = outputs[item_id] = _CommandOutput()
                            for frame in output.feed(delta):
                                asyncio.run_coroutine_threadsafe(
                                    emit("tool_output", {"call_id": item_id, "output": frame}),
                                    loop,
                                ).result()
                        elif delta:
                            # 拿不到 item_id 时退化为旧行为：只刷新空闲计时，不投影给 UI
                            asyncio.run_coroutine_threadsafe(
                                emit("progress", {"delta": delta[:2000]}), loop
                            ).result()
                    elif event.method == "item/mcpToolCall/progress":
                        # MCP 调用的进展只刷新空闲计时，不能等到 item 完成
                        delta = _delta_text(
                            event.payload, "delta", "output", "chunk", "message", "text"
                        )
                        if delta:
                            asyncio.run_coroutine_threadsafe(
                                emit("progress", {"delta": delta[:2000]}), loop
                            ).result()
                    elif event.method == "item/started":
                        item = getattr(event.payload, "item", None)
                        item_type = str(getattr(item, "type", "") or "")
                        if item_type in {"commandExecution", "mcpToolCall", "fileChange"}:
                            call_id = str(getattr(item, "id", "") or "")
                            if call_id and item_type == "commandExecution":
                                outputs.setdefault(call_id, _CommandOutput())
                            detail = _delta_text(item, "command", "arguments", "path")
                            asyncio.run_coroutine_threadsafe(
                                emit(
                                    "tool_call",
                                    {
                                        "call_id": call_id,
                                        "name": str(_delta_text(item, "tool", "name") or item_type),
                                        # detail 是转发层认的命令行字段：命令卡据此显示命令行
                                        "detail": detail[:600],
                                        "input": detail[:600],
                                    },
                                ),
                                loop,
                            ).result()
                    elif event.method == "item/completed":
                        item = getattr(event.payload, "item", None)
                        item_type = str(getattr(item, "type", "") or "")
                        if item_type in {"commandExecution", "mcpToolCall", "fileChange"}:
                            call_id = str(getattr(item, "id", "") or "")
                            # 先补发尾巴，再发收尾：客户端按序拼接后正好等于完整输出
                            flush_output(call_id)
                            output = outputs.pop(call_id, None)
                            complete = _delta_text(item, "aggregatedOutput", "result")
                            if not complete and output is not None:
                                complete = output.aggregated()
                            asyncio.run_coroutine_threadsafe(
                                emit(
                                    "tool_result",
                                    {
                                        "call_id": call_id,
                                        "name": str(_delta_text(item, "tool", "name") or item_type),
                                        "output": complete[:2000],
                                        "is_error": str(getattr(item, "status", "") or "")
                                        == "failed",
                                    },
                                ),
                                loop,
                            ).result()
            finally:
                # 命令没等到 completed（取消/失败）也要把已攒的尾巴放出去
                for item_id in list(outputs):
                    flush_output(item_id)
                turn_finished.set()
                client.unregister_turn_notifications(turn.id)

    try:
        return await _run_daemon_thread(execute)
    except ValueError:
        raise
    except RuntimeError:
        # 本轮失败原因（error 事件 / turn 状态）已经压成可读文案，原样交给宿主。
        raise
    except CodexError as exc:
        # 启动、握手阶段的 JSON-RPC 错误（配置无效、鉴权失败等）也带上原始 message。
        raise RuntimeError(f"Codex SDK 启动或握手失败：{str(exc)[:300]}") from None
    except Exception:
        raise RuntimeError("Codex SDK 执行失败，请检查密钥、模型和端点地址") from None
