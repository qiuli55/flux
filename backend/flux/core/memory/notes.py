"""项目级结构化记忆笔记（Memory Notes）与主题化 Wiki 表征层（Memory Representations）。

参考 Anthropic《The components of agent memory》的四层架构：
1. Transcripts（原始日志：`context_steps` / CAS / 提案 / Run）；
2. Memory Notes（本模块 `ProjectMemoryNoteRepository`：带类型、证据、文件锚点与替代链）；
3. Memory Representations（本模块 `MemoryWikiService`：按 topic 组织的 Wiki 页与顶层硬预算索引）；
4. Injected Context（顶层索引受 `MAX_INDEX_LINES` / `MAX_INDEX_CHARS` 硬约束，永不膨胀）。
"""

from __future__ import annotations

import hashlib
import re
import uuid
from collections import defaultdict
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from flux.core.memory.secrets import ensure_no_secret
from flux.enums import MemoryNoteKind, MemoryNoteStatus
from flux.errors import NotFoundError, ValidationError
from flux.models.memory import ProjectMemoryNote

#: 顶层常驻索引硬预算（类比 Claude Code MEMORY.md 的 200 行上限，保持高信噪比）
MAX_INDEX_LINES = 80
MAX_INDEX_CHARS = 3_500
#: 单条笔记字段上限
MAX_NOTE_TITLE_CHARS = 160
MAX_NOTE_CONTENT_CHARS = 2_000
MAX_TOPIC_CHARS = 64
#: 活跃状态集合（可被检索、展示与注入）
ACTIVE_STATUSES: frozenset[str] = frozenset(
    {
        MemoryNoteStatus.VERIFIED.value,
        MemoryNoteStatus.CANDIDATE.value,
        MemoryNoteStatus.STALE.value,
    }
)
#: 主题归一化：只保留字母数字、中文、连字符与下划线
_TOPIC_CLEAN_RE = re.compile(r"[^\w\u4e00-\u9fff-]+")
#: 去重归一化：忽略空白与常见中英文标点
_NORM_TEXT_RE = re.compile(r"[\s，。！？、；：,.!?;:()（）\[\]【】\"'“”‘’]+")
#: 简单词元切分（用于确定性检索）
_TOKEN_RE = re.compile(r"[A-Za-z0-9_./:-]{2,}|[\u4e00-\u9fff]{2,}")

_KIND_LABELS: dict[str, str] = {
    MemoryNoteKind.WORKING_PATTERN.value: "已验证有效路径",
    MemoryNoteKind.PITFALL.value: "踩坑与已排除方案",
    MemoryNoteKind.DECISION.value: "已确认决定",
    MemoryNoteKind.ARCHITECTURE.value: "架构边界与不变量",
    MemoryNoteKind.CONVENTION.value: "项目规范",
}


def _as_uuid(value: str | uuid.UUID, *, field: str = "id") -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value).strip())
    except ValueError as exc:
        raise ValidationError(
            f"{field} 必须是合法 UUID：{value}", details={field: str(value)}
        ) from exc


def normalize_topic(raw: str | None) -> str:
    """把 topic 归一成稳定的短标识（小写、连字符，空则回退 general）。"""
    text = (raw or "").strip().lower().replace(" ", "-")
    cleaned = _TOPIC_CLEAN_RE.sub("-", text).strip("-_")
    if not cleaned:
        return "general"
    return cleaned[:MAX_TOPIC_CHARS]


def normalize_text_key(text: str) -> str:
    """归一化正文用于近似去重（忽略空白、标点与大小写）。"""
    return _NORM_TEXT_RE.sub("", (text or "").strip()).lower()


def _merge_dict_list(
    existing: Sequence[dict[str, Any]],
    incoming: Sequence[dict[str, Any]],
    *,
    key_fields: tuple[str, ...],
) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()
    for item in (*existing, *incoming):
        if not isinstance(item, dict):
            continue
        key = tuple(item.get(field) for field in key_fields)
        if key in seen:
            continue
        seen.add(key)
        merged.append(dict(item))
    return merged


def compute_file_anchors(
    workspace_root: str | Path | None, paths: Sequence[str]
) -> list[dict[str, str]]:
    """计算工作区文件的 sha256 指纹锚点；文件不存在或越界时跳过（不抛错）。"""
    if not workspace_root or not paths:
        return []
    root = Path(workspace_root).resolve()
    anchors: list[dict[str, str]] = []
    seen: set[str] = set()
    for raw in paths:
        rel = str(raw or "").strip().replace("\\", "/").lstrip("./")
        if not rel or rel in seen:
            continue
        try:
            target = (root / rel).resolve()
            target.relative_to(root)
            if not target.is_file():
                continue
            digest = hashlib.sha256(target.read_bytes()).hexdigest()
        except (OSError, ValueError):
            continue
        seen.add(rel)
        anchors.append({"path": rel, "sha256": digest})
    return anchors


class ProjectMemoryNoteRepository:
    """`project_memory_notes` 持久化仓储。"""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def create(
        self,
        *,
        project_id: str | uuid.UUID,
        topic: str,
        kind: MemoryNoteKind,
        title: str,
        content: str,
        status: MemoryNoteStatus = MemoryNoteStatus.CANDIDATE,
        promoted: bool = False,
        source: str = "agent",
        evidence_refs: Sequence[dict[str, Any]] = (),
        anchors: Sequence[dict[str, Any]] = (),
        supersedes_id: str | uuid.UUID | None = None,
        meta: dict[str, Any] | None = None,
    ) -> ProjectMemoryNote:
        project_uuid = _as_uuid(project_id, field="project_id")
        sup_uuid = _as_uuid(supersedes_id, field="supersedes_id") if supersedes_id else None
        now = datetime.now(timezone.utc)
        note = ProjectMemoryNote(
            project_id=project_uuid,
            topic=normalize_topic(topic),
            kind=kind.value,
            title=title.strip()[:MAX_NOTE_TITLE_CHARS],
            content=content.strip()[:MAX_NOTE_CONTENT_CHARS],
            status=status.value,
            promoted=bool(promoted),
            source=source.strip() or "agent",
            evidence_refs=[dict(item) for item in evidence_refs if isinstance(item, dict)],
            anchors=[dict(item) for item in anchors if isinstance(item, dict)],
            supersedes_id=sup_uuid,
            meta=dict(meta or {}),
            created_at=now,
            updated_at=now,
        )
        async with self._session_factory() as session:
            session.add(note)
            await session.commit()
            await session.refresh(note)
            return note

    async def get(self, note_id: str | uuid.UUID) -> ProjectMemoryNote:
        key = _as_uuid(note_id, field="note_id")
        async with self._session_factory() as session:
            note = await session.get(ProjectMemoryNote, key)
            if note is None:
                raise NotFoundError(f"记忆笔记 {note_id} 不存在", details={"note_id": str(note_id)})
            return note

    async def list_by_project(
        self,
        project_id: str | uuid.UUID,
        *,
        topic: str | None = None,
        kind: MemoryNoteKind | None = None,
        status: MemoryNoteStatus | None = None,
        include_inactive: bool = False,
    ) -> list[ProjectMemoryNote]:
        project_uuid = _as_uuid(project_id, field="project_id")
        stmt = select(ProjectMemoryNote).where(ProjectMemoryNote.project_id == project_uuid)
        if topic is not None:
            stmt = stmt.where(ProjectMemoryNote.topic == normalize_topic(topic))
        if kind is not None:
            stmt = stmt.where(ProjectMemoryNote.kind == kind.value)
        if status is not None:
            stmt = stmt.where(ProjectMemoryNote.status == status.value)
        elif not include_inactive:
            stmt = stmt.where(ProjectMemoryNote.status.in_(ACTIVE_STATUSES))
        stmt = stmt.order_by(ProjectMemoryNote.created_at.asc(), ProjectMemoryNote.id.asc())
        async with self._session_factory() as session:
            return list(await session.scalars(stmt))

    async def update(
        self,
        note_id: str | uuid.UUID,
        *,
        title: str | None = None,
        content: str | None = None,
        status: MemoryNoteStatus | None = None,
        promoted: bool | None = None,
        evidence_refs: Sequence[dict[str, Any]] | None = None,
        anchors: Sequence[dict[str, Any]] | None = None,
        supersedes_id: uuid.UUID | None = None,
        meta: dict[str, Any] | None = None,
    ) -> ProjectMemoryNote:
        key = _as_uuid(note_id, field="note_id")
        async with self._session_factory() as session:
            note = await session.get(ProjectMemoryNote, key)
            if note is None:
                raise NotFoundError(f"记忆笔记 {note_id} 不存在", details={"note_id": str(note_id)})
            if title is not None:
                note.title = title.strip()[:MAX_NOTE_TITLE_CHARS]
            if content is not None:
                note.content = content.strip()[:MAX_NOTE_CONTENT_CHARS]
            if status is not None:
                note.status = status.value
            if promoted is not None:
                note.promoted = bool(promoted)
            if evidence_refs is not None:
                note.evidence_refs = [
                    dict(item) for item in evidence_refs if isinstance(item, dict)
                ]
            if anchors is not None:
                note.anchors = [dict(item) for item in anchors if isinstance(item, dict)]
            if supersedes_id is not None:
                note.supersedes_id = supersedes_id
            if meta is not None:
                note.meta = dict(meta)
            note.updated_at = datetime.now(timezone.utc)
            await session.commit()
            await session.refresh(note)
            return note

    async def bump_usage(
        self,
        note_ids: Sequence[uuid.UUID],
        *,
        field: str,
    ) -> None:
        if not note_ids or field not in {"hit_count", "fetch_count", "injected_count"}:
            return
        now = datetime.now(timezone.utc)
        async with self._session_factory() as session:
            rows = list(
                await session.scalars(
                    select(ProjectMemoryNote).where(ProjectMemoryNote.id.in_(list(note_ids)))
                )
            )
            for row in rows:
                setattr(row, field, int(getattr(row, field) or 0) + 1)
                if field in {"hit_count", "fetch_count"}:
                    row.last_used_at = now
            await session.commit()


class MemoryWikiService:
    """结构化项目记忆与主题化 Wiki 服务（Memory Notes + Memory Representations）。"""

    def __init__(
        self,
        repository: ProjectMemoryNoteRepository,
        *,
        workspace_root: str | Path | None = None,
    ) -> None:
        self._repo = repository
        self._workspace_root = workspace_root

    @property
    def repository(self) -> ProjectMemoryNoteRepository:
        return self._repo

    @property
    def workspace_root(self) -> str | Path | None:
        return self._workspace_root

    @workspace_root.setter
    def workspace_root(self, value: str | Path | None) -> None:
        self._workspace_root = value

    async def record_note(
        self,
        *,
        project_id: str | uuid.UUID,
        topic: str,
        kind: MemoryNoteKind,
        title: str,
        content: str,
        source: str = "agent",
        evidence_refs: Sequence[dict[str, Any]] = (),
        anchor_paths: Sequence[str] = (),
        anchors: Sequence[dict[str, Any]] = (),
        supersedes_id: str | uuid.UUID | None = None,
        verified: bool = False,
        promoted: bool = False,
        meta: dict[str, Any] | None = None,
    ) -> tuple[ProjectMemoryNote, bool]:
        """写入一条结构化项目记忆笔记；若同主题同类型已存在近似条目则合并证据而不重复建行。

        返回 ``(note, merged)``：``merged=True`` 表示合并进了既有条目。
        """
        clean_title = (title or "").strip()
        clean_content = (content or "").strip()
        if not clean_title:
            raise ValidationError("笔记标题不能为空", details={"param": "title"})
        if not clean_content:
            raise ValidationError("笔记内容不能为空", details={"param": "content"})
        if len(clean_title) > MAX_NOTE_TITLE_CHARS:
            raise ValidationError(
                f"笔记标题不能超过 {MAX_NOTE_TITLE_CHARS} 字",
                details={"param": "title", "max": MAX_NOTE_TITLE_CHARS},
            )
        if len(clean_content) > MAX_NOTE_CONTENT_CHARS:
            raise ValidationError(
                f"笔记内容不能超过 {MAX_NOTE_CONTENT_CHARS} 字",
                details={"param": "content", "max": MAX_NOTE_CONTENT_CHARS},
            )
        ensure_no_secret(clean_title, where="Project Memory Note")
        ensure_no_secret(clean_content, where="Project Memory Note")

        norm_topic = normalize_topic(topic)
        computed_anchors = compute_file_anchors(self._workspace_root, anchor_paths)
        all_anchors = _merge_dict_list(anchors, computed_anchors, key_fields=("path",))
        clean_refs = _merge_dict_list((), evidence_refs, key_fields=("type", "id"))
        # 证据门禁：只有带有效证据引用（或用户显式确认）才允许直接进入 verified
        can_verify = verified and (bool(clean_refs) or source in {"user", "apply"})
        target_status = MemoryNoteStatus.VERIFIED if can_verify else MemoryNoteStatus.CANDIDATE

        # 同项目同主题同类型近似去重：合并证据与锚点，避免 413 文件式碎片膨胀
        existing = await self._repo.list_by_project(project_id, topic=norm_topic, kind=kind)
        incoming_key = normalize_text_key(clean_content)
        incoming_title_key = normalize_text_key(clean_title)
        for row in existing:
            if (
                normalize_text_key(row.content) == incoming_key
                or normalize_text_key(row.title) == incoming_title_key
                and incoming_key in normalize_text_key(row.content)
            ):
                merged_refs = _merge_dict_list(
                    row.evidence_refs or [], clean_refs, key_fields=("type", "id")
                )
                merged_anchors = _merge_dict_list(
                    row.anchors or [], all_anchors, key_fields=("path",)
                )
                new_status = (
                    MemoryNoteStatus.VERIFIED
                    if can_verify or row.status == MemoryNoteStatus.VERIFIED.value
                    else MemoryNoteStatus(row.status)
                )
                updated = await self._repo.update(
                    row.id,
                    status=new_status,
                    promoted=row.promoted or promoted,
                    evidence_refs=merged_refs,
                    anchors=merged_anchors,
                )
                return updated, True

        sup_uuid: uuid.UUID | None = None
        if supersedes_id:
            old = await self._repo.get(supersedes_id)
            if str(old.project_id) != str(_as_uuid(project_id, field="project_id")):
                raise ValidationError(
                    "不能跨项目替代记忆笔记", details={"supersedes_id": str(supersedes_id)}
                )
            sup_uuid = old.id

        created = await self._repo.create(
            project_id=project_id,
            topic=norm_topic,
            kind=kind,
            title=clean_title,
            content=clean_content,
            status=target_status,
            promoted=promoted,
            source=source,
            evidence_refs=clean_refs,
            anchors=all_anchors,
            supersedes_id=sup_uuid,
            meta=meta,
        )
        if sup_uuid is not None:
            await self._repo.update(sup_uuid, status=MemoryNoteStatus.SUPERSEDED, promoted=False)
        return created, False

    async def render_index(
        self,
        project_id: str | uuid.UUID,
        *,
        max_lines: int = MAX_INDEX_LINES,
        max_chars: int = MAX_INDEX_CHARS,
        record_injection: bool = True,
    ) -> dict[str, Any]:
        """渲染受硬预算约束的顶层项目记忆索引（Injected Context 层）。

        只放两类高信噪比信息：
        1. 已晋升（promoted）的精简核心经验（一行一条，带状态与 ref）；
        2. 按 topic 聚合的 Wiki 目录（告诉 Agent「去哪找」，按需调 `memory.wiki(topic=...)`）。
        """
        notes = await self._repo.list_by_project(project_id, include_inactive=False)
        if not notes:
            return {
                "project_id": str(project_id),
                "promoted_count": 0,
                "topic_count": 0,
                "total_active": 0,
                "topics": [],
                "content": "",
            }

        promoted = [
            n
            for n in notes
            if n.promoted
            and n.status in {MemoryNoteStatus.VERIFIED.value, MemoryNoteStatus.CANDIDATE.value}
        ]
        promoted.sort(
            key=lambda n: (
                0 if n.status == MemoryNoteStatus.VERIFIED.value else 1,
                -(int(n.fetch_count or 0) + int(n.hit_count or 0)),
                n.title,
            )
        )

        by_topic: dict[str, list[ProjectMemoryNote]] = defaultdict(list)
        for note in notes:
            by_topic[note.topic].append(note)

        lines: list[str] = ["# 项目记忆索引（顶层常驻，按需用 memory.wiki(topic=...) 取专题页）"]
        injected_ids: list[uuid.UUID] = []

        if promoted:
            lines.append("## 核心已晋升经验")
            for note in promoted:
                short_id = str(note.id)[:8]
                line = (
                    f"- [{note.kind}|{note.status}] {note.title}"
                    f"（topic:{note.topic}, id:{short_id}）"
                )
                if (
                    len(lines) + 1 > max_lines
                    or sum(len(x) + 1 for x in lines) + len(line) > max_chars
                ):
                    break
                lines.append(line)
                injected_ids.append(note.id)

        topic_views: list[dict[str, Any]] = []
        lines.append("## 专题 Wiki 目录")
        for topic in sorted(by_topic):
            group = by_topic[topic]
            verified_n = sum(1 for n in group if n.status == MemoryNoteStatus.VERIFIED.value)
            candidate_n = sum(1 for n in group if n.status == MemoryNoteStatus.CANDIDATE.value)
            stale_n = sum(1 for n in group if n.status == MemoryNoteStatus.STALE.value)
            samples = " / ".join(n.title for n in group[:2])
            topic_views.append(
                {
                    "topic": topic,
                    "count": len(group),
                    "verified": verified_n,
                    "candidate": candidate_n,
                    "stale": stale_n,
                    "retrieve": f'memory.wiki(project_id="{project_id}", topic="{topic}")',
                }
            )
            line = (
                f"- `{topic}`（{len(group)} 条：verified={verified_n}, candidate={candidate_n}"
                + (f", stale={stale_n}" if stale_n else "")
                + f"）— {samples}"
            )
            if len(lines) + 1 > max_lines or sum(len(x) + 1 for x in lines) + len(line) > max_chars:
                break
            lines.append(line)

        if record_injection and injected_ids:
            await self._repo.bump_usage(injected_ids, field="injected_count")

        return {
            "project_id": str(project_id),
            "promoted_count": len(injected_ids),
            "topic_count": len(topic_views),
            "total_active": len(notes),
            "topics": topic_views,
            "content": "\n".join(lines),
        }

    async def render_topic_page(
        self,
        project_id: str | uuid.UUID,
        topic: str,
        *,
        include_superseded: bool = False,
        record_fetch: bool = True,
    ) -> dict[str, Any]:
        """按需渲染单个主题的 Wiki 页，并累加 fetch_count 供 Dreaming 晋升决策。"""
        norm_topic = normalize_topic(topic)
        all_notes = await self._repo.list_by_project(
            project_id, topic=norm_topic, include_inactive=include_superseded
        )
        active = [n for n in all_notes if n.status in ACTIVE_STATUSES]
        historical = [n for n in all_notes if n.status == MemoryNoteStatus.SUPERSEDED.value]

        lines: list[str] = [f"# 项目记忆 Wiki · `{norm_topic}`"]
        if not active:
            lines.append("（该主题暂无活跃记忆笔记）")
        else:
            grouped: dict[str, list[ProjectMemoryNote]] = defaultdict(list)
            for note in active:
                grouped[note.kind].append(note)
            for kind_enum in MemoryNoteKind:
                group = grouped.get(kind_enum.value)
                if not group:
                    continue
                lines.append(f"\n## {_KIND_LABELS[kind_enum.value]}（{kind_enum.value}）")
                for note in group:
                    badge = f"[{note.status}]" + (" [promoted]" if note.promoted else "")
                    lines.append(f"### {note.title} {badge}")
                    lines.append(note.content)
                    meta_bits: list[str] = [f"id={note.id}"]
                    if note.evidence_refs:
                        refs_str = ", ".join(
                            f"{r.get('type', 'ref')}:{r.get('id', '')}"
                            for r in note.evidence_refs[:5]
                        )
                        meta_bits.append(f"evidence=[{refs_str}]")
                    if note.anchors:
                        paths = ", ".join(str(a.get("path", "")) for a in note.anchors[:5])
                        meta_bits.append(f"anchors=[{paths}]")
                    if note.supersedes_id:
                        meta_bits.append(f"supersedes={note.supersedes_id}")
                    lines.append(f"> {' | '.join(meta_bits)}")

        if include_superseded and historical:
            lines.append("\n## 已被取代的历史记录（仅作审计回查）")
            for note in historical:
                lines.append(f"- ~~{note.title}~~（id={note.id}）")

        if record_fetch and active:
            await self._repo.bump_usage([n.id for n in active], field="fetch_count")

        return {
            "project_id": str(project_id),
            "topic": norm_topic,
            "count": len(active),
            "notes": [n.to_dict() for n in active],
            "content": "\n".join(lines),
        }

    async def search_notes(
        self,
        project_id: str | uuid.UUID,
        query: str,
        *,
        topic: str | None = None,
        kind: MemoryNoteKind | None = None,
        limit: int = 8,
    ) -> list[dict[str, Any]]:
        """在活跃项目记忆笔记中做确定性词法检索（优先 verified，累加 hit_count）。"""
        terms = {t.lower() for t in _TOKEN_RE.findall(query or "")}
        if not terms:
            raw = (query or "").strip().lower()
            if raw:
                terms = {raw}
        if not terms:
            return []
        notes = await self._repo.list_by_project(project_id, topic=topic, kind=kind)
        scored: list[tuple[float, ProjectMemoryNote]] = []
        for note in notes:
            haystack = f"{note.topic} {note.title} {note.content}".lower()
            matched = sum(1 for term in terms if term in haystack)
            if matched == 0:
                continue
            score = matched / len(terms)
            if note.status == MemoryNoteStatus.VERIFIED.value:
                score += 0.25
            elif note.status == MemoryNoteStatus.STALE.value:
                score -= 0.15
            if note.promoted:
                score += 0.1
            scored.append((score, note))
        scored.sort(key=lambda item: (-item[0], item[1].title))
        picked = [note for _, note in scored[: max(1, min(limit, 30))]]
        if picked:
            await self._repo.bump_usage([n.id for n in picked], field="hit_count")
        return [n.to_dict() for n in picked]


__all__ = [
    "ACTIVE_STATUSES",
    "MAX_INDEX_CHARS",
    "MAX_INDEX_LINES",
    "MAX_NOTE_CONTENT_CHARS",
    "MAX_NOTE_TITLE_CHARS",
    "MemoryWikiService",
    "ProjectMemoryNoteRepository",
    "compute_file_anchors",
    "normalize_text_key",
    "normalize_topic",
]
