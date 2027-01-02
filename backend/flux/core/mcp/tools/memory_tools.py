"""记忆工具：`memory.recall`（只读）与 `memory.remember`（运行中写入用户偏好）。

三层记忆的统一读取口（与 `context.get` / `flux_context` 语义不同、并存不合并；
开工时 `context.boot` 会把三者一次并行取回）：

- `flux_context` = 我在哪里、我能做什么（运行时身份与能力）；
- `context.get`  = 这个项目是什么（项目事实，只读现状）；
- `memory.recall` = Flux 记住的结论（Environment / User / Project 三层，跨会话）。

`memory.remember` 让 Agent 在**任务执行过程中**把用户表现出的稳定偏好/习惯/禁忌写进
User Memory：用的是本轮任务自己的模型通道，不需要任务结束后再单独调模型提炼。
写入仍受控：密钥红线、去重、单条长度与总量上限都由 MemoryService 统一执行。
"""

from __future__ import annotations

import re
import uuid
from typing import Any

from flux.core.mcp.tools.base import (
    ToolContext,
    ToolSpec,
    optional_str,
    reject_unknown,
    require_str,
)
from flux.enums import Capability, MemoryLayer, MemoryNoteKind
from flux.errors import ValidationError

MEMORY_RECALL_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "project_id": {
            "type": "string",
            "description": "项目 UUID；不传时若给了 task_id 则从任务推导，都拿不到就只返回两层",
        },
        "task_id": {"type": "string", "description": "任务 UUID；用于推导所属项目"},
    },
    "additionalProperties": False,
}


MEMORY_REMEMBER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "content": {
            "type": "string",
            "description": (
                "一条跨项目长期有效的用户偏好/习惯/禁忌，建议 60 字以内（硬上限 200 字）；"
                "不要放项目细节、文件路径、一次性任务和密钥"
            ),
        }
    },
    "required": ["content"],
    "additionalProperties": False,
}

#: 单条上限与任务级提炼器一致：太长的「记忆」通常是把执行日志抄了一遍
MAX_REMEMBER_CHARS = 200
#: 单次 Run 最多通过 memory.remember 写入多少条用户偏好，防止模型刷库
MAX_REMEMBER_PER_RUN = 3
#: 归一化去重时剥离常见中英文标点与空白
_NORM_PUNCT_RE = re.compile(r"[\s，。！？、；：,.!?;:()（）\[\]【】\"'“”‘’]+")
#: 进程内按 run_id 记录本轮已写入次数（仅用于有界限流）
_RUN_REMEMBER_COUNTS: dict[str, int] = {}
_MAX_TRACKED_RUNS = 512


async def memory_recall(ctx: ToolContext, params: dict[str, Any]) -> dict[str, Any]:
    reject_unknown(params, {"project_id", "task_id"})
    project_id = optional_str(params, "project_id")
    if project_id is None:
        task_id = optional_str(params, "task_id")
        if task_id is not None:
            project_id = await _project_from_task(ctx, task_id)
    return await ctx.container.memory.recall(project_id=project_id)


async def memory_remember(ctx: ToolContext, params: dict[str, Any]) -> dict[str, Any]:
    """写一条 User Memory；重复内容返回 duplicate，同一 Run 超过上限则限流。"""
    reject_unknown(params, {"content"})
    content = require_str(params, "content")
    if len(content) > MAX_REMEMBER_CHARS:
        raise ValidationError(
            f"记忆内容不能超过 {MAX_REMEMBER_CHARS} 字",
            details={"param": "content", "max": MAX_REMEMBER_CHARS},
        )
    entries = await ctx.container.memory.list_entries(layer=MemoryLayer.USER)
    normalized = _normalize(content)
    for entry in entries:
        if _normalize(entry.content) == normalized:
            return {"saved": False, "duplicate": True, "id": str(entry.id)}
    run_key = ctx.identity.run_id
    if run_key:
        used = _RUN_REMEMBER_COUNTS.get(run_key, 0)
        if used >= MAX_REMEMBER_PER_RUN:
            return {
                "saved": False,
                "duplicate": False,
                "rate_limited": True,
                "limit": MAX_REMEMBER_PER_RUN,
                "message": f"本轮最多通过 memory.remember 记录 {MAX_REMEMBER_PER_RUN} 条长期偏好",
            }
    entry = await ctx.container.memory.write_user(
        content=content,
        source="auto",
        meta={"auto": True, "origin": "agent", "agent_id": ctx.identity.agent_id},
    )
    if run_key:
        if len(_RUN_REMEMBER_COUNTS) >= _MAX_TRACKED_RUNS and run_key not in _RUN_REMEMBER_COUNTS:
            _RUN_REMEMBER_COUNTS.pop(next(iter(_RUN_REMEMBER_COUNTS)))
        _RUN_REMEMBER_COUNTS[run_key] = _RUN_REMEMBER_COUNTS.get(run_key, 0) + 1
    return {"saved": True, "duplicate": False, "id": str(entry.id), "content": entry.content}


def _normalize(text: str) -> str:
    return _NORM_PUNCT_RE.sub("", (text or "").strip()).lower()


async def _project_from_task(ctx: ToolContext, task_id: str) -> str | None:
    try:
        key = uuid.UUID(task_id)
    except ValueError as exc:
        raise ValidationError(
            f"task_id 不是合法 UUID：{task_id}", details={"task_id": task_id}
        ) from exc
    task = await ctx.container.task_repo.get(key)
    return str(task.project_id) if task.project_id is not None else None


async def _resolve_project_id(ctx: ToolContext, params: dict[str, Any]) -> str:
    project_id = optional_str(params, "project_id")
    if project_id is None:
        task_id = optional_str(params, "task_id")
        if task_id is not None:
            project_id = await _project_from_task(ctx, task_id)
    if project_id is None and ctx.identity.run_id:
        run = await ctx.container.run_repo.get(ctx.identity.run_id)
        if run is not None and run.task_id is not None:
            task = await ctx.container.task_repo.get(run.task_id)
            if task.project_id is not None:
                project_id = str(task.project_id)
    if not project_id:
        raise ValidationError(
            "需要 project_id 或已关联项目的 task_id", details={"param": "project_id"}
        )
    return project_id


MEMORY_NOTE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "project_id": {
            "type": "string",
            "description": "项目 UUID；不传则尝试从 task_id/当前 Run 推导",
        },
        "task_id": {"type": "string", "description": "任务 UUID；用于推导所属项目"},
        "topic": {
            "type": "string",
            "description": (
                "专题标识（如 auth / build / android / context / general），用于 Wiki 分页组织"
            ),
        },
        "kind": {
            "type": "string",
            "enum": [item.value for item in MemoryNoteKind],
            "description": (
                "笔记类型：working_pattern（有效路径）/ pitfall（踩坑与已排除方案）"
                " / decision / architecture / convention"
            ),
        },
        "title": {"type": "string", "description": "一句话标题（用于顶层索引展示，≤160字）"},
        "content": {
            "type": "string",
            "description": (
                "跨会话可复用的经验正文（只写代码/屏幕上看不出来的规律、路线或教训，不记单次流水账）"
            ),
        },
        "evidence_refs": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "type": {"type": "string"},
                    "id": {"type": "string"},
                },
                "required": ["type", "id"],
            },
            "description": (
                "原始证据引用（run / step / proposal / batch / commit），有证据才能晋级 verified"
            ),
        },
        "anchor_paths": {
            "type": "array",
            "items": {"type": "string"},
            "description": "关联的工作区文件路径，系统自动计算 sha256 锚点，文件变动时自动标脏",
        },
        "supersedes_id": {
            "type": "string",
            "description": "可选：本条笔记替代的旧笔记 UUID（保留替代链，不静默覆盖）",
        },
        "verified": {
            "type": "boolean",
            "description": (
                "是否声明已验证（仍受证据门禁约束：无 evidence_refs 时自动降级为 candidate）"
            ),
        },
    },
    "required": ["topic", "kind", "title", "content"],
    "additionalProperties": False,
}


MEMORY_WIKI_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "project_id": {
            "type": "string",
            "description": "项目 UUID；不传则尝试从 task_id/当前 Run 推导",
        },
        "task_id": {"type": "string", "description": "任务 UUID；用于推导所属项目"},
        "topic": {
            "type": "string",
            "description": "要查看的专题页名；不传且无 query 时返回顶层索引目录",
        },
        "query": {"type": "string", "description": "按关键词检索活跃项目记忆笔记"},
        "include_superseded": {
            "type": "boolean",
            "description": "查看专题页时是否附带已被取代的历史记录（默认 false）",
        },
    },
    "additionalProperties": False,
}


MEMORY_DREAM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "project_id": {
            "type": "string",
            "description": "项目 UUID；不传则尝试从 task_id/当前 Run 推导",
        },
        "task_id": {"type": "string", "description": "任务 UUID；用于推导所属项目"},
        "use_llm": {
            "type": "boolean",
            "description": (
                "是否启用离线语义巩固（默认 false，仅运行零模型确定性校验/标脏/合并/晋升）"
            ),
        },
    },
    "additionalProperties": False,
}


async def memory_note(ctx: ToolContext, params: dict[str, Any]) -> dict[str, Any]:
    """记录一条结构化项目记忆笔记（working_pattern / pitfall / decision / arch / conv）。"""
    reject_unknown(
        params,
        {
            "project_id",
            "task_id",
            "topic",
            "kind",
            "title",
            "content",
            "evidence_refs",
            "anchor_paths",
            "supersedes_id",
            "verified",
        },
    )
    project_id = await _resolve_project_id(ctx, params)
    topic = require_str(params, "topic")
    kind_raw = require_str(params, "kind")
    try:
        kind = MemoryNoteKind(kind_raw)
    except ValueError as exc:
        raise ValidationError(f"不支持的笔记类型：{kind_raw}", details={"param": "kind"}) from exc
    title = require_str(params, "title")
    content = require_str(params, "content")

    evidence_refs = params.get("evidence_refs") or []
    if not isinstance(evidence_refs, list):
        raise ValidationError("evidence_refs 必须是数组", details={"param": "evidence_refs"})
    if ctx.identity.run_id and not any(
        isinstance(r, dict) and r.get("type") == "run" for r in evidence_refs
    ):
        evidence_refs = [*evidence_refs, {"type": "run", "id": ctx.identity.run_id}]
    anchor_paths = params.get("anchor_paths") or []
    if not isinstance(anchor_paths, list):
        raise ValidationError("anchor_paths 必须是数组", details={"param": "anchor_paths"})
    supersedes_id = optional_str(params, "supersedes_id")
    verified = bool(params.get("verified", False))

    note, merged = await ctx.container.memory_wiki.record_note(
        project_id=project_id,
        topic=topic,
        kind=kind,
        title=title,
        content=content,
        source="agent",
        evidence_refs=evidence_refs,
        anchor_paths=[str(p) for p in anchor_paths],
        supersedes_id=supersedes_id,
        verified=verified,
        meta={"agent_id": ctx.identity.agent_id},
    )
    return {
        "saved": True,
        "merged": merged,
        "note": note.to_dict(),
    }


async def memory_wiki(ctx: ToolContext, params: dict[str, Any]) -> dict[str, Any]:
    """读取项目记忆顶层索引、按专题读取 Wiki 页，或按关键词检索记忆笔记。"""
    reject_unknown(params, {"project_id", "task_id", "topic", "query", "include_superseded"})
    project_id = await _resolve_project_id(ctx, params)
    topic = optional_str(params, "topic")
    query = optional_str(params, "query")
    if query:
        hits = await ctx.container.memory_wiki.search_notes(project_id, query, topic=topic)
        return {
            "project_id": project_id,
            "query": query,
            "topic": topic,
            "count": len(hits),
            "notes": hits,
        }
    if topic:
        return await ctx.container.memory_wiki.render_topic_page(
            project_id,
            topic,
            include_superseded=bool(params.get("include_superseded", False)),
        )
    return await ctx.container.memory_wiki.render_index(project_id, record_injection=False)


async def memory_dream(ctx: ToolContext, params: dict[str, Any]) -> dict[str, Any]:
    """执行一次四阶段 Grounded Dreaming（校验文件锚点标脏、合并去重、晋升/淘汰）。"""
    reject_unknown(params, {"project_id", "task_id", "use_llm"})
    project_id = await _resolve_project_id(ctx, params)
    use_llm = bool(params.get("use_llm", False))
    report = await ctx.container.memory_dreamer.dream(project_id, use_llm=use_llm)
    return report.to_dict()


def memory_tools() -> tuple[ToolSpec, ...]:
    return (
        ToolSpec(
            name="memory.recall",
            title="读取三层长期记忆",
            description=(
                "读取 Flux 侧存档的长期记忆（只读）：Environment（平台运行规则，优先）/ "
                "User（跨 Workspace 的偏好与约定）/ Project（当前项目 Brain）。"
                "记忆是被记住的结论（快照），不替代事实核对——事实用 context.get / "
                "workspace.read 核实。"
            ),
            input_schema=MEMORY_RECALL_SCHEMA,
            capability=Capability.FILE_READ,
            handler=memory_recall,
        ),
        ToolSpec(
            name="memory.remember",
            title="记下用户的长期偏好",
            description=(
                "把本轮对话里用户表现出的稳定偏好、习惯或禁忌写进账号级 User Memory"
                "（跨设备、跨项目长期有效，每轮最多 3 条，建议 60 字以内）。只记长期有效的信息，"
                "不记项目细节、文件路径、一次性任务和密钥；重复内容不会重复写入。"
            ),
            input_schema=MEMORY_REMEMBER_SCHEMA,
            capability=Capability.FILE_READ,
            handler=memory_remember,
        ),
        ToolSpec(
            name="memory.note",
            title="记录项目结构化记忆笔记",
            description=(
                "为下一次会话写一条项目级结构化经验笔记（working_pattern / pitfall / "
                "decision / architecture / convention）。写给下一个陌生 Agent 看："
                "只记代码里看不出的规律、成功路线或死路，不记流水账；尽量附带锚点与证据。"
            ),
            input_schema=MEMORY_NOTE_SCHEMA,
            capability=Capability.FILE_READ,
            handler=memory_note,
        ),
        ToolSpec(
            name="memory.wiki",
            title="查阅项目记忆索引与专题 Wiki",
            description=(
                "查阅项目的结构化记忆：不传 topic 返回顶层硬预算索引目录，"
                "传 topic 返回该专题完整 Wiki 页，传 query 按关键词检索。"
                "高频取回的已验证笔记会在 Dreaming 时自动晋升到顶层索引。"
            ),
            input_schema=MEMORY_WIKI_SCHEMA,
            capability=Capability.FILE_READ,
            handler=memory_wiki,
        ),
        ToolSpec(
            name="memory.dream",
            title="执行离线记忆巩固（Dreaming）",
            description=(
                "对项目记忆执行四阶段 Grounded Dreaming：按文件 sha256 锚点标脏过期笔记、"
                "按已落盘证据晋级 verified、去重合并并保留替代链、晋升高频笔记并归档长期失效条目。"
            ),
            input_schema=MEMORY_DREAM_SCHEMA,
            capability=Capability.FILE_READ,
            handler=memory_dream,
        ),
    )
