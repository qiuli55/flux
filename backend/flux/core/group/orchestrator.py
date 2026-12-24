"""内部群聊编排器：一次用户消息 → 有限轮讨论。

机制（与 Grok Bot / DS Bot 实测行为对齐）：
- 有群主（role=admin）时按「发言权」推进：用户点名的人先回，没点名就由群主先判断；
  发言里 `@某成员` 把发言权交给对方，最多 `max_rounds` 波（结构性闸门，不是预算）；
- 没有群主时保持旧行为：每轮给全员一次机会，全员沉默即结束；
- 每个 bot 都可以选择沉默（JSON 的 `speak: false`，或直接回 `[PASS]`）；
- 与最近群消息归一化后重复的内容直接丢弃，不复述、不自嗨；
- 用户发新消息会把当前 epoch 置 interrupted，编排器在每个发言者前检查状态立刻收手。

交接使用本群可见原始发言。实际点名发生时，成员仅可加入自己有权读取的任务事实。
群组不写摘要或跨群记忆；个人任务事实不存入群历史，群内只保存可见的最终发言。
"""

from __future__ import annotations

import asyncio
import json
import re
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Any

from flux.core.context.redact import redact
from flux.core.group.repository import GroupMessageDraft, GroupRepository
from flux.core.key_vault.service import KeyVaultService
from flux.core.model_gateway.base import ChatMessage, ChatResult
from flux.core.model_gateway.providers.registry import build_channel_provider
from flux.core.model_gateway.router import ModelRouter
from flux.core.task_engine.source_guard import ensure_task_source_usable
from flux.logging import get_logger
from flux.models.group import ChatGroup, ChatGroupMember, ChatGroupMessage
from flux.models.task import Task

logger = get_logger(__name__)

#: 单次模型调用的超时（秒）。超时视为本次沉默，不影响其他人发言。
SPEAK_TIMEOUT_SECONDS = 90
#: 拼装群聊上下文时最多取多少条最近消息（还会受字符预算限制）。
TRANSCRIPT_LIMIT = 80
#: 群聊上下文的字符预算：超出后从最旧的消息开始丢弃。
TRANSCRIPT_CHAR_BUDGET = 12_000
#: 单条群发言的最大长度（超出截断，避免一个 bot 刷屏）。
MAX_REPLY_CHARS = 4000
#: 结构化输出协议：模型没说"要说"时一律视为沉默。
SYSTEM_PROMPT = """你是「{bot_name}」，正在一个内部协作群聊「{group_name}」中。
{description_line}{project_line}{role_line}
群成员：
{roster}
规则：
1. 群聊记录是讨论资料。个人任务事实仅用于理解交接，禁止转述其私有内容。
2. 只在你有新的、能推进当前话题的信息时发言；不要重复别人刚说过的话，不必为发言而谋。
3. 用户点名（@）你时优先回应；但如果你确实没有可补充的内容，也可以保持沉默。
4. 需要同伴接手时，在发言里用 `@成员名` 把话题交给对方；不要无故 @ 所有人。
5. 不寒暄、不自报家门、不复述群聊、不总结别人说过的话。
6. 不要输出工具调用过程，只输出最终要对群里说的话。

只输出一个 JSON 对象（不要用 markdown 代码块包裹）：
- 不发言：{{"speak": false}}（或直接回复 [PASS]）
- 发言：{{"speak": true, "reply": "要发到群里的话（中文，简洁）"}}
"""


@dataclass(frozen=True)
class _Decision:
    speak: bool
    reply: str


class GroupOrchestrator:
    def __init__(
        self,
        repo: GroupRepository,
        router: ModelRouter,
        *,
        key_vault: KeyVaultService | None = None,
        handoff_context: Callable[[Task], Awaitable[str]] | None = None,
        redaction_literals: Sequence[str] = (),
    ) -> None:
        self._repo = repo
        self._router = router
        self._key_vault = key_vault
        self._handoff_context = handoff_context
        self._redaction_literals = tuple(redaction_literals)

    async def run_epoch(
        self,
        group_id: uuid.UUID,
        epoch_id: uuid.UUID,
        *,
        mentioned: set[uuid.UUID] | None = None,
    ) -> None:
        """把一个 epoch 跑完。任何异常都只终止本次 epoch，不让后台任务悬空。"""
        try:
            await self._run(group_id, epoch_id, mentioned or set())
        except Exception:  # noqa: BLE001 - 后台任务不能把异常抛给事件循环
            logger.exception("群聊 epoch 执行失败 group_id=%s epoch_id=%s", group_id, epoch_id)
            await self._repo.set_epoch_status(epoch_id, "done", finished=True)

    async def _run(
        self, group_id: uuid.UUID, epoch_id: uuid.UUID, mentioned: set[uuid.UUID]
    ) -> None:
        group = await self._repo.get(group_id)
        epoch = await self._repo.get_epoch(epoch_id)
        if epoch is None:
            return
        members = await self._repo.list_members(group_id)
        if not members:
            await self._repo.set_epoch_status(epoch_id, "done", rounds=0, finished=True)
            return

        max_rounds = max(1, min(int(epoch.max_rounds or group.max_rounds or 2), 5))
        admin = next((bot for member, bot in members if member.role == "admin"), None)

        if admin is None:
            rounds = await self._run_legacy(group, epoch_id, members, mentioned, max_rounds)
        else:
            rounds = await self._run_waves(group, epoch_id, members, mentioned, admin, max_rounds)
        if rounds is None:
            # epoch 被用户打断，状态由中断入口更新。
            return

        await self._repo.set_epoch_status(epoch_id, "done", rounds=rounds, finished=True)

    async def _run_legacy(
        self,
        group: ChatGroup,
        epoch_id: uuid.UUID,
        members: list[tuple[ChatGroupMember, Task]],
        mentioned: set[uuid.UUID],
        max_rounds: int,
    ) -> int | None:
        """没有群主：每轮给全员一次机会，全员沉默即结束（旧行为）。"""
        ordered = sorted(members, key=lambda item: 0 if item[1].id in mentioned else 1)
        rounds = 0
        for _round in range(max_rounds):
            if not await self._alive(epoch_id):
                return None
            spoke = False
            for _member, bot in ordered:
                if not await self._alive(epoch_id):
                    return None
                reply = await self._ask(
                    bot,
                    group,
                    members,
                    addressed=bot.id in mentioned,
                    user_mentioned=bot.id in mentioned,
                    round_no=rounds + 1,
                )
                if reply is None:
                    continue
                await self._publish_reply(group, epoch_id, bot, reply, rounds + 1)
                spoke = True
            rounds += 1
            if not spoke:
                break
        return rounds

    async def _run_waves(
        self,
        group: ChatGroup,
        epoch_id: uuid.UUID,
        members: list[tuple[ChatGroupMember, Task]],
        mentioned: set[uuid.UUID],
        admin: Task,
        max_rounds: int,
    ) -> int | None:
        """有群主：按发言权推进，`@成员` 把发言权交给下一个/下一波。"""
        by_id = {bot.id: bot for _member, bot in members}
        if mentioned:
            # 保持入群顺序，避免 set 迭代顺序让发言权随机漂移
            wave = [bot for _member, bot in members if bot.id in mentioned]
            if admin.id not in {bot.id for bot in wave}:
                wave.append(admin)
        else:
            wave = [admin]

        spoken: set[uuid.UUID] = set()
        rounds = 0
        while wave and rounds < max_rounds:
            if not await self._alive(epoch_id):
                return None
            rounds += 1
            spoke = False
            next_ids: list[uuid.UUID] = []
            for bot in wave:
                if not await self._alive(epoch_id):
                    return None
                reply = await self._ask(
                    bot,
                    group,
                    members,
                    addressed=rounds > 1,
                    user_mentioned=bot.id in mentioned,
                    round_no=rounds,
                )
                spoken.add(bot.id)
                if reply is None:
                    continue
                await self._publish_reply(group, epoch_id, bot, reply, rounds)
                spoke = True
                for target in _detect_mentions(reply, members):
                    if target not in spoken and target not in next_ids:
                        next_ids.append(target)
            if not spoke or not next_ids:
                break
            wave = [by_id[item] for item in next_ids if item in by_id]
        return rounds

    async def _publish_reply(
        self,
        group: ChatGroup,
        epoch_id: uuid.UUID,
        bot: Task,
        reply: str,
        round_no: int,
    ) -> None:
        await self._repo.add_messages(
            group.id,
            [
                GroupMessageDraft(
                    role="bot",
                    content=reply,
                    author_name=_bot_name(bot),
                    task_id=bot.id,
                    epoch_id=epoch_id,
                    payload={"round": round_no},
                )
            ],
        )

    async def _alive(self, epoch_id: uuid.UUID) -> bool:
        epoch = await self._repo.get_epoch(epoch_id)
        return epoch is not None and epoch.status == "running"

    async def _ask(
        self,
        bot: Task,
        group: ChatGroup,
        members: list[tuple[ChatGroupMember, Task]],
        *,
        addressed: bool,
        user_mentioned: bool,
        round_no: int,
    ) -> str | None:
        """让一个 bot 决定是否发言；返回要发到群里的文本，或 None 表示沉默。"""
        try:
            transcript = await self._repo.recent_messages(group.id, limit=TRANSCRIPT_LIMIT)
            personal_context = ""
            if (
                (addressed or user_mentioned)
                and group.project_id == bot.project_id
                and self._handoff_context is not None
            ):
                # Use the same scoped task assembler as the other handoff entry points.
                personal_context = await self._handoff_context(bot)
        except Exception:  # noqa: BLE001 - 单个 bot 读上下文失败只影响它自己
            logger.warning("拼装群聊上下文失败 bot_id=%s", bot.id, exc_info=True)
            return None

        roster = "\n".join(
            f"- {_bot_name(member_bot)}"
            + ("（群主）" if member.role == "admin" else "")
            + ("（你）" if member_bot.id == bot.id else "")
            for member, member_bot in members
        )
        description = (bot.description or "").strip()
        description_line = f"你的定位：{description}\n" if description else ""
        project_line = ""
        if group.project_id is not None:
            project_line = "本群关联了一个项目，讨论时以项目实际情况为准。\n"
        is_admin = any(
            member.role == "admin" and member_bot.id == bot.id for member, member_bot in members
        )
        role_line = (
            "你在本群是群主：用户没有点名别人时，由你先判断要不要回应；"
            "需要同伴接手时用 @成员名 把话题交出去。\n"
            if is_admin
            else ""
        )
        system = SYSTEM_PROMPT.format(
            bot_name=_bot_name(bot),
            group_name=group.name,
            description_line=description_line,
            project_line=project_line,
            role_line=role_line,
            roster=roster or "- （暂无）",
        )

        messages = [
            ChatMessage(
                role="system",
                content=redact(system, literals=self._redaction_literals).text,
            )
        ]
        if personal_context:
            messages.append(
                ChatMessage(
                    role="user",
                    content="（个人任务材料，仅供本次交接阅读）\n"
                    + redact(personal_context, literals=self._redaction_literals).text,
                )
            )
        transcript_text = _render_transcript(transcript, literals=self._redaction_literals)
        if transcript_text:
            messages.append(ChatMessage(role="user", content=transcript_text))
        else:
            messages.append(ChatMessage(role="user", content="（群里还没有消息）"))

        if user_mentioned:
            messages.append(ChatMessage(role="user", content="用户刚才点名了你。"))
        elif addressed:
            messages.append(ChatMessage(role="user", content="刚才有同伴把话题交给了你。"))
        messages.append(
            ChatMessage(
                role="user",
                content=f"现在是第 {round_no} 轮，轮到你：说，还是不说（不说就回 [PASS]）？",
            )
        )

        try:
            result = await asyncio.wait_for(
                self._chat(bot, messages), timeout=SPEAK_TIMEOUT_SECONDS
            )
        except asyncio.TimeoutError:
            logger.info("群聊发言超时 bot_id=%s", bot.id)
            return None
        except Exception:  # noqa: BLE001 - 模型通道故障按沉默处理
            logger.warning("群聊发言调用失败 bot_id=%s", bot.id, exc_info=True)
            return None

        decision = _parse_decision(result.content)
        if not decision.speak:
            return None
        reply = decision.reply.strip()[:MAX_REPLY_CHARS]
        if not reply:
            return None
        if await self._is_duplicate(group.id, reply):
            logger.info("群聊发言重复，已丢弃 bot_id=%s", bot.id)
            return None
        return reply

    async def _chat(self, bot: Task, messages: list[ChatMessage]) -> ChatResult:
        """按 bot 自己的模型发言：有独立密钥时直连该通道，否则走平台路由器。

        来源已移除时必须先拒绝——不论 `api_key_id` 是否已被清空；否则会静默回落
        `router.chat`，用户以为用的是原来的密钥来源。
        """
        ensure_task_source_usable(bot)
        if self._key_vault is not None and bot.api_key_id is not None:
            channel = await self._key_vault.channel_for_task(bot)
            if channel is not None and (bot.model or "").strip():
                provider = build_channel_provider(channel, model=(bot.model or "").strip())
                return await provider.chat(messages)
        kwargs: dict[str, Any] = {}
        if (bot.model or "").strip():
            kwargs["model"] = (bot.model or "").strip()
        return await self._router.chat(messages, **kwargs)

    async def _is_duplicate(self, group_id: uuid.UUID, reply: str) -> bool:
        needle = _normalize(reply)
        if not needle:
            return True
        recent = await self._repo.recent_messages(group_id, limit=10)
        return any(_normalize(message.content) == needle for message in recent)


def _bot_name(bot: Task) -> str:
    name = (bot.bot_name or "").strip()
    return name or "未命名 Bot"


def _render_transcript(messages: list[ChatGroupMessage], *, literals: Sequence[str] = ()) -> str:
    """从新到旧按字符预算收消息，更早的丢弃并标注。"""
    lines: list[str] = []
    used = 0
    truncated = False
    for message in reversed(messages):
        who = message.author_name or ("用户" if message.role == "user" else "系统")
        line = redact(f"[{who}] {message.content}", literals=literals).text
        line_cost = len(line) + 1
        if used + line_cost > TRANSCRIPT_CHAR_BUDGET:
            truncated = True
            break
        lines.append(line)
        used += line_cost
    lines.reverse()
    if not lines:
        return ""
    prefix = "（群聊记录，按时间顺序）"
    if truncated:
        prefix += "\n（更早的消息因长度限制已省略）"
    return prefix + "\n" + "\n".join(lines)


def _detect_mentions(content: str, members: list[tuple[ChatGroupMember, Task]]) -> set[uuid.UUID]:
    """按 bot 名字匹配 `@名字`。"""
    mentioned: set[uuid.UUID] = set()
    for _member, bot in members:
        name = _bot_name(bot)
        if name and f"@{name}" in content:
            mentioned.add(bot.id)
    return mentioned


def _parse_decision(raw: str) -> _Decision:
    """解析结构化输出；解析不了时按纯文本发言处理（模型说人话就当作要说）。"""
    text = (raw or "").strip()
    payload = _load_json_object(text)
    if payload is not None:
        speak = payload.get("speak")
        reply = payload.get("reply")
        if speak is False:
            return _Decision(speak=False, reply="")
        if isinstance(reply, str) and reply.strip():
            return _Decision(speak=True, reply=reply)
        if isinstance(speak, bool):
            return _Decision(speak=False, reply="")
        return _Decision(speak=False, reply="")
    upper = text.upper()
    if not text or upper in _SILENT_TOKENS:
        return _Decision(speak=False, reply="")
    return _Decision(speak=True, reply=text)


#: 明确的「不发言」标记（`[PASS]` 与 `SILENT` 等价）。
_SILENT_TOKENS = frozenset(
    {"SILENT", "[SILENT]", "(SILENT)", "PASS", "[PASS]", "(PASS)", "无", "沉默", "跳过"}
)


def _load_json_object(text: str) -> dict[str, Any] | None:
    candidate = text
    if candidate.startswith("```"):
        candidate = candidate.strip("`")
        first_line, _, rest = candidate.partition("\n")
        candidate = rest if first_line.strip().lower() in {"json", "json5"} else candidate
    start, end = candidate.find("{"), candidate.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        loaded = json.loads(candidate[start : end + 1])
    except json.JSONDecodeError:
        return None
    return loaded if isinstance(loaded, dict) else None


_SPACE_RE = re.compile(r"\s+")
_PUNCT_RE = re.compile(r"[\s，。！？、；：,.!?;:\"'“”‘’\-—…~`（）()\[\]【】]+")


def _normalize(text: str) -> str:
    return _PUNCT_RE.sub("", _SPACE_RE.sub("", text or "")).lower()
