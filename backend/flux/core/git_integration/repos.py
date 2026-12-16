"""多仓库路由与 GitHub 克隆（手机端 Git 工作流）。

`/git/*` 默认仍操作服务端配置的工作区根（保持单仓库旧行为）；带 `project_id`
时根目录只从该项目解析：`metadata.worktree` → `metadata.path`，两者都没有
或目录不可用就明确报错，**绝不回退到当前/最近打开的目录**。

仓库列表把本地已登记项目和已绑定 GitHub 账号下可见的仓库合并返回；未绑定
GitHub 账号时只返回本地仓库，不报错。克隆只写工作区根下的新目录，目录已存在
（含非空）直接拒绝，凭据只通过子进程环境变量传给 git，不写进 remote URL。
"""

from __future__ import annotations

import asyncio
import base64
import re
import shutil
import uuid
from pathlib import Path
from typing import Any

from flux.core.git_integration.client import clean_branch_name
from flux.core.virtual_workspace.apply_engine import resolve_workspace_root, safe_relative_path
from flux.errors import (
    AIOSError,
    BadRequestError,
    ConflictError,
    NotAGitRepositoryError,
    ValidationError,
)
from flux.models.project import Project

_OWNER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_REPO_NAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")


class GitRepoService:
    def __init__(self, container: Any) -> None:
        self._container = container

    # --- 项目 → 根目录（唯一的多仓库解析入口）---

    async def resolve_project_root(self, project_id: str | uuid.UUID) -> tuple[Path, Project]:
        project = await self._container.brain.get_project(project_id)
        meta = project.meta or {}
        candidate = meta.get("worktree") or meta.get("path")
        if not isinstance(candidate, str) or not candidate.strip():
            raise BadRequestError(
                f"项目「{project.name}」未配置本地工作目录"
                "（metadata.worktree 或 metadata.path），无法执行 Git 操作",
                details={
                    "reason": "no_workspace_root",
                    "project_id": str(project.id),
                },
            )
        try:
            root = resolve_workspace_root(candidate)
        except ValidationError as exc:
            raise ValidationError(
                f"项目「{project.name}」的工作目录不可用：{exc.message}",
                details={
                    "reason": "workspace_root_unavailable",
                    "project_id": str(project.id),
                    "workspace_root": str(candidate),
                },
            ) from exc
        return root, project

    async def resolve_root(self, project_id: str | uuid.UUID) -> Path:
        root, _ = await self.resolve_project_root(project_id)
        return root

    # --- 仓库列表 ---

    async def list_repos(self) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        projects = await self._container.brain.list_projects()
        items: list[dict[str, Any]] = []
        for project in projects:
            meta = project.meta or {}
            candidate = meta.get("worktree") or meta.get("path")
            if not isinstance(candidate, str) or not candidate.strip():
                continue
            items.append(
                await asyncio.to_thread(self._local_repo_view, project, candidate.strip())
            )
        github_items, github_meta = await self._github_repo_views()
        items.extend(github_items)
        return items, github_meta

    def _local_repo_view(self, project: Project, candidate: str) -> dict[str, Any]:
        view: dict[str, Any] = {
            "source": "local",
            "name": project.name,
            "project_id": str(project.id),
            "path": candidate,
            "remote_url": project.repository,
            "branch": None,
            "detached": False,
            "has_uncommitted_changes": None,
            "can_open": False,
            "reason": None,
        }
        try:
            root = resolve_workspace_root(candidate)
        except ValidationError as exc:
            view["reason"] = exc.message
            return view
        view["path"] = str(root)
        if not (root / ".git").exists():
            view["reason"] = f"目录不是 Git 仓库根目录（缺少 .git）：{root}"
            return view
        try:
            status = self._container.git_client.status(workspace_root=root)
        except NotAGitRepositoryError as exc:
            view["reason"] = exc.message
            return view
        except AIOSError as exc:
            view["reason"] = exc.message
            return view
        view.update(
            {
                "branch": status.branch,
                "detached": status.detached,
                "has_uncommitted_changes": not status.clean,
                "can_open": True,
                "reason": None,
            }
        )
        return view

    async def _github_repo_views(self) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        status = self._container.github.status()
        connected = bool(status.get("logged_in"))
        login = status.get("login")
        meta: dict[str, Any] = {
            "github_connected": connected,
            "github_login": login,
            "github_error": None,
        }
        if not connected:
            return [], meta
        try:
            listing = await self._container.github.list_repos(page=1, per_page=100)
        except AIOSError as exc:
            meta["github_error"] = exc.message
            return [], meta
        items: list[dict[str, Any]] = []
        for repo in listing.get("repos", []):
            if not isinstance(repo, dict):
                continue
            owner = repo.get("owner")
            name = repo.get("name")
            full_name = repo.get("full_name") or (
                f"{owner}/{name}" if owner and name else None
            )
            clone_url = (
                f"https://github.com/{full_name}.git" if full_name else repo.get("html_url")
            )
            items.append(
                {
                    "source": "github",
                    "name": name or full_name,
                    "project_id": None,
                    "full_name": full_name,
                    "owner": owner,
                    "repo": name,
                    "path": None,
                    "remote_url": repo.get("html_url") or clone_url,
                    "clone_url": clone_url,
                    "default_branch": repo.get("default_branch"),
                    "private": bool(repo.get("private")),
                    "branch": None,
                    "detached": False,
                    "has_uncommitted_changes": None,
                    "can_open": False,
                    "reason": "GitHub 仓库尚未克隆到本地，请先克隆",
                }
            )
        return items, meta

    # --- 克隆 ---

    async def clone_repo(
        self,
        *,
        owner: str,
        repo: str,
        branch: str | None = None,
    ) -> dict[str, Any]:
        clean_owner = (owner or "").strip()
        clean_repo = (repo or "").strip()
        self._validate_clone_target(clean_owner, clean_repo)
        branch_name: str | None = None
        if branch is not None:
            branch_name = clean_branch_name(branch)
        base = resolve_workspace_root(self._container.settings.workspace_root)
        target_rel = safe_relative_path(clean_repo)
        target = base / target_rel
        if target.exists() or target.is_symlink():
            raise ConflictError(
                f"目标目录已存在：{target}，请先移走或重命名后再克隆",
                details={"reason": "directory_exists", "path": str(target)},
            )
        token = self._container.github.require_token()
        clone_url = f"https://github.com/{clean_owner}/{clean_repo}.git"
        env = self._clone_env(token)

        def _do_clone() -> None:
            try:
                self._container.git_client.clone(
                    clone_url,
                    target_rel.as_posix(),
                    branch=branch_name,
                    env=env,
                    workspace_root=base,
                )
            except Exception:
                if target.exists() or target.is_symlink():
                    shutil.rmtree(target, ignore_errors=True)
                raise

        await asyncio.to_thread(_do_clone)
        try:
            branches = await asyncio.to_thread(
                self._container.git_client.branches, workspace_root=target
            )
            project = await self._container.brain.create_project(
                name=clean_repo,
                repository=clone_url,
                meta={
                    "worktree": str(target),
                    "remote_url": clone_url,
                    "github_owner": clean_owner,
                    "github_repo": clean_repo,
                },
            )
        except Exception:
            shutil.rmtree(target, ignore_errors=True)
            raise
        return {
            "project_id": str(project.id),
            "name": project.name,
            "path": str(target),
            "repository": project.repository,
            "remote_url": clone_url,
            "branch": branches.current,
            "detached": branches.detached,
            "project": project.to_dict(),
        }

    @staticmethod
    def _validate_clone_target(owner: str, repo: str) -> None:
        if not _OWNER_RE.match(owner) or owner in {".", ".."}:
            raise ValidationError(
                f"非法的 GitHub 所有者名称：{owner}", details={"param": "owner"}
            )
        if (
            not _REPO_NAME_RE.match(repo)
            or repo in {".", ".."}
            or repo.lower() == ".git"
        ):
            raise ValidationError(f"非法的仓库名称：{repo}", details={"param": "repo"})
        safe_relative_path(repo)

    @staticmethod
    def _clone_env(token: str) -> dict[str, str]:
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode("ascii")
        return {
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
            "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}",
        }
