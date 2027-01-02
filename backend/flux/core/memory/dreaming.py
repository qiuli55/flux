"""证据锚定的离线记忆巩固（Grounded Dreaming）。

参考 Anthropic《The components of agent memory》的四阶段 Dreaming 循环：
1. **Orient**：扫描当前项目活跃记忆笔记与近期提案/落盘状态；
2. **Verify / Correct**：按磁盘文件 sha256 锚点自动标脏（stale）、按已落盘证据晋级 verified；
   可选执行离线语义巩固（受硬证据门禁约束，绝不静默覆盖用户决定，模型不可用时优雅降级）；
3. **Organize / Merge**：合并同主题同类型的重复条目，保留证据并集与 `supersedes_id` 替代链；
4. **Prune / Promote**：高频被取回的 verified 笔记晋升到顶层常驻索引；过期/零命中条目降级或归档。

默认 `use_llm=False` 全程零模型调用、可重放、确定性执行（Apply 成功后自动触发标脏与整理）；
`use_llm=True` 供空闲时段 / 手动离线巩固调用。
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from flux.core.memory.notes import (
    MemoryWikiService,
    normalize_text_key,
    normalize_topic,
)
from flux.enums import MemoryNoteKind, MemoryNoteStatus, VirtualChangeStatus
from flux.logging import get_logger
from flux.models.memory import ProjectMemoryNote

logger = get_logger(__name__)

_SEMANTIC_DREAM_SYSTEM_PROMPT = """你是 Flux 的离线记忆整理器（Grounded Dreaming）。
给定一个项目的活跃记忆笔记清单，请检查：
1. 语义重复或高度重叠的条目（输出合并建议）；
2. 明确相互矛盾的条目（用较新/证据更强的替代旧条目，绝不覆盖 source="user" 的决定）。

只输出合法 JSON 对象，格式：
{
  "supersede": [
    {"winner_id": "<保留的 note uuid>", "loser_id": "<被替代的 note uuid>", "reason": "<简短理由>"}
  ]
}
没有需要合并/替代的条目时返回 {"supersede": []}。不要编造不存在的 ID。"""


@dataclass(frozen=True)
class DreamPolicy:
    """Dreaming 晋升、降级与归档阈值（显式常量，便于测试替换）。"""

    #: 达到该使用次数（fetch_count + hit_count）的 verified 笔记晋升到顶层索引
    promote_min_uses: int = 2
    #: 每个项目顶层索引最多保留多少条晋升笔记
    max_promoted: int = 12
    #: 已晋升笔记被注入达到此次数却零取回/零命中时降级出顶层索引
    demote_min_injections: int = 10
    #: stale 笔记超过多少天未再使用则归档
    archive_stale_days: int = 30


DEFAULT_DREAM_POLICY = DreamPolicy()


@dataclass(frozen=True)
class DreamReport:
    """一次 Dreaming 运行的可观测报告。"""

    project_id: str
    mode: str
    oriented_notes: int = 0
    verified_count: int = 0
    staled_count: int = 0
    merged_count: int = 0
    promoted_count: int = 0
    demoted_count: int = 0
    archived_count: int = 0
    semantic_applied: int = 0
    semantic_skipped_reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_id": self.project_id,
            "mode": self.mode,
            "oriented_notes": self.oriented_notes,
            "verified_count": self.verified_count,
            "staled_count": self.staled_count,
            "merged_count": self.merged_count,
            "promoted_count": self.promoted_count,
            "demoted_count": self.demoted_count,
            "archived_count": self.archived_count,
            "semantic_applied": self.semantic_applied,
            "semantic_skipped_reason": self.semantic_skipped_reason,
        }


class DreamingService:
    """四阶段 Grounded Dreaming 巩固服务。"""

    def __init__(
        self,
        wiki: MemoryWikiService,
        *,
        workspace: Any = None,
        router: Any = None,
        workspace_root: str | Path | None = None,
        policy: DreamPolicy = DEFAULT_DREAM_POLICY,
    ) -> None:
        self._wiki = wiki
        self._workspace = workspace
        self._router = router
        self._workspace_root = workspace_root
        self._policy = policy

    @property
    def workspace_root(self) -> str | Path | None:
        return self._workspace_root

    @workspace_root.setter
    def workspace_root(self, value: str | Path | None) -> None:
        self._workspace_root = value

    async def dream(
        self,
        project_id: str | uuid.UUID,
        *,
        use_llm: bool = False,
    ) -> DreamReport:
        """对指定项目执行一次四阶段 Dreaming 巩固。"""
        repo = self._wiki.repository
        notes = await repo.list_by_project(project_id, include_inactive=False)
        oriented = len(notes)
        if not notes:
            return DreamReport(
                project_id=str(project_id),
                mode="semantic" if use_llm else "deterministic",
                oriented_notes=0,
            )

        # --- Stage 1 & 2: Orient + Verify / Correct ---
        applied_ids = await self._applied_proposal_ids(project_id)
        verified_count = 0
        staled_count = 0

        for note in notes:
            if self._has_drifted_anchor(note):
                if note.status != MemoryNoteStatus.STALE.value or note.promoted:
                    await repo.update(note.id, status=MemoryNoteStatus.STALE, promoted=False)
                    note.status = MemoryNoteStatus.STALE.value
                    note.promoted = False
                    staled_count += 1
                continue

            if note.status == MemoryNoteStatus.CANDIDATE.value and self._evidence_verified(
                note, applied_ids
            ):
                await repo.update(note.id, status=MemoryNoteStatus.VERIFIED)
                note.status = MemoryNoteStatus.VERIFIED.value
                verified_count += 1

        # --- Stage 3: Organize / Merge（确定性去重合并）---
        merged_count = await self._merge_duplicates(notes)

        # --- Optional Semantic Pass（离线语义去重/冲突检查，带证据门禁）---
        semantic_applied = 0
        semantic_skipped_reason: str | None = None
        if use_llm:
            active_now = await repo.list_by_project(project_id, include_inactive=False)
            semantic_applied, semantic_skipped_reason = await self._semantic_consolidate(active_now)

        # --- Stage 4: Prune / Promote ---
        fresh = await repo.list_by_project(project_id, include_inactive=False)
        promoted_count, demoted_count, archived_count = await self._prune_and_promote(fresh)

        return DreamReport(
            project_id=str(project_id),
            mode="semantic" if use_llm else "deterministic",
            oriented_notes=oriented,
            verified_count=verified_count,
            staled_count=staled_count,
            merged_count=merged_count,
            promoted_count=promoted_count,
            demoted_count=demoted_count,
            archived_count=archived_count,
            semantic_applied=semantic_applied,
            semantic_skipped_reason=semantic_skipped_reason,
        )

    async def _applied_proposal_ids(self, project_id: str | uuid.UUID) -> set[str]:
        if self._workspace is None:
            return set()
        try:
            key = project_id if isinstance(project_id, uuid.UUID) else uuid.UUID(str(project_id))
            changes = await self._workspace.list(project_id=key)
        except Exception:  # noqa: BLE001 - 提案表不可用时退回仅按锚点校验
            logger.debug("Dreaming 读取项目提案失败 project=%s", project_id, exc_info=True)
            return set()
        return {
            str(change.id)
            for change in changes
            if str(getattr(change, "status", "")) == VirtualChangeStatus.APPLIED.value
        }

    def _has_drifted_anchor(self, note: ProjectMemoryNote) -> bool:
        """检查笔记绑定的文件 sha256 锚点是否已漂移（文件修改或删除即判 stale）。"""
        anchors = note.anchors or []
        if not anchors or not self._workspace_root:
            return False
        root = Path(self._workspace_root).resolve()
        for anchor in anchors:
            if not isinstance(anchor, dict):
                continue
            rel = str(anchor.get("path") or "").strip().replace("\\", "/").lstrip("./")
            expected = str(anchor.get("sha256") or "").strip().lower()
            if not rel or not expected:
                continue
            try:
                target = (root / rel).resolve()
                target.relative_to(root)
                if not target.is_file():
                    return True
                current = hashlib.sha256(target.read_bytes()).hexdigest().lower()
                if current != expected:
                    return True
            except (OSError, ValueError):
                return True
        return False

    @staticmethod
    def _evidence_verified(note: ProjectMemoryNote, applied_ids: set[str]) -> bool:
        """机器证据校验：引用的提案已落盘（applied）或存在 batch/commit 证据时晋级 verified。"""
        for ref in note.evidence_refs or []:
            if not isinstance(ref, dict):
                continue
            ref_type = str(ref.get("type") or "").strip().lower()
            ref_id = str(ref.get("id") or "").strip()
            if not ref_id:
                continue
            if ref_type == "proposal" and ref_id in applied_ids:
                return True
            if ref_type in {"batch", "commit"}:
                return True
        return False

    async def _merge_duplicates(self, notes: list[ProjectMemoryNote]) -> int:
        """同 (topic, kind) 内按归一化内容或标题合并重复项，保留更强条目并记录替代链。"""
        repo = self._wiki.repository
        buckets: dict[tuple[str, str, str], list[ProjectMemoryNote]] = defaultdict(list)
        for note in notes:
            if note.status not in {
                MemoryNoteStatus.VERIFIED.value,
                MemoryNoteStatus.CANDIDATE.value,
                MemoryNoteStatus.STALE.value,
            }:
                continue
            key = (normalize_topic(note.topic), note.kind, normalize_text_key(note.content))
            buckets[key].append(note)

        merged = 0
        for group in buckets.values():
            if len(group) < 2:
                continue
            group.sort(key=_note_strength_key)
            winner = group[0]
            losers = group[1:]
            refs = list(winner.evidence_refs or [])
            anchors = list(winner.anchors or [])
            seen_refs = {(r.get("type"), r.get("id")) for r in refs if isinstance(r, dict)}
            seen_anchors = {a.get("path") for a in anchors if isinstance(a, dict)}
            promoted = bool(winner.promoted)
            for loser in losers:
                for ref in loser.evidence_refs or []:
                    if isinstance(ref, dict) and (ref.get("type"), ref.get("id")) not in seen_refs:
                        refs.append(ref)
                        seen_refs.add((ref.get("type"), ref.get("id")))
                for anchor in loser.anchors or []:
                    if isinstance(anchor, dict) and anchor.get("path") not in seen_anchors:
                        anchors.append(anchor)
                        seen_anchors.add(anchor.get("path"))
                promoted = promoted or bool(loser.promoted)
                await repo.update(
                    loser.id,
                    status=MemoryNoteStatus.SUPERSEDED,
                    promoted=False,
                    meta={**(loser.meta or {}), "superseded_by": str(winner.id)},
                )
                merged += 1
            await repo.update(
                winner.id,
                evidence_refs=refs,
                anchors=anchors,
                promoted=promoted,
            )
        return merged

    async def _semantic_consolidate(self, notes: list[ProjectMemoryNote]) -> tuple[int, str | None]:
        """可选离线语义巩固：让模型识别语义重复/矛盾，强制保护 user 决定与真实 ID 门禁。"""
        if self._router is None:
            return 0, "no_router"
        if len(notes) < 2:
            return 0, "insufficient_notes"
        from flux.core.model_gateway.base import ChatMessage

        by_id = {str(note.id): note for note in notes}
        payload = [
            {
                "id": str(note.id),
                "topic": note.topic,
                "kind": note.kind,
                "status": note.status,
                "source": note.source,
                "title": note.title,
                "content": note.content,
            }
            for note in notes[:40]
        ]
        try:
            result = await self._router.chat(
                [
                    ChatMessage(role="system", content=_SEMANTIC_DREAM_SYSTEM_PROMPT),
                    ChatMessage(
                        role="user", content=json.dumps(payload, ensure_ascii=False, indent=2)
                    ),
                ]
            )
            raw = (result.content or "").strip()
            if raw.startswith("```"):
                lines = raw.splitlines()
                if len(lines) >= 2 and lines[-1].strip().startswith("```"):
                    raw = "\n".join(lines[1:-1]).strip()
            parsed = json.loads(raw)
        except Exception as exc:  # noqa: BLE001 - 离线语义巩固失败时优雅退回确定性结果
            logger.warning("Dreaming 离线语义巩固跳过：%s", exc)
            return 0, f"llm_unavailable:{type(exc).__name__}"

        actions = parsed.get("supersede") if isinstance(parsed, dict) else None
        if not isinstance(actions, list):
            return 0, None

        repo = self._wiki.repository
        applied = 0
        for item in actions:
            if not isinstance(item, dict):
                continue
            winner_id = str(item.get("winner_id") or "")
            loser_id = str(item.get("loser_id") or "")
            if not winner_id or not loser_id or winner_id == loser_id:
                continue
            winner = by_id.get(winner_id)
            loser = by_id.get(loser_id)
            if winner is None or loser is None:
                continue
            # 硬门禁：绝不静默覆盖用户显式确认的决定
            if loser.source == "user" and loser.kind == MemoryNoteKind.DECISION.value:
                continue
            reason = str(item.get("reason") or "semantic_dream").strip()[:160]
            await repo.update(
                loser.id,
                status=MemoryNoteStatus.SUPERSEDED,
                promoted=False,
                meta={
                    **(loser.meta or {}),
                    "superseded_by": str(winner.id),
                    "dream_reason": reason,
                },
            )
            await repo.update(winner.id, supersedes_id=loser.id)
            applied += 1
        return applied, None

    async def _prune_and_promote(self, notes: list[ProjectMemoryNote]) -> tuple[int, int, int]:
        """晋升高频已验证经验、降级零命中噪音、归档长期过期条目。"""
        repo = self._wiki.repository
        now = datetime.now(timezone.utc)
        stale_cutoff = now - timedelta(days=self._policy.archive_stale_days)

        promoted_now = sum(
            1 for n in notes if n.promoted and n.status == MemoryNoteStatus.VERIFIED.value
        )
        promoted_count = 0
        demoted_count = 0
        archived_count = 0

        for note in notes:
            uses = int(note.fetch_count or 0) + int(note.hit_count or 0)
            injected = int(note.injected_count or 0)

            # 1. 归档长期未用的 stale 笔记
            if note.status == MemoryNoteStatus.STALE.value:
                last_touch = note.last_used_at or note.updated_at or note.created_at
                if last_touch is not None:
                    if last_touch.tzinfo is None:
                        last_touch = last_touch.replace(tzinfo=timezone.utc)
                    if last_touch <= stale_cutoff:
                        await repo.update(note.id, status=MemoryNoteStatus.ARCHIVED, promoted=False)
                        archived_count += 1
                        continue

            # 2. 降级：已晋升但 stale，或反复注入却零命中/零取回
            if note.promoted and (
                note.status != MemoryNoteStatus.VERIFIED.value
                or (injected >= self._policy.demote_min_injections and uses == 0)
            ):
                await repo.update(note.id, promoted=False)
                if note.status == MemoryNoteStatus.VERIFIED.value:
                    promoted_now = max(0, promoted_now - 1)
                demoted_count += 1
                continue

            # 3. 晋升：verified 且被高频按需取回/命中
            if (
                not note.promoted
                and note.status == MemoryNoteStatus.VERIFIED.value
                and uses >= self._policy.promote_min_uses
                and promoted_now < self._policy.max_promoted
            ):
                await repo.update(note.id, promoted=True)
                promoted_now += 1
                promoted_count += 1

        return promoted_count, demoted_count, archived_count


def _note_strength_key(note: ProjectMemoryNote) -> tuple[int, int, int, str]:
    status_rank = {
        MemoryNoteStatus.VERIFIED.value: 0,
        MemoryNoteStatus.CANDIDATE.value: 1,
        MemoryNoteStatus.STALE.value: 2,
    }.get(note.status, 3)
    uses = int(note.fetch_count or 0) + int(note.hit_count or 0)
    ev_count = len(note.evidence_refs or [])
    return (status_rank, -uses, -ev_count, str(note.id))


__all__ = [
    "DEFAULT_DREAM_POLICY",
    "DreamPolicy",
    "DreamReport",
    "DreamingService",
]
