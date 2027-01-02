"""数据模型包。

导入全部模型，保证 Base.metadata 完整（Alembic autogenerate 依赖这一点）。
"""

from flux.models.agent import Agent, AgentExecutionLog, AgentSkill
from flux.models.agent_capability import AgentCapability
from flux.models.agent_installation import AgentInstallation
from flux.models.agent_run import AgentRun
from flux.models.agent_token import AgentToken
from flux.models.api_key import ApiKey
from flux.models.apply_batch import ApplyBatch
from flux.models.artifact import Artifact, ArtifactAsset, ArtifactVersion
from flux.models.automation import Automation, AutomationRun
from flux.models.base import Base
from flux.models.bot_link import FluxBotLink
from flux.models.connector import ConnectorConfig, ConnectorLog
from flux.models.context import ContextBlob, ContextStep, ContextStepToken
from flux.models.context_delivery import ContextHandoffRef, ContextRunInput
from flux.models.file_library import FileLibraryEntry
from flux.models.git_review import GitCommitReceipt, GitReview
from flux.models.group import (
    ChatGroup,
    ChatGroupEpoch,
    ChatGroupMember,
    ChatGroupMemberState,
    ChatGroupMemory,
    ChatGroupMessage,
)
from flux.models.imported_capability import ImportedCapability
from flux.models.knowledge import KnowledgeChunk, KnowledgeDocument
from flux.models.memory import MemoryEntry, ProjectMemoryNote
from flux.models.project import Project, ProjectMemory
from flux.models.run_trace import RunTraceItem
from flux.models.runtime_session import TaskRuntimeSession
from flux.models.supervisor import (
    SupervisorAssignment,
    SupervisorDigest,
    SupervisorEval,
    SupervisorMandate,
    SupervisorOutbox,
    SupervisorPolicy,
    SupervisorReport,
    SupervisorSettings,
    SupervisorSource,
    SupervisorSubscription,
    SupervisorThread,
    SupervisorTicket,
    SupervisorTrigger,
)
from flux.models.task import Task, TaskMessage, TaskTurn, TurnInferenceRef
from flux.models.task_memory import TaskMemoryCard
from flux.models.team import TeamJob, TeamMessage, TeamSettings
from flux.models.terminal import TerminalEvent, TerminalSession
from flux.models.usage import UsageRecord, UsageSnapshot
from flux.models.user import Organization, OrganizationMember, ProviderAccount, User
from flux.models.wechat import WechatSession
from flux.models.workspace import VirtualChange

__all__ = [
    "Agent",
    "AgentCapability",
    "AgentExecutionLog",
    "AgentInstallation",
    "AgentRun",
    "AgentSkill",
    "AgentToken",
    "FluxBotLink",
    "ApiKey",
    "ApplyBatch",
    "Artifact",
    "ArtifactAsset",
    "ArtifactVersion",
    "Automation",
    "AutomationRun",
    "Base",
    "ChatGroup",
    "ChatGroupEpoch",
    "ChatGroupMember",
    "ChatGroupMemberState",
    "ChatGroupMemory",
    "ChatGroupMessage",
    "ConnectorConfig",
    "ConnectorLog",
    "FileLibraryEntry",
    "GitCommitReceipt",
    "GitReview",
    "ContextBlob",
    "ContextHandoffRef",
    "ContextRunInput",
    "ContextStep",
    "ContextStepToken",
    "ImportedCapability",
    "KnowledgeChunk",
    "KnowledgeDocument",
    "MemoryEntry",
    "Organization",
    "OrganizationMember",
    "Project",
    "ProjectMemory",
    "ProjectMemoryNote",
    "ProviderAccount",
    "RunTraceItem",
    "SupervisorAssignment",
    "SupervisorDigest",
    "SupervisorEval",
    "SupervisorMandate",
    "SupervisorOutbox",
    "SupervisorPolicy",
    "SupervisorReport",
    "SupervisorSettings",
    "SupervisorSource",
    "SupervisorSubscription",
    "SupervisorThread",
    "SupervisorTicket",
    "SupervisorTrigger",
    "Task",
    "TeamJob",
    "TeamMessage",
    "TeamSettings",
    "TaskMemoryCard",
    "TaskMessage",
    "TaskTurn",
    "TurnInferenceRef",
    "TaskRuntimeSession",
    "TerminalEvent",
    "TerminalSession",
    "UsageRecord",
    "UsageSnapshot",
    "User",
    "VirtualChange",
    "WechatSession",
]
