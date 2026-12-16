"""Git 客户端（主规格 §17.6；实施计划 ⑨）。

执行 status / diff / branch / checkout / commit / log 以及 fetch / pull / push /
克隆等远端操作。

四条硬约束：

1. **不用 shell**：一律 `subprocess.run(["git", ...])` 传参数列表，不做字符串拼接，
   文件路径再经 `safe_relative_path` 校验，杜绝命令注入与越出工作区根。
2. **只在工作区根下执行**：与 Apply Engine、Tester 同一个根（§7.6），未配置即拒绝。
3. **安全边界**：push 禁止 force 且必须显式 confirm=true；pull 有未提交改动拒绝且不
   自动 stash；当前分支与 main/master 禁止删除。
4. **fail-closed**：git 非零退出 / 超时一律抛 `GitError`，错误详情照搬 git 的原话，
   不猜结果、不吞错。
"""

from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from flux.core.virtual_workspace.apply_engine import resolve_workspace_root, safe_relative_path
from flux.errors import ConflictError, GitError, NotAGitRepositoryError, ValidationError
from flux.logging import get_logger

logger = get_logger(__name__)

# porcelain v1 的默认输出会把非 ASCII 路径转义成 \xxx，中文文件名会变成乱码；
# 全局关掉 quotepath，让路径以原样返回（人工审查要看得懂是哪个文件）。
_GIT_GLOBAL_ARGS = ("-c", "core.quotepath=false")

#: 受保护的主分支名：禁止删除
PROTECTED_BRANCHES = frozenset({"main", "master"})

#: 远端 / 克隆等网络操作的最短超时（秒）；配置值更大时用配置值
_NETWORK_TIMEOUT_SECONDS = 300.0

_TRACK_AHEAD_RE = re.compile(r"\bahead (\d+)")
_TRACK_BEHIND_RE = re.compile(r"\bbehind (\d+)")


def clean_branch_name(target: str, *, label: str = "分支名") -> str:
    """校验并规整分支名：拒绝空值、前导 `-`（选项注入）与空白/控制字符。"""
    name = (target or "").strip()
    if not name:
        raise ValidationError(f"{label}不能为空")
    if name.startswith("-") or any(
        ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in name
    ):
        raise ValidationError(f"非法的分支名：{target}", details={"target": target})
    return name


@dataclass(frozen=True)
class GitFileStatus:
    """`git status --porcelain` 里的一行：XY 两个状态位 + 路径。"""

    path: str
    # 暂存区状态位：M/A/D/R/C/U/?
    index_status: str
    # 工作区状态位
    worktree_status: str
    # 重命名/复制时记录原路径
    original_path: str | None = None

    @property
    def staged(self) -> bool:
        """暂存区里有改动（`git commit` 会带上的部分）。"""
        return self.index_status not in (" ", "?")

    @property
    def untracked(self) -> bool:
        return self.index_status == "?" and self.worktree_status == "?"

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "index_status": self.index_status,
            "worktree_status": self.worktree_status,
            "original_path": self.original_path,
            "staged": self.staged,
            "untracked": self.untracked,
        }


@dataclass(frozen=True)
class GitStatus:
    branch: str | None
    detached: bool
    files: tuple[GitFileStatus, ...]

    @property
    def clean(self) -> bool:
        return not self.files

    def to_dict(self) -> dict[str, Any]:
        return {
            "branch": self.branch,
            "detached": self.detached,
            "clean": self.clean,
            "files": [f.to_dict() for f in self.files],
        }


@dataclass(frozen=True)
class GitBranchInfo:
    """单个本地分支的 upstream / ahead-behind；拿不到就留 None，不编造。"""

    name: str
    current: bool
    upstream: str | None = None
    ahead: int | None = None
    behind: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "current": self.current,
            "upstream": self.upstream,
            "ahead": self.ahead,
            "behind": self.behind,
        }


@dataclass(frozen=True)
class GitBranches:
    """本地分支一览。detached 时 current 为 None（HEAD 不在任何分支上）。"""

    current: str | None
    detached: bool
    locals: tuple[str, ...]
    branches: tuple[GitBranchInfo, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "current": self.current,
            "detached": self.detached,
            "locals": list(self.locals),
            "branches": [branch.to_dict() for branch in self.branches],
        }


@dataclass(frozen=True)
class GitDiff:
    staged: bool
    paths: tuple[str, ...]
    text: str

    @property
    def empty(self) -> bool:
        return not self.text.strip()

    def to_dict(self) -> dict[str, Any]:
        return {
            "staged": self.staged,
            "paths": list(self.paths),
            "empty": self.empty,
            "text": self.text,
        }


@dataclass(frozen=True)
class GitCommit:
    sha: str
    short_sha: str
    message: str
    files: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "sha": self.sha,
            "short_sha": self.short_sha,
            "message": self.message,
            "files": list(self.files),
        }


@dataclass(frozen=True)
class GitLogEntry:
    sha: str
    short_sha: str
    author: str
    date: str
    subject: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "sha": self.sha,
            "short_sha": self.short_sha,
            "author": self.author,
            "date": self.date,
            "subject": self.subject,
        }


@dataclass(frozen=True)
class GitLog:
    entries: tuple[GitLogEntry, ...]
    path: str | None = None
    limit: int = 20

    def to_dict(self) -> dict[str, Any]:
        return {
            "entries": [entry.to_dict() for entry in self.entries],
            "path": self.path,
            "limit": self.limit,
        }


@dataclass(frozen=True)
class GitRemoteResult:
    """fetch / pull / push 的结果摘要。"""

    action: str
    output: str
    branch: str | None = None
    upstream: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "action": self.action,
            "output": self.output,
            "branch": self.branch,
            "upstream": self.upstream,
        }


def parse_status(output: str) -> GitStatus:
    """解析 `git status --porcelain=v1 --branch` 的输出。"""
    branch: str | None = None
    detached = False
    files: list[GitFileStatus] = []
    for line in output.splitlines():
        if line.startswith("## "):
            head = line[3:].strip()
            if head.startswith("HEAD (no branch)"):
                detached = True
            elif head.startswith("No commits yet on "):
                # 新建仓库还没有第一次提交，分支名仍然有效
                branch = head[len("No commits yet on ") :].split("...")[0].strip() or None
            else:
                # `main...origin/main [ahead 1]` → 取本地分支名
                branch = head.split("...")[0].split(" ")[0].strip() or None
            continue
        if len(line) < 4:
            continue
        index_status, worktree_status, raw_path = line[0], line[1], line[3:]
        original_path: str | None = None
        path = raw_path.strip()
        if " -> " in path:
            original_path, path = (part.strip() for part in path.split(" -> ", 1))
        files.append(
            GitFileStatus(
                path=path.strip('"'),
                index_status=index_status,
                worktree_status=worktree_status,
                original_path=original_path.strip('"') if original_path else None,
            )
        )
    return GitStatus(branch=branch, detached=detached, files=tuple(files))


def parse_branches(output: str) -> GitBranches:
    """解析 `git branch --format=%(HEAD) %(refname:short)` 的输出。

    detached HEAD 时 git 会列出 `(HEAD detached at <sha>)`，它不是分支，从 locals 里剔除。
    """
    names: list[str] = []
    current: str | None = None
    detached = False
    for line in output.splitlines():
        if not line.strip():
            continue
        marker, name = line[:1], line[1:].strip()
        if name.startswith("(HEAD detached"):
            detached = marker == "*"
            continue
        if marker == "*":
            current = name
        names.append(name)
    return GitBranches(current=current, detached=detached, locals=tuple(names))


def parse_branch_details(
    output: str,
    names: tuple[str, ...],
    current: str | None,
) -> tuple[GitBranchInfo, ...]:
    """解析 `git for-each-ref` 的分支 upstream / 跟踪计数输出。

    输出以 `%1f` 分隔 `short name / upstream short / upstream track`。没有 upstream
    时后两项为空，ahead/behind 保持 None；`gone` 或无法解析时同样留 None。
    """
    details: dict[str, tuple[str | None, str]] = {}
    for line in output.splitlines():
        if not line.strip():
            continue
        parts = line.split("\x1f")
        if len(parts) < 3:
            continue
        name = parts[0].strip()
        upstream = parts[1].strip() or None
        track = parts[2].strip()
        details[name] = (upstream, track)
    result: list[GitBranchInfo] = []
    for name in names:
        upstream, track = details.get(name, (None, ""))
        ahead: int | None = None
        behind: int | None = None
        if upstream and track != "gone":
            ahead_match = _TRACK_AHEAD_RE.search(track)
            behind_match = _TRACK_BEHIND_RE.search(track)
            if track == "" or ahead_match or behind_match:
                ahead = int(ahead_match.group(1)) if ahead_match else 0
                behind = int(behind_match.group(1)) if behind_match else 0
        result.append(
            GitBranchInfo(
                name=name,
                current=name == current,
                upstream=upstream,
                ahead=ahead,
                behind=behind,
            )
        )
    return tuple(result)


class GitClient:
    def __init__(
        self,
        *,
        workspace_root: str | Path | None = None,
        timeout_seconds: float = 30.0,
    ) -> None:
        self._configured_root = Path(workspace_root).expanduser() if workspace_root else None
        self._timeout = timeout_seconds

    @property
    def workspace_root(self) -> Path | None:
        """当前 Git 操作根（桌面端切换工作目录时由 Container 赋值）。"""
        return self._configured_root

    @workspace_root.setter
    def workspace_root(self, value: str | Path | None) -> None:
        self._configured_root = Path(value).expanduser() if value else None

    # --- 只读操作 ---

    def status(self, *, workspace_root: str | Path | None = None) -> GitStatus:
        root = self._root(workspace_root)
        # --untracked-files=all：默认 git 会把新增目录折叠成 `docs/`，前端按变更文件的完整路径
        # 匹配“可提交项”时就匹配不上，导致已落盘的新文件无法在 IDE 里提交。展开后逐文件列出。
        return parse_status(
            self._run("status", "--porcelain=v1", "--branch", "--untracked-files=all", root=root)
        )

    def diff(
        self,
        paths: list[str] | tuple[str, ...] | None = None,
        *,
        staged: bool = False,
        workspace_root: str | Path | None = None,
    ) -> GitDiff:
        root = self._root(workspace_root)
        relative = self._safe_paths(paths)
        args = ["diff"]
        if staged:
            args.append("--staged")
        if relative:
            args += ["--", *relative]
        return GitDiff(staged=staged, paths=tuple(relative), text=self._run(*args, root=root))

    def branches(self, *, workspace_root: str | Path | None = None) -> GitBranches:
        root = self._root(workspace_root)
        base = parse_branches(
            self._run("branch", "--format=%(HEAD) %(refname:short)", root=root)
        )
        refs = self._run(
            "for-each-ref",
            "--format=%(refname:short)%1f%(upstream:short)%1f%(upstream:track,nobracket)",
            "refs/heads",
            root=root,
        )
        return GitBranches(
            current=base.current,
            detached=base.detached,
            locals=base.locals,
            branches=parse_branch_details(refs, base.locals, base.current),
        )

    def log(
        self,
        *,
        limit: int = 20,
        path: str | None = None,
        workspace_root: str | Path | None = None,
    ) -> GitLog:
        """最近提交：sha / 作者 / 时间 / 标题，可按工作区相对路径过滤。"""
        root = self._root(workspace_root)
        count = max(1, min(int(limit), 200))
        relative = self._safe_paths([path] if path else None)
        fmt = "%H%x1f%h%x1f%an%x1f%aI%x1f%s"
        args = ["log", f"--max-count={count}", f"--format={fmt}"]
        if relative:
            args += ["--", *relative]
        try:
            output = self._run(*args, root=root)
        except GitError as exc:
            details = exc.details if isinstance(exc.details, dict) else {}
            stderr = str(details.get("stderr") or "")
            # 新建仓库还没有第一次提交：返回空列表而不是把 128 当故障
            if "does not have any commits yet" in stderr or "bad default revision 'HEAD'" in stderr:
                return GitLog(entries=(), path=relative[0] if relative else None, limit=count)
            raise
        entries: list[GitLogEntry] = []
        for line in output.splitlines():
            if not line.strip():
                continue
            parts = line.split("\x1f", 4)
            if len(parts) < 5:
                continue
            sha, short_sha, author, date, subject = parts
            entries.append(
                GitLogEntry(
                    sha=sha,
                    short_sha=short_sha,
                    author=author,
                    date=date,
                    subject=subject,
                )
            )
        return GitLog(
            entries=tuple(entries),
            path=relative[0] if relative else None,
            limit=count,
        )

    # --- 写操作 ---

    def checkout(
        self,
        target: str,
        *,
        create: bool = False,
        workspace_root: str | Path | None = None,
    ) -> GitBranches:
        """切换分支；`create=True` 时新建并切换（`git checkout -b`）。

        工作区有冲突改动时 git 自己会拒绝，我们照原样把错误抛出——不做任何自动 stash。
        """
        root = self._root(workspace_root)
        name = clean_branch_name(target)
        args = ["checkout", "-b", name] if create else ["checkout", name]
        self._run(*args, root=root)
        return self.branches(workspace_root=root)

    def stage(
        self,
        paths: list[str] | tuple[str, ...],
        *,
        workspace_root: str | Path | None = None,
    ) -> GitStatus:
        """Stage explicit workspace paths without touching any other files."""
        root = self._root(workspace_root)
        relative = self._safe_paths(paths)
        if not relative:
            raise ValidationError("至少指定一个要暂存的文件")
        self._run("add", "--", *relative, root=root)
        return self.status(workspace_root=root)

    def unstage(
        self,
        paths: list[str] | tuple[str, ...],
        *,
        workspace_root: str | Path | None = None,
    ) -> GitStatus:
        """Remove explicit paths from the index while preserving working-tree changes."""
        root = self._root(workspace_root)
        relative = self._safe_paths(paths)
        if not relative:
            raise ValidationError("至少指定一个要取消暂存的文件")
        self._run("restore", "--staged", "--", *relative, root=root)
        return self.status(workspace_root=root)

    def commit(
        self,
        message: str,
        *,
        paths: list[str] | tuple[str, ...] | None = None,
        workspace_root: str | Path | None = None,
    ) -> GitCommit:
        """创建一次提交。

        - 给了 `paths`：先 `git add` 这些文件，再只提交这些文件（其余改动留在工作区）。
        - 没给 `paths`：提交暂存区里已有的内容；暂存区为空时 git 会报"nothing to commit"，
          我们照原样抛出，不静默成功（fail-closed）。
        """
        root = self._root(workspace_root)
        text = (message or "").strip()
        if not text:
            raise ValidationError("提交信息不能为空")
        relative = self._safe_paths(paths)
        if relative:
            self._run("add", "--", *relative, root=root)
            self._run("commit", "-m", text, "--", *relative, root=root)
        else:
            self._run("commit", "-m", text, root=root)
        sha = self._run("rev-parse", "HEAD", root=root).strip()
        changed = self._run("show", "--name-only", "--format=", sha, root=root)
        files = tuple(line.strip() for line in changed.splitlines() if line.strip())
        logger.info("git.commit sha=%s files=%d message=%s", sha[:7], len(files), text)
        return GitCommit(sha=sha, short_sha=sha[:7], message=text, files=files)

    def delete_branch(
        self,
        name: str,
        *,
        workspace_root: str | Path | None = None,
    ) -> GitBranches:
        """删除本地分支（`git branch -d`，不强制删除未合并分支）。"""
        root = self._root(workspace_root)
        branch = clean_branch_name(name)
        if branch in PROTECTED_BRANCHES:
            raise ConflictError(
                f"不能删除受保护的主分支：{branch}",
                details={"reason": "protected_branch", "branch": branch},
            )
        status = self.status(workspace_root=root)
        if status.branch == branch:
            raise ConflictError(
                f"不能删除当前所在的分支：{branch}",
                details={"reason": "current_branch", "branch": branch},
            )
        self._run("branch", "-d", "--", branch, root=root, include_stderr=True)
        return self.branches(workspace_root=root)

    def fetch(self, *, workspace_root: str | Path | None = None) -> GitRemoteResult:
        """只拉取远端引用（更新 remote-tracking refs），不改工作区与本地分支。"""
        root = self._root(workspace_root)
        remotes = [
            line.strip() for line in self._run("remote", root=root).splitlines() if line.strip()
        ]
        if not remotes:
            raise ConflictError(
                "仓库没有配置远端（remote），无法拉取远端引用",
                details={"reason": "no_remote"},
            )
        output = self._run(
            "fetch",
            "--all",
            "--prune",
            root=root,
            include_stderr=True,
            timeout=self._network_timeout(),
        )
        branch = self.status(workspace_root=root).branch
        return GitRemoteResult(action="fetch", output=output.strip(), branch=branch)

    def pull(self, *, workspace_root: str | Path | None = None) -> GitRemoteResult:
        """快进拉取当前分支上游；工作区有未提交改动时拒绝且不自动 stash。"""
        root = self._root(workspace_root)
        status = self.status(workspace_root=root)
        if not status.clean:
            files = [item.path for item in status.files[:50]]
            raise ConflictError(
                f"工作区有 {len(status.files)} 个未提交改动，无法拉取；"
                "请先提交或清理后再试（不会自动 stash）",
                details={"reason": "dirty_worktree", "files": files},
            )
        if status.detached or not status.branch:
            raise ConflictError(
                "当前处于分离 HEAD 状态，无法拉取",
                details={"reason": "detached_head"},
            )
        upstream = self._upstream_of(root)
        if not upstream:
            raise ConflictError(
                f"当前分支 {status.branch} 未设置上游分支，无法拉取；请先设置上游后再试",
                details={"reason": "no_upstream", "branch": status.branch},
            )
        output = self._run(
            "pull",
            "--ff-only",
            "--no-edit",
            root=root,
            include_stderr=True,
            timeout=self._network_timeout(),
        )
        return GitRemoteResult(
            action="pull",
            output=output.strip(),
            branch=status.branch,
            upstream=upstream,
        )

    def push(
        self,
        *,
        confirm: bool = False,
        force: bool = False,
        workspace_root: str | Path | None = None,
    ) -> GitRemoteResult:
        """推送当前分支到上游：必须显式 confirm，禁止 force，无上游拒绝。"""
        root = self._root(workspace_root)
        if force:
            raise ValidationError(
                "禁止 force 推送", details={"reason": "force_not_allowed"}
            )
        if not confirm:
            raise ConflictError(
                "推送需要显式确认（confirm=true）",
                details={"reason": "confirm_required"},
            )
        status = self.status(workspace_root=root)
        if status.detached or not status.branch:
            raise ConflictError(
                "当前处于分离 HEAD 状态，无法推送",
                details={"reason": "detached_head"},
            )
        upstream = self._upstream_of(root)
        if not upstream:
            raise ConflictError(
                f"当前分支 {status.branch} 未设置上游分支，请先设置上游"
                f"（例如 git push -u origin {status.branch}）后再推送",
                details={"reason": "no_upstream", "branch": status.branch},
            )
        output = self._run(
            "push",
            root=root,
            include_stderr=True,
            timeout=self._network_timeout(),
        )
        return GitRemoteResult(
            action="push",
            output=output.strip(),
            branch=status.branch,
            upstream=upstream,
        )

    def clone(
        self,
        url: str,
        directory: str,
        *,
        branch: str | None = None,
        env: dict[str, str] | None = None,
        workspace_root: str | Path | None = None,
    ) -> str:
        """在指定工作区根下克隆仓库到相对目录（目录名经 safe_relative_path 校验）。"""
        root = self._root(workspace_root)
        target = safe_relative_path(directory)
        args = ["clone"]
        if branch is not None:
            args += ["--branch", clean_branch_name(branch)]
        args += ["--", url, target.as_posix()]
        return self._run(
            *args,
            root=root,
            env=env,
            include_stderr=True,
            timeout=self._network_timeout(),
        )

    # --- 内部 ---

    def _network_timeout(self) -> float:
        return max(self._timeout, _NETWORK_TIMEOUT_SECONDS)

    def _upstream_of(self, root: Path) -> str | None:
        try:
            output = self._run(
                "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}", root=root
            )
        except NotAGitRepositoryError:
            raise
        except GitError:
            return None
        return output.strip() or None

    def _root(self, override: str | Path | None) -> Path:
        return resolve_workspace_root(override if override is not None else self._configured_root)

    @staticmethod
    def _safe_paths(paths: list[str] | tuple[str, ...] | None) -> list[str]:
        return [str(safe_relative_path(p)) for p in (paths or [])]

    def _run(
        self,
        *args: str,
        root: Path,
        env: dict[str, str] | None = None,
        timeout: float | None = None,
        include_stderr: bool = False,
    ) -> str:
        command = ["git", *_GIT_GLOBAL_ARGS, *args]
        effective_timeout = timeout if timeout is not None else self._timeout
        run_env = {**os.environ, **env} if env else None
        try:
            completed = subprocess.run(  # noqa: S603 - 参数列表由本模块构造，不经 shell
                command,
                cwd=root,
                capture_output=True,
                text=True,
                # git 输出含非 ASCII（中文文件名/提交信息）时按 UTF-8 解码；
                # Windows 默认 locale 解码会抛 UnicodeDecodeError，直接打断 Git 集成。
                encoding="utf-8",
                errors="replace",
                timeout=effective_timeout,
                check=False,
                env=run_env,
            )
        except FileNotFoundError as exc:
            raise GitError(
                "未找到 git 命令，无法执行 Git 操作", details={"args": list(args)}
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise GitError(
                f"git {args[0]} 超时（{effective_timeout}s）",
                details={"args": list(args), "timeout_seconds": effective_timeout},
            ) from exc
        if completed.returncode != 0:
            stderr = (completed.stderr or "").strip()
            details = {
                "args": list(args),
                "exit_code": completed.returncode,
                "stderr": stderr,
            }
            if "not a git repository" in stderr:
                raise NotAGitRepositoryError(f"{root} 不是 Git 仓库", details=details)
            raise GitError(
                f"git {args[0]} 执行失败（exit={completed.returncode}）：{stderr}",
                details=details,
            )
        stdout = completed.stdout or ""
        if include_stderr:
            stderr = (completed.stderr or "").strip()
            if stderr:
                return f"{stdout.rstrip()}\n{stderr}".strip() if stdout.strip() else stderr
        return stdout
