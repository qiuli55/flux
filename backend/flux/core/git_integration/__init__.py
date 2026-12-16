"""Git 集成（主规格 §17.6；实施计划 ⑨）。"""

from flux.core.git_integration.client import (
    PROTECTED_BRANCHES,
    GitBranches,
    GitBranchInfo,
    GitClient,
    GitCommit,
    GitDiff,
    GitFileStatus,
    GitLog,
    GitLogEntry,
    GitRemoteResult,
    GitStatus,
    clean_branch_name,
    parse_branch_details,
    parse_branches,
    parse_status,
)
from flux.core.git_integration.repos import GitRepoService
from flux.core.git_integration.service import GitService

__all__ = [
    "PROTECTED_BRANCHES",
    "GitBranchInfo",
    "GitBranches",
    "GitClient",
    "GitCommit",
    "GitDiff",
    "GitFileStatus",
    "GitLog",
    "GitLogEntry",
    "GitRemoteResult",
    "GitRepoService",
    "GitService",
    "GitStatus",
    "clean_branch_name",
    "parse_branch_details",
    "parse_branches",
    "parse_status",
]
