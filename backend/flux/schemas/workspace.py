"""Public proposal responses for the workspace review API."""

from typing import Generic, Literal, TypeVar

from pydantic import BaseModel

from flux.enums import ChangeKind, RecoveryResolution, VirtualChangeStatus


class ProposalVerification(BaseModel):
    batch_id: str
    status: Literal["passed", "failed", "skipped", "blocked", "interrupted"]
    command: str | None = None
    exit_code: int | None = None
    timed_out: bool | None = None
    output: str | None = None
    output_truncated: bool | None = None
    rollback: Literal["restored", "incomplete"] | None = None
    note: str | None = None


class WorkspaceChange(BaseModel):
    id: str
    project_id: str | None
    task_id: str | None
    group_id: str | None
    file_path: str
    kind: ChangeKind
    original_hash: str
    original_content: str
    proposed_content: str | None
    diff: str
    added_lines: int
    removed_lines: int
    hunks: int
    reason: str | None
    summary: str | None
    agent_source: str | None
    status: VirtualChangeStatus
    backup_path: str | None
    apply_error: str | None
    verification: ProposalVerification | None
    rejection_reason: str | None
    expires_at: str | None
    expired_reason: str | None
    recovery_resolution: RecoveryResolution | None


T = TypeVar("T")


class WorkspaceChangeResponse(BaseModel, Generic[T]):
    success: bool
    code: str
    message: str
    data: T
    metadata: dict[str, object]
