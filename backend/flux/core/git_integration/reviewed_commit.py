"""按审阅记录提交（G1 项目归属 / G2 不可变审阅 / G4 按 blob 构造树 / G5 幂等回执）。

与旧的 `/git/commit`（按路径 git add 整份文件）不同，这条链路：

- 预览时把项目、worktree、分支、基线 HEAD、各路径预期 blob / 模式与测试批次
  冻结成不可变的 GitReview；
- 只有拿到**可用测试证据**的改动才能进入提交：每条选中提案自己的 verification
  必须是 `status=passed`、`exit_code=0`、未超时（缺证据 / 跳过 / 失败 / 超时都拒绝，
  并点名需要重测的路径）；确认时同样复验，拒绝不写任何 git 对象；
- 同一路径只提交**最新一条未被提交覆盖**的修订：已被 committed 回执对应的审阅
  记录覆盖的历史提案不再进入本次集合，仍有多条未提交提案时拒绝（不静默挑一条）；
- 项目根目录与多仓库接口共用 `GitRepoService.resolve_project_root`，不猜默认目录；
- 确认时先复验 HEAD 与磁盘内容仍等于审阅版，再用**临时索引 + hash-object**
  从审阅内容构造提交树；临时索引以基线 HEAD 为起点（不复制真实索引，避免把
  无关的已暂存改动带进提交），真实索引只在 update-ref 成功后才更新目标路径；
- request_id / review_id 幂等：重复点击、双端同发、写引用后崩溃都能拿到同一回执。
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import re
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from flux.core.virtual_workspace.apply_engine import safe_relative_path
from flux.core.virtual_workspace.path_guard import resolve_within_root
from flux.enums import VirtualChangeStatus
from flux.errors import (
    AIOSError,
    BadRequestError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from flux.logging import get_logger
from flux.models.git_review import GitCommitReceipt, GitReview

logger = get_logger(__name__)

_OBJECT_ID_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_VALID_KINDS = ("create", "modify", "delete")
_VALID_MODES = ("100644", "100755")


def _path_key(file_path: str | None) -> str:
    """同一路径的归一化键：只用于"是不是同一个文件"的判断，不做安全校验。"""
    return (file_path or "").strip().replace("\\", "/")


def _evidence_reason(verification: Any) -> str | None:
    """测试证据不可用的原因；None 表示可用（passed + exit 0 + 未超时）。

    结构见 `VirtualWorkspaceService._verification()`：缺 verification、`skipped`、
    没有 batch_id、状态失败、超时、退出码非 0 都不能作为"改动已验证"的凭证。
    """
    if not isinstance(verification, dict) or not verification:
        return "缺少测试证据"
    batch_id = verification.get("batch_id")
    if not isinstance(batch_id, str) or not batch_id.strip():
        return "缺少测试批次"
    status = verification.get("status")
    if status == "skipped":
        return "测试被跳过，未实际执行"
    if status != "passed":
        return f"测试未通过（status={status}）"
    if verification.get("timed_out"):
        return "测试超时"
    code = verification.get("exit_code")
    if not isinstance(code, int) or isinstance(code, bool):
        return "缺少测试退出码"
    if code != 0:
        return f"测试退出码为 {code}"
    return None


def _blob_sha(data: bytes) -> str:
    """Git blob 对象 id（sha1 仓库）：与 `git hash-object` 的结果一致。"""
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()  # noqa: S324


def _git_bytes(
    root: Path,
    *args: str,
    stdin: bytes | None = None,
    env: dict[str, str] | None = None,
) -> bytes:
    """同步执行 git；只允许本模块构造参数，不经 shell。"""
    try:
        completed = subprocess.run(  # noqa: S603
            ["git", *args],
            cwd=root,
            input=stdin,
            capture_output=True,
            timeout=30,
            env={**os.environ, **(env or {})},
        )
    except FileNotFoundError as exc:
        raise ConflictError(
            "未找到 git 命令，无法完成提交", details={"git_args": list(args[:2])}
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise ConflictError("git 命令超时", details={"git_args": list(args[:2])}) from exc
    if completed.returncode != 0:
        raise ConflictError(
            f"git {' '.join(args[:2])} 失败："
            f"{completed.stderr.decode('utf-8', 'replace').strip()[:300]}",
            details={"git_args": list(args[:2])},
        )
    return completed.stdout


def _git(
    root: Path,
    *args: str,
    stdin: bytes | None = None,
    env: dict[str, str] | None = None,
) -> str:
    """执行 git 并返回去除首尾空白的 UTF-8 输出。"""
    return _git_bytes(root, *args, stdin=stdin, env=env).decode("utf-8", "replace").strip()


def _is_ancestor(root: Path, ancestor: str, descendant: str) -> bool:
    """`ancestor` 是否已在 `descendant` 的历史里（对象不存在 / 仓库不可读均返回 False）。"""
    if not _OBJECT_ID_RE.match(ancestor):
        return False
    if descendant != "HEAD" and not _OBJECT_ID_RE.match(descendant):
        return False
    try:
        completed = subprocess.run(  # noqa: S603
            ["git", "merge-base", "--is-ancestor", ancestor, descendant],
            cwd=root,
            capture_output=True,
            timeout=30,
            env=dict(os.environ),
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return completed.returncode == 0


@dataclass(frozen=True)
class _CommitPlan:
    """提交构造完成、尚未写引用的中间结果。"""

    root: Path
    base_head: str
    commit_sha: str
    tree_sha: str
    #: (rel, kind, object_sha | None, mode)
    files: tuple[tuple[str, str, str | None, str], ...]


class ReviewedCommitService:
    def __init__(self, container: Any) -> None:
        self._container = container
        self._review_locks: dict[uuid.UUID, asyncio.Lock] = {}

    @property
    def _sessions(self) -> async_sessionmaker[AsyncSession]:
        return self._container.session_factory

    def _lock_for(self, review_id: uuid.UUID) -> asyncio.Lock:
        lock = self._review_locks.get(review_id)
        if lock is None:
            lock = asyncio.Lock()
            self._review_locks[review_id] = lock
        return lock

    async def _get_review(self, review_id: uuid.UUID) -> GitReview:
        async with self._sessions() as session:
            review = await session.get(GitReview, review_id)
            if review is None:
                raise NotFoundError(f"审阅记录 {review_id} 不存在")
            return review

    async def _receipts(self, **filters: Any) -> list[GitCommitReceipt]:
        async with self._sessions() as session:
            query = select(GitCommitReceipt)
            for key, value in filters.items():
                query = query.where(getattr(GitCommitReceipt, key) == value)
            query = query.order_by(GitCommitReceipt.created_at.desc(), GitCommitReceipt.id.desc())
            return list(await session.scalars(query))

    async def _receipt(self, **filters: Any) -> GitCommitReceipt | None:
        records = await self._receipts(**filters)
        return records[0] if records else None

    async def _insert_receipt(self, receipt: GitCommitReceipt) -> GitCommitReceipt:
        """插入新回执；request_id 唯一冲突时返回已存在的那条（跨进程并发兜底）。"""
        async with self._sessions() as session:
            session.add(receipt)
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                existing = await self._receipt(request_id=receipt.request_id)
                if existing is not None:
                    return existing
                raise
            return receipt

    async def _save_receipt(self, receipt: GitCommitReceipt) -> None:
        async with self._sessions() as session:
            await session.merge(receipt)
            await session.commit()

    # --- 项目归属（G1） ---

    async def _resolve_root(self, task: Any) -> tuple[Path, Any]:
        """任务所属项目 → worktree 根。

        与多仓库接口共用 `GitRepoService.resolve_project_root`：项目没配
        `metadata.worktree` / `metadata.path` 就报 `no_workspace_root`，
        **绝不回退到服务端全局工作目录**（那会把提交落到另一个仓库）。
        """
        if task.project_id is None:
            raise BadRequestError(
                "任务未关联项目，无法提交到 Git 仓库", details={"reason": "no_project"}
            )
        return await self._resolve_project_root(task.project_id)

    async def _resolve_project_root(self, project_id: uuid.UUID) -> tuple[Path, Any]:
        root, project = await self._container.git_repos.resolve_project_root(project_id)
        self._assert_git_root(root)
        return root, project

    @staticmethod
    def _assert_git_root(root: Path) -> None:
        if not (root / ".git").exists():
            raise BadRequestError(
                f"项目根目录 {root} 不是 Git 仓库（没有 .git）",
                details={"reason": "not_a_git_repo", "workspace_root": str(root)},
            )
        try:
            toplevel = _git(root, "rev-parse", "--show-toplevel")
        except ConflictError as exc:
            raise BadRequestError(
                f"项目根目录 {root} 不是有效的 Git 仓库",
                details={"reason": "not_a_git_repo", "workspace_root": str(root)},
            ) from exc
        if Path(toplevel).resolve() != root:
            raise BadRequestError(
                f"项目根目录 {root} 不是 Git 仓库根目录（实际根目录：{toplevel}）",
                details={"reason": "not_a_git_repo", "workspace_root": str(root)},
            )

    # --- 本次可提交的提案集合（G2） ---

    async def _committed_change_ids(self, task_id: uuid.UUID) -> set[str]:
        """已被 committed 回执覆盖的提案 ID：这些历史修订不再进入本次提交集合。"""
        async with self._sessions() as session:
            review_ids = list(
                await session.scalars(select(GitReview.id).where(GitReview.task_id == task_id))
            )
            if not review_ids:
                return set()
            committed_review_ids = set(
                await session.scalars(
                    select(GitCommitReceipt.review_id).where(
                        GitCommitReceipt.review_id.in_(review_ids),
                        GitCommitReceipt.state == "committed",
                    )
                )
            )
            if not committed_review_ids:
                return set()
            reviews = await session.scalars(
                select(GitReview).where(GitReview.id.in_(committed_review_ids))
            )
            covered: set[str] = set()
            for review in reviews:
                covered.update(str(change_id) for change_id in (review.change_ids or []))
            return covered

    @staticmethod
    def _revision_key(change: Any) -> tuple[float, str]:
        """同一路径多条修订的稳定排序键：created_at 优先，同一时间用 id 兜底。"""
        created = getattr(change, "created_at", None)
        stamp = created.timestamp() if isinstance(created, datetime) else 0.0
        return (stamp, str(change.id))

    async def _select_changes(self, task_id: uuid.UUID) -> tuple[list[Any], list[tuple[str, str]]]:
        """筛出本次提交的提案：去掉已提交覆盖的历史修订，每路径只留最新一条。

        返回 (选中的提案, [(路径, 问题)])。同一路径仍有两条**都未提交**的已应用提案时
        不挑任何一条：交给用户合并 / 重新审阅，静默选择会让另一条改动永久丢失。
        """
        changes = await self._container.proposal_repo.list(
            task_id=task_id, status=VirtualChangeStatus.APPLIED
        )
        if not changes:
            raise BadRequestError(
                "该任务没有已批准且已落盘的改动，先审阅并应用提案",
                details={"reason": "no_applied_changes"},
            )
        covered = await self._committed_change_ids(task_id)
        pending = [change for change in changes if str(change.id) not in covered]
        if not pending:
            raise BadRequestError(
                "该任务已落盘的改动都已提交，没有新的改动可提交",
                details={"reason": "no_pending_changes"},
            )
        by_path: dict[str, list[Any]] = {}
        for change in pending:
            by_path.setdefault(_path_key(change.file_path), []).append(change)
        problems: list[tuple[str, str]] = []
        latest: dict[str, Any] = {}
        for key, revisions in by_path.items():
            latest[key] = max(revisions, key=self._revision_key)
            if len(revisions) > 1:
                problems.append(
                    (key, f"{key} 存在多条未提交的已应用提案，请先合并或重新审阅后再提交")
                )
        selected = [
            change for change in pending if latest.get(_path_key(change.file_path)) is change
        ]
        return selected, problems

    # --- 预览（G1/G2） ---

    async def preview(self, task_id: str) -> dict[str, Any]:
        try:
            task_uuid = uuid.UUID(str(task_id))
        except (ValueError, AttributeError) as exc:
            raise BadRequestError(
                f"task_id 不是合法的 UUID：{task_id}", details={"param": "task_id"}
            ) from exc
        task = await self._container.task_repo.get(task_uuid)
        root, project = await self._resolve_root(task)
        changes, problems = await self._select_changes(task.id)
        reasons: list[str] = [message for _, message in problems]
        base_head = _git(root, "rev-parse", "HEAD")
        branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD")
        files: list[dict[str, Any]] = []
        seen_paths: set[str] = set()
        unverified: list[tuple[str, str]] = []
        verified_evidence: list[dict[str, Any]] = []
        for change in changes:
            problem = _evidence_reason(change.verification)
            if problem is None:
                verified_evidence.append(change.verification)
            else:
                unverified.append((change.file_path, problem))
                reasons.append(f"{change.file_path} {problem}，需要重新运行测试")
        test_batch_id, test_exit_code = self._common_evidence(
            verified_evidence, complete=not unverified
        )
        for change in changes:
            relative = safe_relative_path(change.file_path)
            rel = relative.as_posix()
            kind = (change.kind or "modify").lower()
            if kind not in _VALID_KINDS:
                files.append({"path": rel, "kind": kind, "blob": None, "mode": "100644"})
                reasons.append(f"{rel} 的提案动作类型非法：{change.kind}")
                continue
            if rel in seen_paths:
                reasons.append(f"{rel} 存在多条已应用提案，请先合并后重新审阅")
            seen_paths.add(rel)
            try:
                target: Path | None = resolve_within_root(root, relative)
            except ValidationError as exc:
                target = None
                reasons.append(f"{rel} 路径无法安全读取：{exc.message}")
            mode = self._existing_mode(root, rel) or "100644"
            if kind == "delete":
                files.append({"path": rel, "kind": "delete", "blob": None, "mode": mode})
                if target is not None and (target.exists() or target.is_symlink()):
                    reasons.append(f"{rel} 删除后文件又存在，请重新审阅")
                try:
                    staged_problem = self._staged_problem(root, rel, kind, None, base_head)
                except ConflictError:
                    staged_problem = f"{rel} 暂存区读取失败，请重新审阅"
                if staged_problem:
                    reasons.append(staged_problem)
                continue
            expected = change.proposed_content
            if expected is None:
                files.append({"path": rel, "kind": kind, "blob": None, "mode": mode})
                reasons.append(f"{rel} 缺少审阅内容")
                continue
            blob = _blob_sha(expected.encode("utf-8"))
            files.append({"path": rel, "kind": kind, "blob": blob, "mode": mode})
            if mode not in _VALID_MODES:
                reasons.append(f"{rel} 的文件模式 {mode} 不受支持，请重新审阅")
            if target is not None:
                if not target.is_file():
                    reasons.append(f"{rel} 当前不存在或不是普通文件，请重新审阅")
                else:
                    try:
                        current = target.read_bytes()
                    except OSError:
                        reasons.append(f"{rel} 当前无法读取，请重新审阅")
                    else:
                        if _blob_sha(current) != blob:
                            reasons.append(f"{rel} 在确认后被改动，请重新审阅差异")
            try:
                staged_problem = self._staged_problem(root, rel, kind, blob, base_head)
            except ConflictError:
                staged_problem = f"{rel} 暂存区读取失败，请重新审阅"
            if staged_problem:
                reasons.append(staged_problem)
        review = GitReview(
            id=uuid.uuid4(),
            project_id=project.id,
            task_id=task.id,
            branch=branch,
            base_head=base_head,
            files=files,
            change_ids=[str(c.id) for c in changes],
            test_batch_id=test_batch_id,
            test_exit_code=test_exit_code,
            workspace_root=str(root),
        )
        async with self._sessions() as session:
            session.add(review)
            await session.commit()
            await session.refresh(review)
        result = review.to_dict()
        result["can_commit"] = not reasons
        result["reason"] = "；".join(reasons) if reasons else None
        return result

    @staticmethod
    def _common_evidence(
        evidence: list[dict[str, Any]], *, complete: bool
    ) -> tuple[str | None, int | None]:
        """把本次选中的通过证据汇总成 (test_batch_id, test_exit_code)。

        只要有一条改动缺证据就都不上报：`test_exit_code` 保持 null，
        绝不用 0 兜底（那会让"没测过"看起来像"测过了"）。
        """
        if not complete or not evidence:
            return None, None
        batch_id = str(evidence[0]["batch_id"])
        codes = {item.get("exit_code") for item in evidence}
        if len(codes) == 1:
            code = codes.pop()
            if isinstance(code, int) and not isinstance(code, bool):
                return batch_id, code
        return batch_id, None

    def _existing_mode(self, root: Path, rel: str) -> str | None:
        entries = self._index_entries(root, rel)
        if entries:
            return entries[0][0]
        try:
            base = self._tree_entry(root, "HEAD", rel)
        except ConflictError:
            return None
        return base[0] if base else None

    @staticmethod
    def _tree_entry(root: Path, treeish: str, rel: str) -> tuple[str, str] | None:
        """读取某路径在指定提交里的 (mode, blob)。"""
        raw = _git_bytes(
            root,
            "-c",
            "core.quotepath=false",
            "ls-tree",
            "-z",
            treeish,
            "--",
            rel,
        )
        for record in raw.split(b"\0"):
            if not record:
                continue
            text = record.decode("utf-8", "surrogateescape")
            meta, sep, path = text.partition("\t")
            if not sep or path != rel:
                continue
            parts = meta.split()
            if len(parts) >= 3:
                return parts[0], parts[2]
        return None

    @classmethod
    def _staged_problem(
        cls, root: Path, rel: str, kind: str, blob: str | None, base_head: str
    ) -> str | None:
        """目标路径的暂存区是否偏离了可接受状态（基线内容 / 审阅内容 / 未暂存）。"""
        entries = cls._index_entries(root, rel)
        if len(entries) > 1 or any(stage != "0" for _, _, stage in entries):
            return f"{rel} 在暂存区存在冲突条目，请先解决"
        staged = entries[0][1] if entries else None
        base = cls._tree_entry(root, base_head, rel)
        if kind == "delete":
            # 正常未暂存删除（索引仍是基线内容）或已暂存删除（索引已无该路径）
            if staged is not None and (base is None or staged != base[1]):
                return f"{rel} 在暂存区存在不同内容，请重新审阅"
            return None
        if staged is None or staged == blob:
            return None
        if base is not None and staged == base[1]:
            # Apply 只写工作区、不碰索引：索引仍是基线内容属于正常未暂存状态
            return None
        return f"{rel} 被重新暂存了不同内容，请重新审阅"

    @staticmethod
    def _index_entries(
        root: Path, rel: str, *, env: dict[str, str] | None = None
    ) -> list[tuple[str, str, str]]:
        """读取某路径在索引中的条目：[(mode, sha, stage)]（未跟踪返回空列表）。"""
        raw = _git_bytes(
            root,
            "-c",
            "core.quotepath=false",
            "ls-files",
            "--stage",
            "-z",
            "--",
            rel,
            env=env,
        )
        entries: list[tuple[str, str, str]] = []
        for record in raw.split(b"\0"):
            if not record:
                continue
            text = record.decode("utf-8", "surrogateescape")
            meta, sep, path = text.partition("\t")
            if not sep or path != rel:
                continue
            parts = meta.split()
            if len(parts) >= 3:
                entries.append((parts[0], parts[1], parts[2]))
        return entries

    # --- 确认提交（G3/G4/G5） ---

    async def confirm(self, *, review_id: str, request_id: str, message: str) -> dict[str, Any]:
        request_key = (request_id or "").strip()
        if not request_key:
            raise ValidationError(
                "request_id 不能为空（用于幂等）", details={"param": "request_id"}
            )
        text = (message or "").strip()
        if not text:
            raise ValidationError("提交说明不能为空", details={"param": "message"})
        try:
            review_uuid = uuid.UUID(str(review_id))
        except (ValueError, AttributeError) as exc:
            raise NotFoundError(f"审阅记录 {review_id} 不存在") from exc
        # 幂等：同一 request 直接回；同一审阅已提交过，任何设备都拿同一 sha
        existing = await self._receipt(request_id=request_key)
        if existing is not None:
            if existing.review_id != review_uuid:
                raise ConflictError(
                    "request_id 已用于其他审阅记录",
                    details={"request_id": request_key, "review_id": str(existing.review_id)},
                )
            existing = await self._reconcile(existing)
            return existing.to_dict()
        async with self._lock_for(review_uuid):
            existing = await self._receipt(request_id=request_key)
            if existing is not None:
                if existing.review_id != review_uuid:
                    raise ConflictError(
                        "request_id 已用于其他审阅记录",
                        details={"request_id": request_key, "review_id": str(existing.review_id)},
                    )
                reconciled = await self._reconcile(existing)
                if reconciled.state != "committing":
                    return reconciled.to_dict()
                # 进程在构造提交前中断、没有任何副作用：复用同一条回执重试
                receipt = reconciled
                review = await self._get_review(review_uuid)
            else:
                committed = await self._committed_for_review(review_uuid)
                if committed is not None:
                    same_review = await self._receipt_for_committed(
                        review_uuid, request_key, committed
                    )
                    return same_review.to_dict()
                review = await self._get_review(review_uuid)
                receipt = GitCommitReceipt(
                    id=uuid.uuid4(),
                    review_id=review_uuid,
                    request_id=request_key,
                    state="committing",
                )
                stored = await self._insert_receipt(receipt)
                if stored.id != receipt.id:
                    if stored.review_id != review_uuid:
                        raise ConflictError(
                            "request_id 已用于其他审阅记录",
                            details={
                                "request_id": request_key,
                                "review_id": str(stored.review_id),
                            },
                        )
                    stored = await self._reconcile(stored)
                    return stored.to_dict()
                receipt = stored
            try:
                await self._revalidate_scope(review)
                plan = await asyncio.to_thread(self._prepare_commit, review, text)
                # 先记下 commit-tree 算出的 sha，再写引用：写引用后崩溃也能对账
                receipt.state = "committing"
                receipt.commit_sha = plan.commit_sha
                receipt.reason = None
                await self._save_receipt(receipt)
                sha = await asyncio.to_thread(self._finalize_commit, plan)
            except (ConflictError, BadRequestError, ValidationError) as exc:
                committed = await self._committed_for_review(review_uuid)
                if committed is not None and committed.commit_sha:
                    receipt.state = "committed"
                    receipt.commit_sha = committed.commit_sha
                    receipt.reason = None
                    await self._save_receipt(receipt)
                    return receipt.to_dict()
                receipt.state = "rejected"
                receipt.reason = str(getattr(exc, "message", exc))
                await self._save_receipt(receipt)
                raise
            except Exception as exc:
                receipt.state = "rejected"
                receipt.reason = f"提交失败：{exc}"
                await self._save_receipt(receipt)
                raise
            receipt.state = "committed"
            receipt.commit_sha = sha
            receipt.reason = None
            await self._save_receipt(receipt)
            return receipt.to_dict()

    async def _receipt_for_committed(
        self, review_uuid: uuid.UUID, request_key: str, committed: GitCommitReceipt
    ) -> GitCommitReceipt:
        """同一审阅已 committed：为新的 request_id 落一条同 sha 的回执。"""
        receipt = GitCommitReceipt(
            id=uuid.uuid4(),
            review_id=review_uuid,
            request_id=request_key,
            state="committed",
            commit_sha=committed.commit_sha,
        )
        stored = await self._insert_receipt(receipt)
        if stored.review_id != review_uuid:
            raise ConflictError(
                "request_id 已用于其他审阅记录",
                details={"request_id": request_key, "review_id": str(stored.review_id)},
            )
        return await self._reconcile(stored) if stored.state == "committing" else stored

    async def _committed_for_review(self, review_uuid: uuid.UUID) -> GitCommitReceipt | None:
        records = await self._receipts(review_id=review_uuid)
        for record in records:
            if record.state == "committed" and record.commit_sha:
                return record
        for record in records:
            if record.state == "committing":
                reconciled = await self._reconcile(record)
                if reconciled.state == "committed" and reconciled.commit_sha:
                    return reconciled
        return None

    async def _revalidate_scope(self, review: GitReview) -> None:
        """确认前复验「同一批证据」：项目目录、worktree、分支、基线与测试证据。

        全部只读：任一条不满足都在写任何 git 对象之前拒绝，HEAD / 索引 / 工作区不变。
        审阅记录是不可变的，但项目元数据、分支与磁盘内容可能在预览后变化。
        """
        root = Path(review.workspace_root)
        if not root.is_dir():
            raise ConflictError(
                f"工作区根目录不存在：{root}", details={"reason": "workspace_missing"}
            )
        resolved, project = await self._resolve_project_root(review.project_id)
        if resolved != root:
            raise ConflictError(
                f"项目「{project.name}」的工作目录已变化（审阅时：{root}，现在：{resolved}），"
                "请重新生成提交预览",
                details={
                    "reason": "workspace_root_changed",
                    "expected": str(root),
                    "actual": str(resolved),
                },
            )
        current_branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD")
        if (review.branch or "").strip() and current_branch != review.branch.strip():
            raise ConflictError(
                f"当前分支 {current_branch} 与审阅时的 {review.branch} 不一致，请重新生成提交预览",
                details={
                    "reason": "branch_changed",
                    "expected": review.branch,
                    "actual": current_branch,
                },
            )
        head = _git(root, "rev-parse", "HEAD")
        base_head = (review.base_head or "").strip()
        if head != base_head:
            raise ConflictError(
                "分支 HEAD 已移动，请重新生成提交预览",
                details={"reason": "head_moved", "expected": base_head, "actual": head},
            )
        await self._revalidate_evidence(review)

    async def _revalidate_evidence(self, review: GitReview) -> None:
        """审阅记录里的每条改动仍须有可用证据，且与当前这条提案是同一条记录。

        预览时冻结的 change_ids 就是"本次选中的提案"：逐条读回它们的 verification，
        缺失 / 跳过 / 失败 / 超时 / 退出码非 0 一律拒绝并点名路径。
        """
        change_ids = [str(change_id) for change_id in (review.change_ids or [])]
        if not change_ids:
            raise ConflictError(
                "审阅记录没有关联的改动，请重新生成提交预览",
                details={"reason": "missing_test_evidence", "paths": []},
            )
        reviewed_paths = {
            _path_key(item.get("path")) for item in (review.files or []) if isinstance(item, dict)
        }
        unverified: list[tuple[str, str]] = []
        verified_paths: set[str] = set()
        batch_id: str | None = None
        for change_id in change_ids:
            try:
                change = await self._container.proposal_repo.get(change_id)
            except NotFoundError as exc:
                raise ConflictError(
                    "审阅记录里的改动已不存在，请重新生成提交预览",
                    details={"reason": "missing_test_evidence", "paths": []},
                ) from exc
            if change.status != VirtualChangeStatus.APPLIED.value:
                raise ConflictError(
                    f"{change.file_path} 的提案状态已变为 {change.status}，请重新审阅",
                    details={
                        "reason": "change_not_applied",
                        "file_path": change.file_path,
                        "status": change.status,
                    },
                )
            if _path_key(change.file_path) not in reviewed_paths:
                raise ConflictError(
                    f"{change.file_path} 不在本次审阅的文件集合内，请重新生成提交预览",
                    details={"reason": "change_scope_changed", "file_path": change.file_path},
                )
            problem = _evidence_reason(change.verification)
            if problem is not None:
                unverified.append((change.file_path, problem))
                continue
            verified_paths.add(_path_key(change.file_path))
            if batch_id is None:
                batch_id = str(change.verification["batch_id"])
        # 审阅记录里每个路径都要有一条带证据的提案对应，不能漏（已点名的路径不重复）
        reported = {_path_key(path) for path, _ in unverified}
        uncovered = sorted(
            path for path in reviewed_paths if path not in verified_paths and path not in reported
        )
        if uncovered:
            unverified.extend((path, "缺少对应的已落盘提案或测试证据") for path in uncovered)
        if unverified:
            raise ConflictError(
                "以下文件缺少可用的测试证据，请重新运行测试后再提交："
                + "、".join(f"{path}（{problem}）" for path, problem in unverified),
                details={
                    "reason": "missing_test_evidence",
                    "paths": [path for path, _ in unverified],
                },
            )
        if review.test_batch_id and batch_id and review.test_batch_id != batch_id:
            raise ConflictError(
                "审阅记录里的测试批次已变化，请重新生成提交预览",
                details={
                    "reason": "test_batch_changed",
                    "expected": review.test_batch_id,
                    "actual": batch_id,
                },
            )
        await self._revalidate_selection(review, change_ids)

    async def _revalidate_selection(self, review: GitReview, change_ids: list[str]) -> None:
        """确认时重算「本次该提交哪几条提案」：同一路径不能有两条都未提交的修订。

        预览之后可能又落了新修订：同路径两条都未提交时无法判断该提交哪一条，
        必须拒绝（`ambiguous_revision`）；审阅记录里的提案已被更新的修订取代时同样拒绝。
        """
        try:
            selected, problems = await self._select_changes(review.task_id)
        except AIOSError as exc:
            raise ConflictError(
                "该任务已没有可提交的改动，请重新生成提交预览",
                details={"reason": "change_scope_changed"},
            ) from exc
        if problems:
            raise ConflictError(
                "；".join(message for _, message in problems),
                details={
                    "reason": "ambiguous_revision",
                    "paths": [path for path, _ in problems],
                },
            )
        selected_ids = {str(change.id) for change in selected}
        superseded = [change_id for change_id in change_ids if change_id not in selected_ids]
        if superseded:
            raise ConflictError(
                "审阅记录里的改动已被更新的提案取代，请重新生成提交预览",
                details={"reason": "change_superseded", "change_ids": superseded},
            )

    def _validate_review(self, review: GitReview) -> list[dict[str, Any]]:
        if not review.files:
            raise ConflictError(
                "审阅记录没有可提交的文件，请重新生成提交预览",
                details={"reason": "empty_review"},
            )
        base_head = (review.base_head or "").strip()
        if not _OBJECT_ID_RE.match(base_head):
            raise ConflictError(
                "审阅记录中的基线 HEAD 非法，请重新生成提交预览",
                details={"reason": "invalid_review"},
            )
        seen: set[str] = set()
        normalized: list[dict[str, Any]] = []
        for item in review.files:
            if not isinstance(item, dict):
                raise ConflictError(
                    "审阅记录格式非法，请重新生成提交预览",
                    details={"reason": "invalid_review"},
                )
            raw_path = item.get("path")
            if not isinstance(raw_path, str) or not raw_path.strip():
                raise ConflictError(
                    "审阅记录缺少文件路径，请重新生成提交预览",
                    details={"reason": "invalid_review"},
                )
            rel = safe_relative_path(raw_path).as_posix()
            if rel in seen:
                raise ConflictError(
                    f"审阅记录中路径重复：{rel}，请重新生成提交预览",
                    details={"reason": "duplicate_path", "file_path": rel},
                )
            seen.add(rel)
            kind = str(item.get("kind") or "modify").lower()
            if kind not in _VALID_KINDS:
                raise ConflictError(
                    f"审阅记录中 {rel} 的动作类型非法：{kind}",
                    details={"reason": "invalid_review", "file_path": rel},
                )
            mode = str(item.get("mode") or "100644")
            if kind != "delete" and mode not in _VALID_MODES:
                raise ConflictError(
                    f"审阅记录中 {rel} 的文件模式不受支持：{mode}",
                    details={"reason": "invalid_review", "file_path": rel},
                )
            blob = item.get("blob")
            if kind == "delete":
                blob = None
            elif not isinstance(blob, str) or not _OBJECT_ID_RE.match(blob):
                raise ConflictError(
                    f"审阅记录缺少 {rel} 的内容摘要，请重新生成提交预览",
                    details={"reason": "invalid_review", "file_path": rel},
                )
            normalized.append({"path": rel, "kind": kind, "blob": blob, "mode": mode})
        return normalized

    def _verify_reviewed_facts(
        self, root: Path, reviewed: list[dict[str, Any]], base_head: str
    ) -> list[tuple[dict[str, Any], bytes | None]]:
        """只读复验：HEAD 不改、不写对象库；返回 (条目, 同一份读取的字节)。"""
        verified: list[tuple[dict[str, Any], bytes | None]] = []
        for item in reviewed:
            rel = item["path"]
            kind = item["kind"]
            blob = item["blob"]
            relative = safe_relative_path(rel)
            target = resolve_within_root(root, relative)
            if kind == "delete":
                if target.exists() or target.is_symlink():
                    raise ConflictError(
                        f"{rel} 的删除审阅已过期（文件又存在），请重新审阅",
                        details={"reason": "content_changed_after_review", "file_path": rel},
                    )
                entries = self._index_entries(root, rel)
                if len(entries) > 1 or any(stage != "0" for _, _, stage in entries):
                    raise ConflictError(
                        f"{rel} 在暂存区存在冲突条目，请先解决后再提交",
                        details={"reason": "staged_content_changed", "file_path": rel},
                    )
                staged = entries[0][1] if entries else None
                if staged is not None:
                    base = self._tree_entry(root, base_head, rel)
                    if base is None or staged != base[1]:
                        raise ConflictError(
                            f"{rel} 在暂存区存在不同内容，请重新审阅",
                            details={"reason": "staged_content_changed", "file_path": rel},
                        )
                verified.append((item, None))
                continue
            if not target.is_file():
                raise ConflictError(
                    f"{rel} 当前不存在或不是普通文件，请重新审阅",
                    details={"reason": "content_changed_after_review", "file_path": rel},
                )
            try:
                current = target.read_bytes()
            except OSError as exc:
                raise ConflictError(
                    f"{rel} 无法读取，请重新审阅",
                    details={"reason": "content_changed_after_review", "file_path": rel},
                ) from exc
            if _blob_sha(current) != blob:
                raise ConflictError(
                    f"{rel} 在确认后被改动，请重新审阅差异后再提交",
                    details={"reason": "content_changed_after_review", "file_path": rel},
                )
            entries = self._index_entries(root, rel)
            if len(entries) > 1 or any(stage != "0" for _, _, stage in entries):
                raise ConflictError(
                    f"{rel} 在暂存区存在冲突条目，请先解决后再提交",
                    details={"reason": "staged_content_changed", "file_path": rel},
                )
            staged = entries[0][1] if entries else None
            if staged is not None and staged != blob:
                base = self._tree_entry(root, base_head, rel)
                if base is None or staged != base[1]:
                    raise ConflictError(
                        f"{rel} 被重新暂存了不同内容，请重新审阅",
                        details={"reason": "staged_content_changed", "file_path": rel},
                    )
            verified.append((item, current))
        return verified

    def _prepare_commit(self, review: GitReview, message: str) -> _CommitPlan:
        """校验事实并构造提交对象（不改 HEAD / 真实索引 / 工作区）。"""
        root = Path(review.workspace_root)
        if not root.is_dir():
            raise ConflictError(
                f"工作区根目录不存在：{root}", details={"reason": "workspace_missing"}
            )
        reviewed = self._validate_review(review)
        base_head = review.base_head.strip()
        head = _git(root, "rev-parse", "HEAD")
        if head != base_head:
            raise ConflictError(
                "分支 HEAD 已移动，请重新生成提交预览",
                details={"reason": "head_moved", "expected": base_head, "actual": head},
            )
        # 第一遍：全部只读复验，任一不通过都在写对象库之前整批拒绝
        verified = self._verify_reviewed_facts(root, reviewed, base_head)
        # 第二遍：用复验通过的同一份字节写对象库
        written: list[tuple[str, str, str | None, str]] = []
        for item, data in verified:
            rel = item["path"]
            kind = item["kind"]
            mode = item["mode"]
            if kind == "delete":
                written.append((rel, kind, None, mode))
                continue
            assert data is not None
            object_sha = _git(root, "hash-object", "-w", "--no-filters", "--stdin", stdin=data)
            if len(object_sha) == len(item["blob"]) and object_sha != item["blob"]:
                raise ConflictError(
                    f"{rel} 写入的对象与审阅摘要不一致，已拒绝",
                    details={"reason": "content_changed_after_review", "file_path": rel},
                )
            written.append((rel, kind, object_sha, mode))
        # 临时索引从基线 HEAD 开始：不复制真实索引，无关的已暂存改动不会进提交树
        zero = "0" * len(base_head)
        with tempfile.TemporaryDirectory() as tmp:
            temp_index = Path(tmp) / "index"
            env = {"GIT_INDEX_FILE": str(temp_index)}
            _git(root, "read-tree", base_head, env=env)
            lines: list[str] = []
            for rel, kind, object_sha, mode in written:
                if kind == "delete":
                    lines.append(f"0 {zero}\t{rel}")
                else:
                    lines.append(f"{mode} {object_sha}\t{rel}")
            self._update_index(root, lines, env=env)
            tree = _git(root, "write-tree", env=env)
        commit_sha = _git(
            root,
            "commit-tree",
            tree,
            "-p",
            base_head,
            "-F",
            "-",
            stdin=message.encode("utf-8"),
        )
        if not _OBJECT_ID_RE.match(commit_sha):
            raise ConflictError(
                "git commit-tree 返回了非法的提交标识",
                details={"reason": "invalid_commit", "tree": tree},
            )
        return _CommitPlan(
            root=root,
            base_head=base_head,
            commit_sha=commit_sha,
            tree_sha=tree,
            files=tuple(written),
        )

    def _finalize_commit(self, plan: _CommitPlan) -> str:
        """原子移动 HEAD 引用（带期望旧值），成功后只同步目标路径的真实索引。"""
        try:
            _git(plan.root, "update-ref", "HEAD", plan.commit_sha, plan.base_head)
        except ConflictError as exc:
            try:
                head = _git(plan.root, "rev-parse", "HEAD")
            except ConflictError:
                head = ""
            if not head:
                raise
            if head != plan.base_head:
                same_content = False
                try:
                    head_tree = _git(plan.root, "rev-parse", f"{head}^{{tree}}")
                    same_content = head_tree == plan.tree_sha and _is_ancestor(
                        plan.root, plan.base_head, head
                    )
                except ConflictError:
                    same_content = False
                if same_content:
                    # 并发请求/另一设备已从同一基线提交了同一棵树：复用它的提交
                    self._sync_real_index(plan)
                    return head
                raise ConflictError(
                    "分支 HEAD 已移动，请重新生成提交预览",
                    details={"reason": "head_moved", "expected": plan.base_head, "actual": head},
                ) from exc
            raise
        self._sync_real_index(plan)
        return plan.commit_sha

    def _sync_real_index(self, plan: _CommitPlan) -> None:
        """只把本次审阅的目标路径同步到新 HEAD；其他暂存内容原样保留。"""
        try:
            git_path = _git(plan.root, "rev-parse", "--git-path", "index")
            index_path = Path(git_path)
            if not index_path.is_absolute():
                index_path = plan.root / index_path
            if not index_path.exists():
                _git(plan.root, "read-tree", "HEAD")
                return
            zero = "0" * len(plan.base_head)
            lines: list[str] = []
            for rel, kind, object_sha, mode in plan.files:
                if kind == "delete":
                    lines.append(f"0 {zero}\t{rel}")
                else:
                    lines.append(f"{mode} {object_sha}\t{rel}")
            self._update_index(plan.root, lines)
        except ConflictError as exc:
            # 引用已移动，提交已经成功；索引同步失败只留痕，不回滚提交
            logger.warning(
                "reviewed_commit.index_sync_failed head=%s err=%s",
                plan.commit_sha[:7],
                exc.message,
            )

    @staticmethod
    def _update_index(root: Path, lines: list[str], *, env: dict[str, str] | None = None) -> None:
        if not lines:
            return
        payload = "".join(f"{line}\0" for line in lines).encode("utf-8")
        _git(root, "update-index", "-z", "--index-info", stdin=payload, env=env)

    def _resume_commit(self, review: GitReview, commit_sha: str) -> bool:
        """崩溃发生在 commit-tree 之后、update-ref 之前：复验后把同一提交写入引用。"""
        if not _OBJECT_ID_RE.match(commit_sha):
            return False
        root = Path(review.workspace_root)
        if not root.is_dir():
            return False
        try:
            reviewed = self._validate_review(review)
            base_head = review.base_head.strip()
            head = _git(root, "rev-parse", "HEAD")
            if head == commit_sha:
                return True
            if head != base_head:
                return False
            parent = _git(root, "rev-parse", f"{commit_sha}^")
            commit_tree = _git(root, "rev-parse", f"{commit_sha}^{{tree}}")
        except (ConflictError, ValidationError):
            return False
        if parent != base_head:
            return False
        # 已存在的提交必须恰好等于「基线 + 审阅内容」
        zero = "0" * len(base_head)
        lines: list[str] = []
        written: list[tuple[str, str, str | None, str]] = []
        for item in reviewed:
            rel = item["path"]
            kind = item["kind"]
            mode = item["mode"]
            try:
                entry = self._tree_entry(root, commit_sha, rel)
            except ConflictError:
                return False
            if kind == "delete":
                if entry is not None:
                    return False
                lines.append(f"0 {zero}\t{rel}")
                written.append((rel, kind, None, mode))
                continue
            if entry is None or entry[0] != mode or entry[1] != item["blob"]:
                return False
            lines.append(f"{mode} {item['blob']}\t{rel}")
            written.append((rel, kind, item["blob"], mode))
        try:
            with tempfile.TemporaryDirectory() as tmp:
                env = {"GIT_INDEX_FILE": str(Path(tmp) / "index")}
                _git(root, "read-tree", base_head, env=env)
                self._update_index(root, lines, env=env)
                tree = _git(root, "write-tree", env=env)
            if tree != commit_tree:
                return False
            self._verify_reviewed_facts(root, reviewed, base_head)
            _git(root, "update-ref", "HEAD", commit_sha, base_head)
        except (ConflictError, ValidationError):
            try:
                return _git(root, "rev-parse", "HEAD") == commit_sha
            except ConflictError:
                return False
        plan = _CommitPlan(
            root=root,
            base_head=base_head,
            commit_sha=commit_sha,
            tree_sha=tree,
            files=tuple(written),
        )
        self._sync_real_index(plan)
        return True

    async def _reconcile(self, record: GitCommitReceipt) -> GitCommitReceipt:
        """对账停在 committing 的回执：写引用后崩溃 / 写引用前崩溃都能回到同一提交。"""
        if record.state != "committing":
            return record
        if not record.commit_sha:
            # 还没算出提交对象，没有任何副作用；保留 committing 供 confirm 重试
            return record
        try:
            review = await self._get_review(record.review_id)
        except NotFoundError:
            record.state = "rejected"
            record.reason = "审阅记录已不存在，无法对账"
            await self._save_receipt(record)
            return record
        root = Path(review.workspace_root)
        if not root.is_dir():
            logger.info(
                "回执对账未完成：工作区不可用 request=%s root=%s",
                record.request_id,
                review.workspace_root,
            )
            return record
        committed = await asyncio.to_thread(_is_ancestor, root, record.commit_sha, "HEAD")
        if not committed:
            try:
                committed = await asyncio.to_thread(self._resume_commit, review, record.commit_sha)
            except Exception:  # noqa: BLE001 - 对账出错保留 committing，下次再试
                logger.exception(
                    "回执对账异常 request=%s sha=%s",
                    record.request_id,
                    record.commit_sha[:7],
                )
                return record
        if committed:
            record.state = "committed"
            record.reason = None
            await self._save_receipt(record)
            return record
        record.state = "rejected"
        record.reason = "提交未写入引用（进程中断且现场已变化），请重新确认"
        await self._save_receipt(record)
        return record

    async def receipt(
        self, *, review_id: str | None = None, request_id: str | None = None
    ) -> dict[str, Any] | None:
        """两端重复点击 / 断网重连后按 review_id 或 request_id 查询同一笔结果。"""
        review_uuid: uuid.UUID | None = None
        if review_id:
            try:
                review_uuid = uuid.UUID(str(review_id))
            except (ValueError, AttributeError) as exc:
                raise ValidationError(
                    f"review_id 不是合法的 UUID：{review_id}", details={"param": "review_id"}
                ) from exc
        request_key = (request_id or "").strip() or None
        record: GitCommitReceipt | None = None
        if request_key:
            record = await self._receipt(request_id=request_key)
            if record is not None and review_uuid is not None and record.review_id != review_uuid:
                return None
        if record is None and review_uuid is not None:
            record = await self._committed_for_review(review_uuid)
            if record is None:
                record = await self._receipt(review_id=review_uuid)
        if record is None:
            return None
        record = await self._reconcile(record)
        return record.to_dict()
