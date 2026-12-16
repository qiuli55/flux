"""按审阅记录提交（G1 项目归属 / G2 不可变审阅 / G4 按 blob 构造树 / G5 幂等回执）。

与旧的 `/git/commit`（按路径 git add 整份文件）不同，这条链路：

- 预览时把项目、worktree、分支、基线 HEAD、各路径预期 blob / 模式与测试批次
  冻结成不可变的 GitReview；
- 确认时先复验 HEAD 与磁盘内容仍等于审阅版，再用**临时索引 + hash-object**
  从审阅内容构造提交树，工作区与其他路径的暂存内容全程不动；
- request_id / review_id 幂等：重复点击、双端同发、写引用后崩溃都能拿到同一回执。
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from flux.core.virtual_workspace.apply_engine import (
    resolve_workspace_root,
    safe_relative_path,
)
from flux.enums import VirtualChangeStatus
from flux.errors import BadRequestError, ConflictError, NotFoundError, ValidationError
from flux.logging import get_logger
from flux.models.git_review import GitCommitReceipt, GitReview
from flux.models.project import Project

logger = get_logger(__name__)


def _blob_sha(data: bytes) -> str:
    """Git blob 对象 id（sha1 仓库）：与 `git hash-object` 的结果一致。"""
    return hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()  # noqa: S324


def _git(root: Path, *args: str, stdin: bytes | None = None, env: dict | None = None) -> str:
    """同步执行 git；只允许本模块构造参数，不经 shell。"""
    completed = subprocess.run(  # noqa: S603
        ["git", *args],
        cwd=root,
        input=stdin,
        capture_output=True,
        timeout=30,
        env={**os.environ, **(env or {})},
    )
    if completed.returncode != 0:
        raise ConflictError(
            f"git {' '.join(args[:2])} 失败：{completed.stderr.decode('utf-8', 'replace').strip()[:300]}",
            details={"git_args": list(args[:2])},
        )
    return completed.stdout.decode("utf-8", "replace").strip()


class ReviewedCommitService:
    def __init__(self, container: Any) -> None:
        self._container = container

    @property
    def _sessions(self) -> async_sessionmaker[AsyncSession]:
        return self._container.session_factory

    async def _get_review(self, review_id: uuid.UUID) -> GitReview:
        async with self._sessions() as session:
            review = await session.get(GitReview, review_id)
            if review is None:
                raise NotFoundError(f"审阅记录 {review_id} 不存在")
            return review

    async def _receipt(self, **filters: Any) -> GitCommitReceipt | None:
        async with self._sessions() as session:
            query = select(GitCommitReceipt)
            for key, value in filters.items():
                query = query.where(getattr(GitCommitReceipt, key) == value)
            return await session.scalar(query.order_by(GitCommitReceipt.created_at.desc()))

    async def _save_receipt(self, receipt: GitCommitReceipt) -> None:
        async with self._sessions() as session:
            await session.merge(receipt)
            await session.commit()

    # --- 项目归属（G1） ---

    async def _resolve_root(self, task: Any) -> tuple[Path, Any]:
        if task.project_id is None:
            raise BadRequestError("任务未关联项目，无法提交到 Git 仓库", details={"reason": "no_project"})
        async with self._sessions() as session:
            project = await session.get(Project, task.project_id)
        if project is None:
            raise BadRequestError("项目不存在", details={"reason": "project_missing"})
        meta = project.meta or {}
        candidate = (
            meta.get("worktree")
            or meta.get("path")
            or self._container.settings.workspace_root
        )
        root = resolve_workspace_root(candidate)
        if not (root / ".git").exists():
            raise BadRequestError(
                f"项目根目录 {root} 不是 Git 仓库（没有 .git）",
                details={"reason": "not_a_git_repo"},
            )
        return root, project

    # --- 预览（G1/G2） ---

    async def preview(self, task_id: str) -> dict[str, Any]:
        task = await self._container.task_repo.get(uuid.UUID(task_id))
        root, project = await self._resolve_root(task)
        changes = await self._container.proposal_repo.list(
            task_id=task.id, status=VirtualChangeStatus.APPLIED
        )
        if not changes:
            raise BadRequestError(
                "该任务没有已批准且已落盘的改动，先审阅并应用提案",
                details={"reason": "no_applied_changes"},
            )
        base_head = _git(root, "rev-parse", "HEAD")
        branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD")
        files: list[dict[str, Any]] = []
        reasons: list[str] = []
        test_batch_id: str | None = None
        test_exit_code: int | None = None
        for change in changes:
            rel = safe_relative_path(change.file_path).as_posix()
            kind = (change.kind or "modify").lower()
            mode = self._existing_mode(root, rel) or "100644"
            if kind == "delete":
                files.append({"path": rel, "kind": "delete", "blob": None, "mode": mode})
                if (root / rel).exists():
                    reasons.append(f"{rel} 删除后文件又存在，请重新审阅")
                continue
            expected = change.proposed_content
            if expected is None:
                reasons.append(f"{rel} 缺少审阅内容")
                continue
            blob = _blob_sha(expected.encode("utf-8"))
            files.append({"path": rel, "kind": kind, "blob": blob, "mode": mode})
            try:
                current = (root / rel).read_bytes()
            except OSError:
                reasons.append(f"{rel} 当前无法读取，请重新审阅")
                continue
            if _blob_sha(current) != blob:
                reasons.append(f"{rel} 在确认后被改动，请重新审阅差异")
            verification = change.verification or {}
            if test_batch_id is None and verification.get("batch_id"):
                test_batch_id = str(verification["batch_id"])
                code = verification.get("exit_code", verification.get("test_exit_code"))
                test_exit_code = int(code) if isinstance(code, int) else None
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
        result = review.to_dict()
        result["can_commit"] = not reasons
        result["reason"] = "；".join(reasons) if reasons else None
        return result

    @staticmethod
    def _existing_mode(root: Path, rel: str) -> str | None:
        try:
            out = _git(root, "ls-files", "--stage", "--", rel)
        except ConflictError:
            return None
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 4 and parts[3] == rel:
                return parts[0]
        return None

    # --- 确认提交（G3/G4/G5） ---

    async def confirm(
        self, *, review_id: str, request_id: str, message: str
    ) -> dict[str, Any]:
        if not (request_id or "").strip():
            raise ValidationError("request_id 不能为空（用于幂等）", details={"param": "request_id"})
        if not (message or "").strip():
            raise ValidationError("提交说明不能为空", details={"param": "message"})
        review_uuid = uuid.UUID(review_id)
        # 幂等：同一 request 直接回；同一审阅已提交过，任何设备都拿同一回执
        existing = await self._receipt(request_id=request_id)
        if existing is not None:
            return existing.to_dict()
        committed = await self._receipt(review_id=review_uuid, state="committed")
        if committed is not None:
            return committed.to_dict()
        review = await self._get_review(review_uuid)
        receipt = GitCommitReceipt(
            id=uuid.uuid4(), review_id=review_uuid, request_id=request_id, state="committing"
        )
        await self._save_receipt(receipt)
        try:
            sha = await asyncio.to_thread(self._commit_reviewed, review, message)
            receipt.state = "committed"
            receipt.commit_sha = sha
        except (ConflictError, BadRequestError, ValidationError) as exc:
            receipt.state = "rejected"
            receipt.reason = str(getattr(exc, "message", exc))
            await self._save_receipt(receipt)
            raise
        await self._save_receipt(receipt)
        return receipt.to_dict()

    def _commit_reviewed(self, review: GitReview, message: str) -> str:
        """从审阅内容构造提交树；拒绝时 HEAD / 索引 / 工作区均保持原样。"""
        root = Path(review.workspace_root)
        head = _git(root, "rev-parse", "HEAD")
        if head != review.base_head:
            raise ConflictError(
                "分支 HEAD 已移动，请重新生成提交预览",
                details={"reason": "head_moved", "expected": review.base_head, "actual": head},
            )
        # 先读一次磁盘并核对 blob：内容一旦与审阅不符即拒绝；通过后才写对象库
        blobs: dict[str, tuple[str, str]] = {}
        for item in review.files or []:
            rel = safe_relative_path(item["path"]).as_posix()
            kind = item.get("kind") or "modify"
            mode = item.get("mode") or "100644"
            if kind == "delete":
                if (root / rel).exists():
                    raise ConflictError(
                        f"{rel} 的删除审阅已过期（文件又存在），请重新审阅",
                        details={"reason": "content_changed_after_review", "file_path": rel},
                    )
                continue
            current = (root / rel).read_bytes() if (root / rel).exists() else b""
            if _blob_sha(current) != item["blob"]:
                raise ConflictError(
                    f"{rel} 在确认后被改动，请重新审阅差异后再提交",
                    details={"reason": "content_changed_after_review", "file_path": rel},
                )
            staged = self._staged_blob(root, rel)
            if staged is not None and staged != item["blob"]:
                raise ConflictError(
                    f"{rel} 被重新暂存了不同内容，请重新审阅",
                    details={"reason": "staged_content_changed", "file_path": rel},
                )
            sha = _git(root, "hash-object", "-w", "--stdin", stdin=current)
            blobs[rel] = (sha, mode)
        # 临时索引 = 真实索引的副本：其他路径的暂存内容全程不动
        with tempfile.TemporaryDirectory() as tmp:
            temp_index = Path(tmp) / "index"
            real_index = root / ".git" / "index"
            if real_index.exists():
                temp_index.write_bytes(real_index.read_bytes())
            else:
                _git(root, "read-tree", "HEAD", env={"GIT_INDEX_FILE": str(temp_index)})
            env = {"GIT_INDEX_FILE": str(temp_index)}
            for item in review.files or []:
                rel = safe_relative_path(item["path"]).as_posix()
                if (item.get("kind") or "modify") == "delete":
                    _git(root, "update-index", "--remove", "--", rel, env=env)
                    continue
                sha, mode = blobs[rel]
                _git(root, "update-index", "--cacheinfo", f"{mode},{sha},{rel}", env=env)
            tree = _git(root, "write-tree", env=env)
            sha = _git(root, "commit-tree", tree, "-p", review.base_head, "-m", message)
            # 原子移动引用：HEAD 必须仍是审阅基线，否则拒绝（不发生半提交）
            _git(root, "update-ref", "HEAD", sha, review.base_head)
        # 提交后让目标路径的真实索引与新 HEAD 一致；其他路径保持原暂存/工作区字节
        for item in review.files or []:
            rel = safe_relative_path(item["path"]).as_posix()
            if (item.get("kind") or "modify") == "delete":
                _git(root, "update-index", "--remove", "--", rel)
                continue
            sha, mode = blobs[rel]
            _git(root, "update-index", "--cacheinfo", f"{mode},{sha},{rel}")
        return sha

    @staticmethod
    def _staged_blob(root: Path, rel: str) -> str | None:
        try:
            out = _git(root, "ls-files", "--stage", "--", rel)
        except ConflictError:
            return None
        for line in out.splitlines():
            parts = line.split()
            if len(parts) >= 4 and parts[3] == rel:
                return parts[1]
        return None

    async def receipt(self, *, review_id: str | None = None, request_id: str | None = None) -> dict[str, Any] | None:
        """两端重复点击 / 断网重连后按 review_id 或 request_id 查询同一笔结果。"""
        record: GitCommitReceipt | None = None
        if request_id:
            record = await self._receipt(request_id=request_id)
        if record is None and review_id:
            record = await self._receipt(review_id=uuid.UUID(review_id))
        if record is None:
            return None
        # 写引用后崩溃留下的 committing 回执：sha 已在库里，用祖先关系对账
        if record.state == "committing" and record.commit_sha:
            try:
                review = await self._get_review(record.review_id)
                root = Path(review.workspace_root)
                _git(root, "merge-base", "--is-ancestor", record.commit_sha, "HEAD")
                record.state = "committed"
                await self._save_receipt(record)
            except Exception:
                logger.info("回执对账未完成 request=%s", record.request_id)
        return record.to_dict()
