"""任务对话的实时事件流（SSE 的进程内广播层）。

只承载"正在发生"的增量：助手回复的分段文本、Agent 运行中的工具/文本事件、
Run 起止。最终消息仍以 task_messages 表为唯一真相源——进程重启丢缓冲不会丢数据，
客户端重连后先按 `after_seq` 补能补到的增量，再拉一次消息列表即可对齐。

事件序号按任务单调递增，供 `Last-Event-ID` / `after_seq` 续传。
"""

from __future__ import annotations

import asyncio
import json
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from flux.core.agent_runtime.trace import RunTraceRecorder, classify_tool, extract_paths
from flux.core.context.ingest import ContextIngestor
from flux.core.context.projection import safe_cut
from flux.core.context.redact import redact
from flux.core.event.bus import EventBus, Events
from flux.enums import StepKind, StepStatus
from flux.logging import get_logger

logger = get_logger(__name__)

#: 每个任务保留的增量事件条数：只用于短暂断线续传，不追求完整历史
BUFFER_LIMIT = 500
#: SSE 心跳间隔（秒）：反向代理与移动网络会把长时间静默的连接掐掉
HEARTBEAT_SECONDS = 15.0
#: Run 终态事件：收到后解除 run → task 绑定，避免映射表无限增长
TERMINAL_RUN_EVENTS = (
    Events.DSH_RUN_COMPLETED,
    Events.DSH_RUN_FAILED,
    Events.DSH_RUN_CANCELLED,
    Events.DSH_RUN_TIMEOUT,
    Events.DSH_RUN_INTERRUPTED,
)
#: 工具输出进 SSE 的展示上限：完整输出可能几十 MB，手机端只需要看个大概
OUTPUT_LIMIT = 4000
#: 工具命令行/参数的展示上限
DETAIL_LIMIT = 1200
#: 增量输出为跨帧密钥暂缓的尾巴上限：超过后强制放出（保留少量尾部），
#: 否则一条超长的 base64 行会让「逐行滚动」退化成「命令结束才出现」。
TOOL_OUTPUT_HOLD_LIMIT = 4096
#: 强制放出时保留的尾部字符数：跨帧密钥只可能落在切点附近
TOOL_OUTPUT_TAIL_KEEP = 512
#: 增量输出事件：worker 只带 call_id + output，同一 call_id 按顺序拼接
INCREMENTAL_TOOL_EVENTS = frozenset({"tool_output"})
#: 增量累计下发上限：收尾快照按 `_clip` 截到 `OUTPUT_LIMIT`（超长时末尾换成「…」），
#: 增量留出 2 个字符余量，快照才一定以增量前缀开头，客户端按「快照替换」合并不会重复拼接。
TOOL_OUTPUT_STREAM_LIMIT = OUTPUT_LIMIT - 2
#: PEM 起止标记：与 `projection` 同口径；私钥块跨行，不能按换行切帧
_PEM_BEGIN = "-----BEGIN "
_PEM_END = "-----END "
#: 正文分块兜底：所有 runtime 都已原生逐 token 流式（base.RUNTIME_NATIVE_STREAMING），
#: 正常情况这里不会触发；只有 runtime 意外吐出整段正文时才按节奏摊开，避免手机端
#: 「一下子蹦出全部文字」。触发时会打 warning，提醒该 runtime 的增量通道退化了。
TEXT_CHUNK_MIN_CHARS = 60
TEXT_CHUNK_PARTS = 24
TEXT_CHUNK_INTERVAL = 0.045


@dataclass(frozen=True)
class TaskStreamEvent:
    """一条任务增量事件；seq 在同一任务内单调递增。"""

    seq: int
    type: str
    data: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"seq": self.seq, "type": self.type, "data": self.data}


class TaskStreamHub:
    """按任务广播增量事件，并保留最近若干条供断线续传。"""

    def __init__(self, limit: int = BUFFER_LIMIT) -> None:
        self._limit = limit
        self._buffers: dict[str, deque[TaskStreamEvent]] = {}
        self._subscribers: dict[str, set[asyncio.Queue[TaskStreamEvent]]] = {}
        self._seq: dict[str, int] = {}
        #: run_id → task_id：运行事件只带 run_id，转发到任务流前要换算出对话
        self._run_tasks: dict[str, str] = {}
        #: 分块推送的排队任务：同任务后续事件必须等它推完，seq 顺序才不乱
        self._paced: dict[str, asyncio.Task[None]] = {}

    def bind_run(self, run_id: str, task_id: str) -> None:
        self._run_tasks[run_id] = str(task_id)

    def unbind_run(self, run_id: str) -> None:
        self._run_tasks.pop(run_id, None)

    def task_for_run(self, run_id: str) -> str | None:
        return self._run_tasks.get(run_id)

    async def publish(
        self, task_id: Any, type: str, data: dict[str, Any] | None = None
    ) -> TaskStreamEvent:
        key = str(task_id)
        # 分块还没推完就来了终态事件（例如 run_finished）：先等它，避免正文被跳过后整段出现
        await self._settle_paced(key)
        return await self._emit(key, type, dict(data or {}))

    async def publish_paced(
        self,
        task_id: Any,
        type: str,
        data: dict[str, Any],
        chunks: list[str],
        *,
        interval: float,
    ) -> None:
        """把一次性的长正文按块摊开发布，客户端才能看到"逐段生成"。

        SSE 是单向广播，没法慢放已经发出的帧，所以这里用后台任务按节奏补发，
        其它事件（run_finished 等）在 `publish` 里会先等这批分块推完再入队。
        """
        if not chunks:
            return
        key = str(task_id)
        previous = self._paced.get(key)

        async def run() -> None:
            if previous is not None and not previous.done():
                try:
                    await previous
                except asyncio.CancelledError:
                    raise
                except Exception:  # noqa: BLE001 - 上一批失败不该连坐本批
                    logger.exception("上一批正文分块推送失败 task=%s", key)
            try:
                for chunk in chunks:
                    await self._emit(key, type, {**data, "text": chunk})
                    await asyncio.sleep(interval)
            finally:
                if self._paced.get(key) is asyncio.current_task():
                    self._paced.pop(key, None)

        self._paced[key] = asyncio.create_task(run())

    async def _settle_paced(self, key: str) -> None:
        task = self._paced.get(key)
        if task is None or task.done():
            return
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - 分块失败不阻塞后续事件
            logger.exception("正文分块推送失败 task=%s", key)

    async def _emit(self, key: str, type: str, data: dict[str, Any]) -> TaskStreamEvent:
        seq = self._seq.get(key, 0) + 1
        self._seq[key] = seq
        event = TaskStreamEvent(seq=seq, type=type, data=data)
        self._buffers.setdefault(key, deque(maxlen=self._limit)).append(event)
        for queue in list(self._subscribers.get(key, ())):
            queue.put_nowait(event)
        return event

    def poll(self, task_id: Any, *, after_seq: int = 0) -> list[TaskStreamEvent]:
        """一次取回 `after_seq` 之后的缓冲事件（账号云中转不支持 SSE 时轮询用）。"""
        key = str(task_id)
        return [event for event in list(self._buffers.get(key, ())) if event.seq > after_seq]

    async def stream(
        self, task_id: Any, *, after_seq: int = 0
    ) -> AsyncIterator[TaskStreamEvent | None]:
        """先补历史再等增量；`None` 表示该发心跳了。"""
        key = str(task_id)
        queue: asyncio.Queue[TaskStreamEvent] = asyncio.Queue()
        # 先订阅再回放：回放期间的发布直接进队列，不会漏事件
        self._subscribers.setdefault(key, set()).add(queue)
        try:
            for event in list(self._buffers.get(key, ())):
                if event.seq > after_seq:
                    yield event
            while True:
                try:
                    yield await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_SECONDS)
                except asyncio.TimeoutError:
                    yield None
        finally:
            subscribers = self._subscribers.get(key)
            if subscribers is not None:
                subscribers.discard(queue)
                if not subscribers:
                    self._subscribers.pop(key, None)


class TaskStreamRelay:
    """把运行事件总线上的 Agent 事件转成任务流事件。"""

    def __init__(
        self,
        hub: TaskStreamHub,
        recorder: RunTraceRecorder | None = None,
        ingestor: ContextIngestor | None = None,
        literals: Sequence[str] = (),
        on_run_terminal: Callable[[str], Awaitable[None]] | None = None,
    ) -> None:
        self._hub = hub
        #: Run 终态清理（可选）：关闭 Agent 浏览器会话、作废桌面分享，避免 Run 结束后仍可控制。
        self._terminal_cleanup = on_run_terminal
        #: 可控脱敏字面量清单（`FLUX_REDACTION_LITERALS`）：与上下文摄入 / 终端同口径，
        #: 无前缀、低熵的短密钥只能靠它精确命中。默认空清单，行为与只走默认规则一致。
        self._literals = tuple(literals)
        #: 执行轨迹记录器：把思考/命令增量合并后落库，供任务详情回看（可选装配，单测可省）
        self._recorder = recorder
        #: 上下文摄入：runtime 原生工具/命令不经过 Flux MCP，只能从这里补进 step 日志
        self._ingestor = ingestor
        #: 已摄入的 tool 收尾事件：同一 call_id 只写一条 step（流式/重复上报很常见）
        self._ingested_tools: dict[str, set[str]] = {}
        #: 增量 stdout 的跨帧暂缓尾巴：run_id → call_id → 尚未放出的原文（防密钥被拆帧）
        self._tool_tails: dict[str, dict[str, str]] = {}
        #: 已下发的增量字符数：run_id → call_id → 累计长度。增量总量封顶在展示上限内，
        #: 收尾的裁剪快照才一定以增量前缀开头，客户端按快照替换不会重复拼接。
        self._tool_emitted: dict[str, dict[str, int]] = {}

    def attach(self, bus: EventBus) -> None:
        bus.subscribe(Events.DSH_EVENT, self._on_runtime_event)
        bus.subscribe(Events.WORKSPACE_CHANGED, self._on_workspace_changed)
        for event in TERMINAL_RUN_EVENTS:
            bus.subscribe(event, self._on_run_terminal)

    async def _on_workspace_changed(self, _event: str, body: dict[str, Any]) -> None:
        task_id = body.get("task_id")
        if task_id:
            await self._hub.publish(
                task_id,
                "workspace_changed",
                {
                    "change_id": body["change_id"],
                    "status": body["to"],
                },
            )

    async def _on_runtime_event(self, event: str, body: dict[str, Any]) -> None:
        run_id = body.get("run_id")
        if not isinstance(run_id, str) or not run_id:
            return
        task_id = self._hub.task_for_run(run_id)
        if task_id is None:
            return
        event_type = str(body.get("event_type") or body.get("method") or "")
        if event_type in INCREMENTAL_TOOL_EVENTS:
            await self._publish_tool_delta(task_id, run_id, body)
            return
        payload = _event_payload(body, event_type, literals=self._literals)
        # 心跳/用量类事件不推给手机端：时间线只收思考、命令、正文、错误
        if not payload:
            return
        data = {"run_id": run_id, "event_type": event_type, **payload}
        if self._recorder is not None:
            # 轨迹先记账再推流：SSE 阻塞或客户端不在线都不影响历史可回看
            self._recorder.record(run_id, task_id, payload)
        if self._ingestor is not None and payload.get("kind") == "tool":
            await self._ingest_tool(run_id, event_type, payload)
        if payload.get("kind") == "tool" and _is_tool_completion(event_type, payload):
            # 收尾前先把增量尾巴放出去：收尾快照（已 strip/裁剪）以增量前缀开头，
            # 客户端按「快照替换」合并时不会重复拼接
            call_id = str(payload.get("call_id") or "")
            await self._flush_tool_tail(task_id, run_id, call_id)
            self._tool_emitted.get(run_id, {}).pop(call_id, None)
        text = payload.get("text") or ""
        if payload.get("kind") == "text" and len(text) >= TEXT_CHUNK_MIN_CHARS:
            # 兜底：整段正文按节奏摊开（所有 runtime 都该走原生增量，走到这里说明退化了）
            logger.warning(
                "runtime 未提供原生增量，正文按分段回放 run=%s runtime=%s chars=%d",
                run_id,
                body.get("runtime_id"),
                len(text),
            )
            await self._hub.publish_paced(
                task_id,
                "run_event",
                {key: value for key, value in data.items() if key != "text"},
                _split_text(text),
                interval=TEXT_CHUNK_INTERVAL,
            )
            return
        await self._hub.publish(task_id, "run_event", data)

    async def _publish_tool_delta(self, task_id: str, run_id: str, body: dict[str, Any]) -> None:
        """把命令 stdout 增量转成同 call_id 的追加事件（kind=tool，status=running）。

        增量片段可能把密钥拆到两帧里，所以按 `safe_cut` 暂缓尾巴：完整令牌/字面量
        出现后再整段打码放出。换行是额外允许的切点（令牌不跨行），否则「打一行等 30 秒」
        的命令会迟迟看不到输出。只有超长且始终没有安全边界（进度条式长行）时才强制
        放出——保留末尾一小段继续暂缓，宁可极端情况多放几个字符，也不让滚动卡住。

        累计下发量封顶在展示上限 `OUTPUT_LIMIT` 内：超长命令只推送开头这一段，
        收尾的裁剪快照因此一定以增量前缀开头，客户端按快照替换时不会重复拼接。
        到上限后剩余的增量直接丢弃（收尾快照仍给出完整输出的前段）。

        这条路径不写轨迹、不做上下文摄入：收尾事件仍走原来的归一化与记账，
        轨迹里一条命令依旧只有一条 step。
        """
        call_id = str(body.get("call_id") or "")
        chunk = body.get("output")
        if not call_id or not isinstance(chunk, str) or not chunk:
            return
        emitted = self._tool_emitted.setdefault(run_id, {})
        if emitted.get(call_id, 0) >= TOOL_OUTPUT_STREAM_LIMIT:
            # 已到展示上限：不再推送（收尾快照会给出完整输出的前段），客户端不会重复拼接
            return
        tails = self._tool_tails.setdefault(run_id, {})
        raw = tails.pop(call_id, "") + chunk
        cut = _tool_output_cut(raw, self._literals)
        if cut <= 0 and len(raw) > TOOL_OUTPUT_HOLD_LIMIT:
            # 长时间没有任何安全边界：强制放出前缀，只把末尾留给下一帧
            cut = len(raw) - TOOL_OUTPUT_TAIL_KEEP
        visible, tail = raw[:cut], raw[cut:]
        if not emitted.get(call_id):
            # 收尾快照会 strip 首尾空白：增量也以同样口径开始
            visible = visible.lstrip()
        # 尾部空白留到下一帧：增量永远不以空白结尾，拼接结果才严格等于收尾快照的前缀
        trimmed = visible.rstrip()
        if trimmed != visible:
            tail = visible[len(trimmed) :] + tail
            visible = trimmed
        if tail:
            tails[call_id] = tail
        if not visible:
            return
        await self._emit_tool_output(task_id, run_id, call_id, visible)

    async def _emit_tool_output(self, task_id: str, run_id: str, call_id: str, text: str) -> None:
        """按展示上限切帧下发增量：客户端按序拼接后与收尾快照的前缀一致。"""
        safe = _redacted(text, self._literals)
        emitted = self._tool_emitted.setdefault(run_id, {})
        used = emitted.get(call_id, 0)
        room = max(0, TOOL_OUTPUT_STREAM_LIMIT - used)
        if room <= 0:
            return
        for index in range(0, min(len(safe), room), TOOL_OUTPUT_STREAM_LIMIT):
            piece = safe[index : min(index + TOOL_OUTPUT_STREAM_LIMIT, room)]
            if not piece:
                continue
            emitted[call_id] = emitted.get(call_id, 0) + len(piece)
            await self._hub.publish(
                task_id,
                "run_event",
                {
                    "run_id": run_id,
                    "event_type": "tool_output",
                    "kind": "tool",
                    "call_id": call_id,
                    "status": "running",
                    "output": piece,
                },
            )

    async def _flush_tool_tail(self, task_id: str, run_id: str, call_id: str) -> None:
        """收尾前放出该 call_id 暂缓的尾巴（去掉末尾空白，与收尾快照同口径）。"""
        tails = self._tool_tails.get(run_id)
        if not tails:
            return
        # 只去尾部空白：首部空白是命令输出里的真实内容（缩进/空行），不能丢
        tail = tails.pop(call_id, "").rstrip()
        if not tail:
            return
        await self._emit_tool_output(task_id, run_id, call_id, tail)

    async def _ingest_tool(self, run_id: str, event_type: str, payload: dict[str, Any]) -> None:
        """把 runtime 原生工具/命令的**收尾**快照写进上下文（issue #3）。

        只认收尾：状态已终态，或 result/output 类事件真的带了输出。运行中的增量
        （status=running）不写，避免一条命令在存档里长出十几行。同一 `call_id` 只写一次；
        没有 `call_id` 的 runtime 用「名称 + 参数 + 输出 + 状态」做兜底去重键。

        传入的是 `_tool_payload` 归一化后的展示字段（已经过 `_redacted`），摄入侧会再跑
        一遍 `redact` 作为防御性二次打码——占位符不会被再次改写，明文密钥也不会因此漏出。
        """
        ingestor = self._ingestor
        if ingestor is None or not _is_tool_completion(event_type, payload):
            return
        call_id = str(payload.get("call_id") or "")
        dedupe = call_id or "|".join(
            str(payload.get(key) or "") for key in ("name", "detail", "output", "status")
        )
        seen = self._ingested_tools.setdefault(run_id, set())
        if dedupe in seen:
            return
        seen.add(dedupe)
        text = _tool_ingest_text(payload)
        if not text.strip():
            return
        status = (
            StepStatus.FAIL
            if str(payload.get("status") or "").lower() in _FAILED_TOOL_STATUSES
            else StepStatus.OK
        )
        detail = str(payload.get("detail") or "")
        await ingestor.ingest(
            run_id=run_id,
            kind=_tool_step_kind(str(payload.get("category") or "")),
            status=status,
            tool=str(payload.get("name") or "") or None,
            target_ref=detail[:1024] or None,
            text=text,
        )

    async def _on_run_terminal(self, event: str, body: dict[str, Any]) -> None:
        run_id = body.get("run_id")
        if not isinstance(run_id, str) or not run_id:
            return
        task_id = self._hub.task_for_run(run_id)
        if task_id is None:
            return
        # Run 结束：释放去重集合，避免映射随进程寿命无限增长
        self._ingested_tools.pop(run_id, None)
        self._tool_tails.pop(run_id, None)
        self._tool_emitted.pop(run_id, None)
        await self._hub.publish(
            task_id,
            "run_status",
            {
                "run_id": run_id,
                "status": body.get("status"),
                "finish_reason": body.get("finish_reason"),
            },
        )
        if self._recorder is not None:
            await self._recorder.flush(run_id)
        self._hub.unbind_run(run_id)
        if self._terminal_cleanup is not None:
            # 会话结束必须立即作废浏览器会话与桌面分享；拆除失败不影响 Run 收尾。
            try:
                await self._terminal_cleanup(run_id)
            except Exception:  # noqa: BLE001
                logger.debug("run terminal desktop cleanup failed run=%s", run_id, exc_info=True)


def _event_text(body: dict[str, Any]) -> str:
    for key in ("text", "content", "message"):
        value = body.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def _redacted(text: str, literals: Sequence[str] = ()) -> str:
    """工具出入参可能带凭据：进手机端之前统一打码（与上下文摄入同一套规则）。

    `literals` 是配置的可控字面量清单：默认空清单时只走内置规则（`sk-` / JWT / 熵检测），
    与既有行为一致；装配层会传入 `Settings.redaction_literal_list`。
    """
    try:
        return redact(text, literals=literals).text
    except Exception:  # noqa: BLE001 - 脱敏失败绝不能把原文推出去
        logger.exception("运行事件脱敏失败，按空文本处理")
        return ""


def _clip(text: str, limit: int, *, strip: bool = True) -> str:
    if strip:
        text = text.strip()
    if len(text) > limit:
        return text[: limit - 1] + "…"
    return text


def _split_text(text: str, parts: int = TEXT_CHUNK_PARTS) -> list[str]:
    """按固定份数切正文：份数有上限，再长的答复也不会拖太久。"""
    size = max(1, -(-len(text) // parts))
    return [text[index : index + size] for index in range(0, len(text), size)]


def _literal_straddles(raw: str, boundary: int, literals: Sequence[str]) -> bool:
    """配置字面量是否会跨过 ``boundary``：跨过就说明切点可能把密钥劈成两半。"""
    for literal in literals:
        limit = min(len(literal) - 1, boundary)
        for size in range(limit, 0, -1):
            if raw[boundary - size : boundary] == literal[:size]:
                return True
    return False


def _tool_output_cut(raw: str, literals: Sequence[str]) -> int:
    """命令增量的安全切点：换行本身是安全边界，令牌不可能跨行。

    `safe_cut` 把「行尾的最后一个词」当成可能的密钥前缀暂缓（`$` 也匹配末尾换行之前），
    于是「打一行就等 30 秒」的命令会迟迟看不到输出。这里额外允许在最后一个换行之后
    切：只要没有配置字面量跨过这个边界，且没有未闭合的 PEM 块（私钥本身跨行），
    换行处就不可能是密钥中间。
    """
    cut = safe_cut(raw, literals)
    boundary = raw.rfind("\n") + 1
    if boundary <= cut or boundary <= 0:
        return cut
    if _literal_straddles(raw, boundary, literals):
        return cut
    begin = raw.rfind(_PEM_BEGIN)
    if begin != -1 and raw.find(_PEM_END, begin) == -1 and boundary > begin:
        # 未闭合的 PEM 私钥/证书块：整块暂缓，按换行切会漏出中段
        return cut
    return boundary


def _is_result_event(event_type: str) -> bool:
    """工具事件是不是「收尾」（完成/输出）而不是「开始」。"""
    lowered = event_type.strip().lower()
    return "result" in lowered or "output" in lowered or lowered.endswith(("_end", "/end"))


#: 工具状态里代表"已经结束"的取值（跨 runtime 的归一化结果）
_TERMINAL_TOOL_STATUSES = frozenset(
    {
        "completed",
        "complete",
        "done",
        "success",
        "succeeded",
        "failed",
        "failure",
        "error",
        "errored",
        "cancelled",
        "canceled",
        "timeout",
        "timed_out",
    }
)
#: 工具状态里代表"失败"的取值
_FAILED_TOOL_STATUSES = frozenset(
    {"failed", "failure", "error", "errored", "timeout", "timed_out", "cancelled", "canceled"}
)


def _is_tool_completion(event_type: str, payload: dict[str, Any]) -> bool:
    """是否工具收尾：状态已终态，或 result/output 类事件确实带了输出。"""
    status = str(payload.get("status") or "").strip().lower()
    if status in _TERMINAL_TOOL_STATUSES:
        return True
    return bool(payload.get("output")) and _is_result_event(event_type)


def _tool_step_kind(category: str) -> StepKind:
    """按工具语义选 step 类别：命令 / 文件操作 / 其它工具调用。"""
    if category == "command":
        return StepKind.COMMAND
    if category in ("read", "write"):
        return StepKind.FILE_OP
    return StepKind.TOOL_CALL


def _tool_ingest_text(payload: dict[str, Any]) -> str:
    """工具收尾的正文：入参 + 输出；两者都空时至少留工具名，别写空 step。"""
    name = str(payload.get("name") or "")
    detail = str(payload.get("detail") or "")
    output = str(payload.get("output") or "")
    lines: list[str] = []
    if name:
        lines.append(f"tool: {name}")
    if detail:
        lines.append(f"input: {detail}")
    if output:
        lines.append(f"output: {output}")
    return "\n".join(lines)


def _event_kind(event_type: str) -> str:
    """把运行时事件归成手机端时间线的四类：thinking / tool / text / error。"""
    lowered = event_type.strip().lower()
    if lowered in ("thinking", "reasoning") or "reasoning" in lowered:
        return "thinking"
    if "tool" in lowered or lowered in ("command", "command_execution"):
        return "tool"
    if lowered in ("message", "assistant", "text") or lowered.endswith("/message"):
        return "text"
    if lowered == "error":
        return "error"
    return "status"


def _tool_payload(
    body: dict[str, Any],
    part: dict[str, Any],
    item: dict[str, Any],
    literals: Sequence[str] = (),
) -> dict[str, Any]:
    """工具事件的可展示字段：名称、命令行/参数、状态、输出、调用 id。

    CLI 归一化层已经把这些摊到事件顶层；这里保留一层 part/item 兜底，
    其它 runtime（含以后接入的）按各自原生结构吐事件时也能显示成命令卡。
    """
    state = part.get("state") if isinstance(part.get("state"), dict) else {}
    payload = state.get("input") if isinstance(state.get("input"), dict) else {}
    name = str(body.get("name") or part.get("tool") or item.get("tool") or item.get("name") or "")
    detail = body.get("detail") or body.get("command") or state.get("title") or ""
    if not detail and payload:
        detail = _json_compact(payload)
    elif not isinstance(detail, str):
        # codex 的 fileChange 直接给路径列表：统一压成 JSON，客户端与轨迹统计都能解析
        detail = _json_compact(detail)
    output = body.get("output")
    if not isinstance(output, str) or not output.strip():
        output = state.get("output")
    fields: dict[str, Any] = {
        # 名称未知时留空：客户端显示兜底名，轨迹合并也不会用「tool」把真实名字覆盖掉
        "name": _clip(str(name), 80) if name else "",
        "detail": _clip(_redacted(str(detail), literals), DETAIL_LIMIT) if detail else "",
        "status": str(body.get("status") or body.get("state") or state.get("status") or ""),
    }
    # 分类与文件路径随事件一起下发：客户端据此实时累加「概览」的命令/文件数
    category = classify_tool(fields["name"], fields["detail"])
    fields["category"] = category
    paths = extract_paths(fields["detail"])
    if paths:
        fields["paths"] = paths
    if isinstance(output, str) and output.strip():
        fields["output"] = _clip(_redacted(output, literals), OUTPUT_LIMIT)
    title = body.get("title") or state.get("title")
    if isinstance(title, str) and title.strip():
        fields["title"] = _clip(_redacted(title, literals), DETAIL_LIMIT)
    call_id = body.get("call_id") or part.get("callID") or item.get("id")
    if isinstance(call_id, str) and call_id.strip():
        fields["call_id"] = call_id
    return fields


def _json_compact(value: Any) -> str:
    """紧凑 JSON：非字符串入参（对象/数组）压成一行展示。"""
    try:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
    except (TypeError, ValueError):
        return str(value)


def _event_payload(
    body: dict[str, Any], event_type: str, literals: Sequence[str] = ()
) -> dict[str, Any]:
    """一条运行事件 → 手机端时间线载荷；返回空 dict 表示这类事件不值得推。"""
    kind = _event_kind(event_type)
    part = body.get("part") if isinstance(body.get("part"), dict) else {}
    item = body.get("item") if isinstance(body.get("item"), dict) else {}

    if kind == "tool":
        fields = _tool_payload(body, part, item, literals)
        # 连工具名都没有的空中间态不单独成卡；但带 call_id 的收尾事件必须放行，
        # 否则轨迹里的命令永远停在「运行中」（DSH 的 tool/result 不带名称与参数）
        if (
            not fields["name"]
            and not fields["detail"]
            and not fields.get("output")
            and not fields.get("call_id")
        ):
            return {}
        # 状态缺失时按事件语义兜底：收尾事件不能还标成 running，
        # 否则「命令组」要等整个 Run 结束才收起。
        if body.get("is_error") is True:
            fields["status"] = "failed"
        elif not fields.get("status"):
            fields["status"] = "completed" if _is_result_event(event_type) else "running"
        return {"kind": kind, **fields}

    text = _event_text(body) if kind != "thinking" else str(body.get("text") or "")
    if kind == "thinking" and not text.strip():
        # 没有推理文本时也留一个「思考中」刻度（opencode 的 step_start）
        phase = str(body.get("phase") or "step_start")
        return {"kind": kind, "text": "", "phase": phase}
    if not text or (kind != "text" and not text.strip()):
        return {}
    if kind == "status":
        # 未知事件类型但带正文：按正文处理，保持旧行为（不丢增量文字）
        kind = "text"
    # 增量首尾的换行和空格可能属于 Markdown 段落或代码缩进。
    text = _clip(_redacted(text, literals), OUTPUT_LIMIT, strip=kind != "text")
    payload: dict[str, Any] = {"kind": kind, "text": text}
    phase = body.get("phase")
    if kind == "thinking" and phase:
        payload["phase"] = str(phase)
    elif (
        kind == "text"
        and isinstance(phase, str)
        and phase
        in (
            "commentary",
            "partial_answer",
            "final_answer",
        )
    ):
        payload["phase"] = phase
    return payload


__all__ = [
    "BUFFER_LIMIT",
    "HEARTBEAT_SECONDS",
    "TaskStreamEvent",
    "TaskStreamHub",
    "TaskStreamRelay",
]
