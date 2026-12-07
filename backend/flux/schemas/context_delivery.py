"""Wire contract for source-backed task context."""

from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class ContextSource(BaseModel):
    type: str
    id: str
    version: str


class ContextRecord(BaseModel):
    source: ContextSource
    ref: str
    value: Any


class ContextBudget(BaseModel):
    unit: Literal["characters"]
    limit: int
    used: int
    required: int
    omitted: int


class ContextPackage(BaseModel):
    schema_version: Literal[2]
    project_id: str | None
    task_id: str
    purpose: str
    source_revision: str
    confirmed_decisions: list[ContextRecord]
    evidence: list[ContextRecord]
    unverified_claims: list[ContextRecord]
    open_questions: list[ContextRecord]
    refs: list[str]
    budget: ContextBudget


class ContextHandoff(BaseModel):
    schema_version: Literal[2]
    source_ref: str
    package: ContextPackage
    preview: str


class ContextHandoffResponse(BaseModel):
    success: bool
    code: str
    message: str
    data: ContextHandoff
    metadata: dict[str, Any]


class ContextExperienceRequest(BaseModel):
    content: str = Field(min_length=1, max_length=1800)
    refs: list[str] = Field(min_length=1, max_length=8)
    replaces: UUID | None = None
