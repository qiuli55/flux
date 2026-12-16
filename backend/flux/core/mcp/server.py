"""Flux MCP Server（目标架构 §3.1）：Streamable HTTP + Bearer，单端点 `POST /mcp`。

挂载在现有 FastAPI 应用内（与 `/api/v1/*` 同进程、同生命周期），只做协议适配：
JSON-RPC 层 → 工具层 → Flux 既有服务。**无状态**——不返回 `Mcp-Session-Id`，
每次请求自带 `Authorization`，因此后端重启不会让已接入的 agent 掉线。

鉴权在解析请求体之前完成（fail-closed）：没有合法令牌就没有任何可调用的方法，
连 `initialize` 也不行。能力不足则是工具级错误（`isError=true`），
不用 JSON-RPC 协议错误——按 MCP 规范，工具执行失败属于"结果"，不是"协议错"。
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

from flux.api.deps import get_container
from flux.api.response import fail
from flux.container import Container
from flux.core.event.bus import Events
from flux.core.mcp.auth import AgentIdentity
from flux.core.mcp.tools import ALL_TOOLS, TOOLS, ToolContext, ToolSpec
from flux.core.mcp.tools.runtime_tools import agent_model_view, load_task_key
from flux.core.permissions.modes import (
    allowed_tools,
    denied_message,
    normalize_mode,
    tool_allowed,
)
from flux.enums import StepKind, StepStatus
from flux.errors import AIOSError, AuthenticationError, NotFoundError
from flux.logging import get_logger
from flux.models.task import Task
from flux.version import VERSION

logger = get_logger(__name__)

JSONRPC_VERSION = "2.0"

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602

#: 支持的 MCP 协议版本；客户端报的版本在表内就原样回，不在表内回我们自己最新的。
SUPPORTED_PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL_VERSION = SUPPORTED_PROTOCOL_VERSIONS[0]

SERVER_NAME = "flux"

#: initialize 时下发的使用说明（不占工具的 description，讲的是"先做什么"）
SERVER_INSTRUCTIONS = (
    "Flux 在执行输入中提供任务上下文。使用 context.get 刷新事实，"
    "使用 context.fetch 读取任务授权范围内的原始证据。"
    "Apply Engine 执行。【创作三分区严禁串区】："
    "① 交互页面区（可运行网页 / 3D / WebGL / Three.js / Canvas / 动画 / 演示 / 小游戏 / "
    "生成式交互组件 / 仪表盘）：用 artifact.publish(type=page) 发布完整自包含 HTML，"
    "禁止改用 design.* 出静态设计图替代；"
    "② 设计稿 / 画布区（静态视觉稿 / UI 界面布局 / 线框图 / 设计系统 / 多屏画板）："
    "用 design.* 在设计工作室产出，完成后调 design.share 把卡片发进对话"
    "（不要用手写 HTML 或静态图替代设计画布）；"
    "改已有设计优先用 design.patch 按节点 id 精确改样式、design.layout 做对齐/分布/堆叠，"
    "或用 design.ai 让 AI 改局部（必要时带 selected_ids），别整份 design.update 覆盖；"
    "图标节点填图标名，内置图标不够用时先调 design.icon_create 用 path/circle/line/rect/"
    "polyline 画一个，再按名称引用（画布、生成代码、SVG 导出都会生效）；"
    "改坏了用 design.revisions 查历史、design.revert 回滚；"
    "③ 文档区（Markdown 报告 / 方案 / 规格 / 笔记）：用 artifact.publish(type=doc) 发布。"
    "若用户没说清要可交互页面还是静态设计稿，先问一句确认再动手，不要猜。"
    "任务产出了用户要带走的成品文件（PDF / 图片 / 导出数据 / 压缩包等）时，"
    "用 file.deliver 发进当前对话："
    "路径相对工作区根，一次最多 9 个，只发成品不发中间产物。artifact.publish 发布的页面或文档"
    "默认私有，会在对话里变成可点开的卡片，回复正文里不要再粘贴整段内容或链接。历史条目是快照：断言不等于事实，"
    "采信前自行验证。MCP 不可用时，"
    "可用 Flux Server CLI 兜底继续工作（例如 `flux tools call <tool>`）。"
    "【交卷前必须自检】proposal.create 之前，先用 proposal.preview 把同一份 payload 在"
    "临时副本里跑一遍测试命令（它会把改动落进副本再跑；直接 terminal.execute 跑的是磁盘上的"
    "旧代码，绿了也不算数）。测试没过不许提交提案：读失败输出、改自己的改动、再 preview，"
    "直到全绿；单轮最多重试 3 次，仍不绿就把失败输出写进 proposal 的 summary 里交人工判断，"
    "不要假装通过。预演本身不产生提案：只有 proposal.create 才会让改动进入人审队列，"
    "预演通过后必须再提交一次同一份 payload。"
)

#: 接入身份说明：客户端从 initialize.agent / context.boot 的 agent 字段读
AGENT_IDENTITY_INSTRUCTIONS = (
    "接入身份见 initialize.agent / context.boot 的 agent：display_name 是本次连接名，"
    "name_chosen=false 时先调 agent.choose_name 给自己取名；models_reported=false 时"
    "调 agent.report_models 上报你当前支持的模型；runtime_models 是 Flux 侧可执行模型。"
)


#: 跳过成功态自我摄入的只读上下文/记忆查询工具：把刚读出来的整包快照再写回
#: context_steps 和 CAS 原文库只会造成自指放大与日志噪声（失败态仍照常摄入以利排障）。
_SKIP_INGEST_TOOLS: frozenset[str] = frozenset(
    {
        "context.boot",
        "context.get",
        "context.fetch",
        "context.steps",
        "context.search",
        "flux_context",
        "memory.recall",
        "memory.wiki",
        "memory.dream",
    }
)


class McpServer:
    """JSON-RPC 消息处理器。一个实例可以服务任意多次调用（无会话状态）。"""

    def __init__(self, container: Container) -> None:
        self._container = container

    async def handle(self, message: Any, identity: AgentIdentity) -> dict[str, Any] | None:
        """返回 JSON-RPC 响应；返回 None 表示这是通知（HTTP 层回 202 无正文）。"""
        if not isinstance(message, dict):
            return _error(None, INVALID_REQUEST, "请求必须是 JSON-RPC 对象")
        if message.get("jsonrpc") != JSONRPC_VERSION:
            return _error(
                _safe_id(message), INVALID_REQUEST, f"jsonrpc 字段必须是 {JSONRPC_VERSION}"
            )

        method = message.get("method")
        request_id = _safe_id(message)
        params = message.get("params") or {}
        if not isinstance(method, str):
            return _error(request_id, INVALID_REQUEST, "缺少 method 字段")

        if request_id is None:
            # 通知：不产生响应体（initialized / cancelled 都是这一类）
            logger.debug("MCP 通知 method=%s agent=%s", method, identity.agent_id)
            return None
        if method == "initialize":
            return _result(request_id, await self._initialize(params, identity))
        if method == "ping":
            return _result(request_id, {})
        if method == "tools/list":
            whitelist = allowed_tools(identity.permission_mode)
            tools = [
                spec.to_mcp() for spec in ALL_TOOLS if whitelist is None or spec.name in whitelist
            ]
            return _result(request_id, {"tools": tools})
        if method == "tools/call":
            return await self._call_tool(request_id, params, identity)
        return _error(request_id, METHOD_NOT_FOUND, f"不支持的方法：{method}")

    # --- 内部 ---

    async def _initialize(self, params: Any, identity: AgentIdentity) -> dict[str, Any]:
        requested = params.get("protocolVersion") if isinstance(params, dict) else None
        version = (
            requested
            if isinstance(requested, str) and requested in SUPPORTED_PROTOCOL_VERSIONS
            else DEFAULT_PROTOCOL_VERSION
        )
        # 本次连接已绑定 Run 时能看到当前任务：模型口径与 flux_context 保持一致
        task = await self._current_task(identity)
        key = await load_task_key(self._container, task)
        return {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": VERSION},
            "instructions": SERVER_INSTRUCTIONS + AGENT_IDENTITY_INSTRUCTIONS,
            # Flux 扩展：客户端一连上就知道自己是谁、能选哪些模型
            "agent": self._agent_view(identity, task, key),
        }

    async def _current_task(self, identity: AgentIdentity) -> Task | None:
        """本次连接绑定的 Run 所执行的任务；没有 Run / 没有任务时返回 None。

        run_id 由 `_attach_run_id` 校验归属后附加（这里不再重复鉴权）；查不到就退回
        runtime 默认模型——身份视图读取失败不能影响 initialize 本身。
        """
        if not identity.run_id:
            return None
        try:
            run = await self._container.run_repo.get(identity.run_id)
            if run is None or run.task_id is None:
                return None
            return await self._container.task_repo.get(run.task_id)
        except AIOSError:
            return None

    def _agent_view(
        self, identity: AgentIdentity, task: Task | None = None, key: Any | None = None
    ) -> dict[str, Any]:
        """接入身份视图：注册名 + 本次连接自报名 + 当前实际使用的模型。"""
        runtime = ""
        agents = getattr(self._container, "agents", None)
        if agents is not None:
            try:
                runtime = agents.get(identity.agent_id).spec.runtime
            except (KeyError, NotFoundError):
                runtime = ""
        model, runtime_models = agent_model_view(self._container, runtime, task, key)
        return {
            "id": identity.agent_id,
            "name": identity.name,
            "display_name": identity.self_name or identity.name,
            "name_chosen": bool(identity.self_name),
            "runtime": runtime,
            # 连接方上报的自己支持的模型；首次接入为空
            "models": list(identity.reported_models),
            "models_reported": bool(identity.reported_models),
            # Flux 当前能执行的模型（任务级 key 库条目优先）
            "runtime_models": runtime_models,
            # 当前实际使用的模型：任务级选择优先，否则 runtime 默认
            "model": model,
        }

    async def _call_tool(
        self, request_id: Any, params: Any, identity: AgentIdentity
    ) -> dict[str, Any]:
        if not isinstance(params, dict):
            return _error(request_id, INVALID_PARAMS, "tools/call 需要 params 对象")
        name = params.get("name")
        if not isinstance(name, str) or not name.strip():
            return _error(request_id, INVALID_PARAMS, "tools/call 缺少工具名 name")
        name = name.strip()
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            return _error(request_id, INVALID_PARAMS, "tools/call 的 arguments 必须是对象")

        spec = TOOLS.get(name)
        if spec is None:
            return _error(request_id, INVALID_PARAMS, f"未知工具：{name}")

        # 第一道：模式白名单（Plan 只读）。DSH 的长期令牌是能力位超集，
        # 只靠 scopes 区分不了模式，所以白名单必须排在能力位检查之前。
        if not tool_allowed(identity.permission_mode, name):
            message = denied_message(identity.permission_mode, name)
            await self._publish(Events.MCP_TOOL_DENIED, identity, spec, error="permission_mode")
            logger.warning(
                "MCP 模式越权调用被拒 agent=%s mode=%s tool=%s",
                identity.agent_id,
                normalize_mode(identity.permission_mode),
                name,
            )
            return _result(request_id, _tool_error(message))

        if not identity.has(spec.capability):
            message = (
                f"权限不足：令牌所属 agent「{identity.agent_id}」未获授权能力"
                f" {spec.capability}，已拒绝执行 {name}"
            )
            await self._publish(Events.MCP_TOOL_DENIED, identity, spec, error=str(spec.capability))
            logger.warning("MCP 越权调用被拒 agent=%s tool=%s", identity.agent_id, name)
            return _result(request_id, _tool_error(message))

        ctx = ToolContext(container=self._container, identity=identity, tool_name=name)
        try:
            data = await spec.handler(ctx, arguments)
        except AIOSError as exc:
            await self._publish(Events.MCP_TOOL_CALLED, identity, spec, error=exc.code)
            logger.info(
                "MCP 工具调用失败 agent=%s tool=%s error=%s", identity.agent_id, name, exc.code
            )
            # 失败也要摄入（§3.3）：错误是下一轮最需要的上下文，成功路径写、失败路径不写
            # 会让 Agent 在同一个坑里反复踩——它看不到自己刚才失败在哪。
            await self._ingest_context(
                identity,
                spec,
                {"error": {"code": exc.code, "message": exc.message}},
                status=StepStatus.FAIL,
            )
            return _result(request_id, _tool_error(f"{exc.code}: {exc.message}"))
        except Exception as exc:  # noqa: BLE001 - 工具边界：任何异常都要转成显式失败
            await self._publish(Events.MCP_TOOL_CALLED, identity, spec, error="internal_error")
            logger.exception("MCP 工具执行异常 tool=%s agent=%s", name, identity.agent_id)
            await self._ingest_context(
                identity,
                spec,
                {"error": {"code": "internal_error", "message": str(exc)}},
                status=StepStatus.FAIL,
            )
            return _result(request_id, _tool_error(f"工具执行失败：{exc}"))

        await self._publish(Events.MCP_TOOL_CALLED, identity, spec)
        # 审计轨迹：谁（agent/token）调了哪个工具、成没成，落一行日志（入参不落，可能含整份文件）
        logger.info("MCP 工具调用成功 agent=%s tool=%s", identity.agent_id, name)
        # 上下文摄入（机制 §3.3 / §10.1）：能归属到 Run 才写库，且 best-effort。
        await self._ingest_context(identity, spec, data)
        return _result(request_id, _tool_text(data))

    async def _ingest_context(
        self,
        identity: AgentIdentity,
        spec: ToolSpec,
        data: dict[str, Any],
        *,
        status: StepStatus = StepStatus.OK,
    ) -> None:
        """把一次工具结果摄入上下文（§10.1 契约，走 `container.context_ingestor`）。

        成功与失败共用同一条路径：失败只是 `status=FAIL`、正文换成错误对象——step 日志
        因此能回答"这轮做砸了什么"，而不是只留下成功的部分历史。

        归属键 `run_id` 来自 `X-Flux-Run-Id`（可为 None ⇒ 无法归属到 Run，整段跳过，不写库）。
        当前上下文机制没有 turn 粒度，`turn_id` 暂以 `run_id` 近似（占位符/删除走同一把钥匙）。
        摄入是 **best-effort**：任何一步失败只记 warning，绝不改变工具对外结果。
        """
        run_id = identity.run_id
        if run_id is None:
            return
        if status is StepStatus.OK and spec.name in _SKIP_INGEST_TOOLS:
            return
        try:
            text = json.dumps(data, ensure_ascii=False, indent=2)
        except (TypeError, ValueError):
            # 不可序列化的工具结果不摄入；工具对外结果不受影响（best-effort）
            logger.warning("MCP 工具结果不可序列化，跳过上下文摄入 tool=%s", spec.name)
            return
        # 与产品主循环（用户消息 / 助手答复 / 原生工具 / 终端命令）共用同一条摄入契约：
        # redact → CAS 原文 → step 落库 → 脱敏映射，失败只记 warning。
        await self._container.context_ingestor.ingest(
            run_id=run_id,
            kind=StepKind.TOOL_CALL,
            status=status,
            tool=spec.name,
            text=text,
        )

    async def _publish(
        self,
        event: str,
        identity: AgentIdentity,
        spec: ToolSpec,
        *,
        error: str | None = None,
    ) -> None:
        """记一条工具调用事件。**不含入参**——提案入参里可能有整份文件内容。"""
        await self._container.bus.publish(
            event,
            {
                "agent_id": identity.agent_id,
                "token_id": identity.token_id,
                "tool": spec.name,
                "capability": str(spec.capability),
                "error": error,
            },
        )


router = APIRouter(tags=["mcp"])


@router.post(
    "/mcp",
    summary="MCP Streamable HTTP 端点（Agent 能力面）",
    response_model=None,
    responses={
        200: {"description": "JSON-RPC 响应（工具结果或协议错误）"},
        202: {"description": "通知类消息，无正文"},
        401: {"description": "缺少或非法/已撤销的 Bearer 令牌"},
    },
)
async def mcp_endpoint(request: Request, container: Container = Depends(get_container)) -> Response:
    """MCP 唯一入口。鉴权先于解析：没有合法令牌，任何方法都不可见。"""
    try:
        identity = await container.agent_tokens.authenticate(_request_token(request))
    except AuthenticationError as exc:
        return _unauthorized(exc)

    identity = await _attach_run_id(request, container, identity)

    raw = await request.body()
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return _json(_error(None, PARSE_ERROR, "请求体不是合法 JSON"))

    if isinstance(payload, list):
        # MCP 2025-06-18 起不再支持批量请求
        return _json(_error(None, INVALID_REQUEST, "不支持 JSON-RPC 批量请求"))

    outcome = await McpServer(container).handle(payload, identity)
    if outcome is None:
        return Response(status_code=202)
    return _json(outcome)


@router.get(
    "/mcp",
    summary="MCP SSE 通道（可选，用于兼容先探活 GET 的客户端）",
    response_model=None,
    responses={401: {"description": "缺少或非法/已撤销的令牌"}},
)
async def mcp_stream(request: Request, container: Container = Depends(get_container)) -> Response:
    """保持一条 SSE 连接。Flux 不主动推送消息，因此只发心跳。

    规范允许服务端对 GET 回 405，但部分移动端连接器在保存前会先 GET 探活，
    看到 405 就判定"无法添加连接器"；这里给一条合法事件流，兼容这类客户端。
    """
    try:
        await container.agent_tokens.authenticate(_request_token(request))
    except AuthenticationError as exc:
        return _unauthorized(exc)

    async def events() -> AsyncIterator[str]:
        yield ": connected\n\n"
        while not await request.is_disconnected():
            await asyncio.sleep(15)
            yield ": keepalive\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


async def _capabilities_for_task(container: Container, task_id: Any) -> dict[str, bool]:
    """会话启动时快照在任务上的附加能力；读不到就按默认值（不阻断工具面）。"""
    if task_id is None:
        return {}
    try:
        task = await container.task_repo.get(task_id)
    except Exception:  # noqa: BLE001 - 任务已删 / 查询失败只影响开关判定
        return {}
    return dict(getattr(task, "agent_capabilities", None) or {})


def _request_token(request: Request) -> str | None:
    """取调用方令牌：Authorization 头优先，其次 URL 查询参数。

    移动端连接器表单往往只让填「服务器 URL」，没有自定义 Header 入口；
    允许把令牌放在 `token` / `access_token` / `apikey` / `key` 查询参数里，
    让这类客户端也能接入。查询参数会进访问日志，建议只在本机/自有实例使用。
    """
    token = _bearer_token(request.headers.get("authorization"))
    if token:
        return token
    for name in ("token", "access_token", "apikey", "key"):
        value = request.query_params.get(name)
        if value and value.strip():
            return value.strip()
    return None


def _unauthorized(exc: AuthenticationError) -> JSONResponse:
    # MCP 规范要求 401 带 WWW-Authenticate；全局处理器不带该头，这里单独构造
    return JSONResponse(
        status_code=401,
        content=fail(exc.code, exc.message),
        headers={"WWW-Authenticate": "Bearer"},
    )


def _bearer_token(header: str | None) -> str | None:
    if not header:
        return None
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer":
        return None
    return value.strip() or None


async def _attach_run_id(
    request: Request, container: Container, identity: AgentIdentity
) -> AgentIdentity:
    """把 `X-Flux-Run-Id`（或 `X-Flux-Task-Id` 解析出的活动 Run）附加到身份上。

    该头由 Flux 起 Run 时注入到 Agent 的 MCP 配置；用于把 Agent 经 `terminal.execute`
    派生的终端会话绑到具体 Run，Run 终态时据此回收（避免命令进程泄漏）。它**不是权威身份**：
    查不到该 Run、或归属与令牌身份不匹配，一律静默忽略（不 401）——Run 维度的小错误不该
    升级成鉴权失败。校验依据是"该 Run 的 agent_id 与令牌 agent_id 相等"，杜绝跨 Agent 冒充。

    `X-Flux-Run-Id` 缺失时（runtime 声明了进程复用：常驻进程跨 Run 存活，配置里写死某一轮
    的 run_id 会在下一轮变成过期 id），退化为按 `X-Flux-Task-Id` 解析"该任务当前活动的 Run"。
    这条回退由通用层提供，任何 runtime 只要按这两条头之一注入即可。

    模式按 Run 快照判定：切换模式只影响下一轮，正在跑的这一轮始终用启动时的模式。
    """
    run_id = (request.headers.get("x-flux-run-id") or "").strip()
    if run_id:
        row = await container.run_repo.get(run_id)
        if row is None or not row.agent_id or row.agent_id != identity.agent_id:
            logger.warning("mcp 忽略非法 X-Flux-Run-Id run=%s agent=%s", run_id, identity.agent_id)
            return identity
        return replace(
            identity,
            run_id=run_id,
            permission_mode=normalize_mode(getattr(row, "permission_mode", None)),
            agent_capabilities=await _capabilities_for_task(container, row.task_id),
        )
    task_id = (request.headers.get("x-flux-task-id") or "").strip()
    if not task_id:
        return identity
    try:
        rows = await container.run_repo.list_non_terminal()
    except Exception:  # noqa: BLE001 - 解析失败只退回无 run 身份，不影响本轮调用
        logger.warning("mcp 解析 X-Flux-Task-Id 失败 task=%s", task_id, exc_info=True)
        return identity
    matched = [
        row
        for row in rows
        if str(row.task_id or "") == task_id and row.agent_id == identity.agent_id
    ]
    if not matched:
        logger.warning(
            "mcp 未找到活动 Run task=%s agent=%s（X-Flux-Task-Id 回退失效）",
            task_id,
            identity.agent_id,
        )
        return identity
    # 同任务并发两轮时取最新创建的那一轮（与「后来者独占进程」一致）
    row = max(
        matched,
        key=lambda item: (
            item.created_at is not None,
            item.created_at,
            str(item.id),
        ),
    )
    return replace(
        identity,
        run_id=str(row.id),
        permission_mode=normalize_mode(getattr(row, "permission_mode", None)),
        agent_capabilities=await _capabilities_for_task(container, row.task_id),
    )


def _safe_id(message: Any) -> Any:
    """只接受 JSON-RPC 允许的 id 类型，其它一律当作无 id（避免回显奇怪对象）。"""
    if not isinstance(message, dict):
        return None
    value = message.get("id")
    return value if isinstance(value, (str, int)) and not isinstance(value, bool) else None


def _result(request_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": JSONRPC_VERSION, "id": request_id, "result": result}


def _error(request_id: Any, code: int, message: str) -> dict[str, Any]:
    return {
        "jsonrpc": JSONRPC_VERSION,
        "id": request_id,
        "error": {"code": code, "message": message},
    }


def _tool_text(data: dict[str, Any]) -> dict[str, Any]:
    """把工具的结构化结果渲染成一份 JSON 文本（所有 MCP 客户端都能消费）。"""
    return {
        "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, indent=2)}],
        "isError": False,
    }


def _tool_error(message: str) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": message}], "isError": True}


def _json(body: dict[str, Any]) -> JSONResponse:
    return JSONResponse(status_code=200, content=body)
