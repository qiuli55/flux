"""任务模型（主规格 §11.2 / §5.2）。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    false,
)
from sqlalchemy.orm import Mapped, mapped_column

from flux.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Task(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "tasks"

    project_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=True
    )
    description: Mapped[str] = mapped_column(Text)
    context_source_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    # 取值见 flux.enums.TaskStatus
    status: Mapped[str] = mapped_column(String(32), index=True, default="pending")
    # 累计成本；未配置供应商计价时为 None（不臆造价格，主规格 §15.4）
    cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    result: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # 调度优先级：数字越小越优先（主规格 §5.1 调度依据）。本列不在 §11.2 原始定义内，
    # 属附录 A 裁决 A20 的增列：API 已暴露 priority，不落库会导致重启后取值不一致。
    priority: Mapped[int] = mapped_column(
        Integer, nullable=False, default=100, server_default="100"
    )
    # 执行该任务的 Agent。附录 A 裁决 A21：暂不设外键——M1 的 agents 表尚无写入路径，
    # 加 FK 会让带 agent_id 的建任务在 PostgreSQL 上必然失败；待 Agent 持久化落地后补 FK。
    agent_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    # 任务级决策策略（文档 §5）：auto = Agent 按默认方案自行拍板，manual = 遇决策点暂停等用户。
    # 取值见 flux.enums.DecisionMode；列级默认与 DecisionMode.AUTO 一致。
    decision_mode: Mapped[str] = mapped_column(
        String(16), nullable=False, default="auto", server_default="auto"
    )
    # 对话级权限模式（2026-10-25）：plan = 只读+计划文档 / normal = 高风险命令审批 /
    # full = 跳过逐步审批（受保护对象仍逐次问）。取值见 flux.enums.PermissionMode。
    # 团队模式：本对话是否允许主 Agent 调用 team.spawn 派子 Agent 协同。
    team_job_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, index=True)
    wake_policy: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    context_compact_seq: Mapped[int | None]
    team_slot: Mapped[str | None] = mapped_column(String(32))
    team_mode: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    # 切换只影响后续消息：Run 启动时把当前值快照进 agent_runs.permission_mode。
    permission_mode: Mapped[str] = mapped_column(
        String(16), nullable=False, default="normal", server_default="normal"
    )
    # 思考档位（R2，2026-12-01）：none / low / medium / high，对应用户可见的
    # 关闭 / 低 / 中 / 高。只影响下一轮 Run 的请求参数；是否可用由
    # flux.core.agent_runtime.thinking 按 runtime + 模型判定。
    thinking_level: Mapped[str] = mapped_column(
        String(16), nullable=False, default="none", server_default="none"
    )
    # 需求确认六维度（文档 §4 P0-06）。结构 {"items": [{label, value}], "actor": ...}，
    # actor 取 assistant / user；用户改过之后以最后一次写入为准，执行时用的就是最终版本。
    confirmation: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # 决策点历史（文档 §5）：一个列表，每个元素是一个决策点记录；status=pending 的那条是"正等人选"。
    decisions: Mapped[list | None] = mapped_column(JSON, nullable=True)
    # 该任务触发的 DSH Run（P0-05）。Run 结束时靠它把终态回写到任务上。
    run_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    # 任务级模型覆盖（移动端对话页切换 Agent 的模型）；None = 用该 Agent runtime 的默认模型。
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # 任务级模型来自哪条 key 库条目；None = 原生模型（不需要 key 库凭据）。
    # 与 model 一起构成完整选择；切换 Agent 时两者同时清空。
    api_key_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True, index=True
    )
    # 来源已移除（2026-12-02）：任务原来引用/订阅的模型来源被删除后置 True。
    # 此时 model 仍保留（界面据此显示「来源已移除」，而不是误以为回到默认模型），
    # 但 api_key_id 会清空；必须重新选择来源后才能再次启动 Run。
    source_removed: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="0"
    )
    #: 被移除的来源标识，如 `key:<uuid>`；与 source_removed 一起用于提示与重新选择。
    removed_source_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    # 排队切换的目标 Agent（2026-10-27）：任务执行中切换 Agent 时只记在这里，
    # 等本轮 Run 真正收尾后再应用，避免中途换人把当前进度交给另一个 Agent。
    pending_agent_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    # 对话来源（2026-11-03）：chat = 首页普通对话；assistant = 助理页的助理对话。
    # 助理对话是真实任务（能跑 Agent、选模型），但不进首页对话列表。
    # 取值见 flux.enums.TaskOrigin；旧数据由 server_default 补成 chat。
    origin: Mapped[str] = mapped_column(
        String(16), nullable=False, default="chat", server_default="chat", index=True
    )
    # 会话启动时的执行 Agent 附加能力快照（R5）：运行中改设置不影响当前会话。
    # 结构见 flux.core.agent_capabilities：五个布尔值。旧数据为空 = 用默认值。
    agent_capabilities: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # 本次运行的工作目录（R6 自动化）：为空 = 用 runtime / 服务端默认工作区。
    workspace_root: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    # 该任务由哪条自动化创建（R6）：用于禁止把运行中任务权限调到高于已保存模式。
    automation_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), nullable=True, index=True
    )
    # Bot 档案（2026-11-04）：每条对话都视为一个 bot，群聊里用它展示身份。
    # 头像不允许上传图片，只由「形状 × 颜色」组合而成（取值见 flux.core.group.avatar）。
    bot_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    avatar_shape: Mapped[str] = mapped_column(
        String(32), nullable=False, default="circle", server_default="circle"
    )
    avatar_color: Mapped[str] = mapped_column(
        String(32), nullable=False, default="violet", server_default="violet"
    )
    # 客户端幂等键（丢回执重试去重）：同一 client_request_id 重复提交返回原任务。
    client_request_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True, unique=True, index=True
    )
    # --- 模型来源与选择版本（内置模型实施单 §5.3 / §7.1）---
    # 取值见 flux.enums.ModelSource：native / byok / flux。三来源互斥，只有 flux 允许内置商品。
    # 历史记录升级时由迁移按 api_key_id 是否为空回填 byok / native，绝不回填 flux。
    model_source: Mapped[str | None] = mapped_column(String(16), nullable=True)
    # 内置商品与不可变报价版本；只有 flux 允许非空，byok / native 必须为空。
    offer_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    price_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # 选择版本：切换模型时 +1，客户端用 expected_selection_revision 做条件更新。
    selection_revision: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # 取值见 flux.enums.SelectionState：ready / needs_reselection / upgrade_required / unsettled。
    selection_state: Mapped[str | None] = mapped_column(String(32), nullable=True)

    def pending_decision(self) -> dict | None:
        """当前正等用户选择的那条决策点记录；没有则返回 None。"""
        for record in reversed(self.decisions or []):
            if isinstance(record, dict) and record.get("status") == "pending":
                return record
        return None

    def to_dict(self) -> dict[str, Any]:
        """任务的标准响应体：M0 冻结的 7 个键 + created_at + Solo 生命周期字段。

        created_at / decision_mode / confirmation / decisions / pending_decision / run_id
        都是后续增列，属向后兼容的加字段——调用方原有字段不变。cost 仍不外露（未配置计价时为 None）。
        """
        return {
            "id": str(self.id),
            "description": self.description,
            "status": self.status,
            "priority": self.priority,
            "agent_id": str(self.agent_id) if self.agent_id is not None else None,
            "project_id": str(self.project_id) if self.project_id is not None else None,
            "result": self.result,
            "created_at": self.created_at.isoformat() if self.created_at is not None else None,
            "decision_mode": self.decision_mode,
            "permission_mode": self.permission_mode or "normal",
            "team_mode": bool(self.team_mode),
            "team_worker": bool(self.team_job_id),
            "thinking_level": self.thinking_level or "none",
            "confirmation": self.confirmation,
            "decisions": list(self.decisions or []),
            "pending_decision": self.pending_decision(),
            "run_id": self.run_id,
            "model": self.model,
            "api_key_id": str(self.api_key_id) if self.api_key_id is not None else None,
            "source_removed": bool(self.source_removed),
            "removed_source_id": self.removed_source_id,
            "pending_agent_id": (
                str(self.pending_agent_id) if self.pending_agent_id is not None else None
            ),
            "origin": self.origin or "chat",
            "agent_capabilities": dict(self.agent_capabilities or {}),
            "workspace_root": self.workspace_root,
            "automation_id": (str(self.automation_id) if self.automation_id is not None else None),
            "bot_name": self.bot_name,
            "avatar_shape": self.avatar_shape or "circle",
            "avatar_color": self.avatar_color or "violet",
            "model_source": self.model_source,
            "offer_id": self.offer_id,
            "price_version": self.price_version,
            "selection_revision": self.selection_revision,
            "selection_state": self.selection_state,
        }


class TaskMessage(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """任务对话消息（Solo 任务执行中心的聊天记录）。

    落库而不是留在前端内存：刷新页面、后端重启后聊天记录都不丢。
    `seq` 是同一任务内的单调序号（从 1 起），向上懒加载更早消息时用它做游标——
    不依赖 created_at（SQLite 的时间戳只到秒，同一秒内的多条消息无法排序）。
    """

    __tablename__ = "task_messages"

    task_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("tasks.id", ondelete="CASCADE"),
        index=True,
        nullable=False,
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    # 说话方：user / assistant（取值见 flux.enums.TaskMessageRole）
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    # 消息类型：本增量只有 text；agent 事件类消息（执行步骤、状态变更）待真实事件源接入后扩展
    kind: Mapped[str] = mapped_column(
        String(32), nullable=False, default="text", server_default="text"
    )
    content: Mapped[str] = mapped_column(Text, nullable=False)
    # 结构化附加数据：澄清结论、执行计划步骤、模型调用元信息；无附加数据时为 NULL
    payload: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    # 上下文云同步游标（2026-11-02）：NULL = 尚未处理；有值 = 已上传，或命中密钥红线
    # 被主动跳过（都表示这条不用再传）。只对可上传类型排队，见 flux.cloud.context_sync。
    cloud_uploaded_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "task_id": str(self.task_id),
            "seq": self.seq,
            "role": self.role,
            "kind": self.kind,
            "content": self.content,
            "payload": self.payload,
            "created_at": self.created_at.isoformat() if self.created_at is not None else None,
        }


class TaskTurn(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """一条已受理的用户轮次（内置模型实施单 §5.3 第 2 条 / §7.4）。

    受理器在**同一事务**里写入任务、消息、附件、轮次快照与待执行记录；这张表就是
    「待执行记录」本身：`state=accepted` 才允许出队，`draft` 只是草稿。

    `(account_scope, device_id, client_message_id)` 唯一——同一条消息的重试只会取回
    原记录，绝不会多出一条用户消息或一个 Run。

    `selection_snapshot` 是本轮不可变的选择快照（来源、模型、商品、报价、选择版本）；
    `grant_ref` 只保护存放（本地加密），任务投影绝不返回。
    """

    __tablename__ = "task_turns"
    __table_args__ = (
        UniqueConstraint(
            "account_scope",
            "device_id",
            "client_message_id",
            name="uq_task_turns_scope_device_message",
        ),
    )

    #: 账号域：本机以云账号 id 或设备凭据标识填充；空串 = 未登录的本机单一账号
    account_scope: Mapped[str] = mapped_column(
        String(128), nullable=False, default="", server_default=""
    )
    device_id: Mapped[str] = mapped_column(
        String(128), nullable=False, default="", server_default=""
    )
    task_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("tasks.id", ondelete="CASCADE"), index=True, nullable=False
    )
    client_message_id: Mapped[str] = mapped_column(String(64), nullable=False)
    #: 受理摘要（消息正文、附件清单、选择、权限、失败提案引用与上限），排除签名时间与随机数
    payload_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    #: 本轮不可变选择快照（不含任何密钥 / 授权原文）
    selection_snapshot: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    #: 授权引用：只保护存放，任务投影不返回（SecretBox 信封密文）
    grant_ref: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    run_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    #: 取值见 flux.enums.TurnState
    state: Mapped[str] = mapped_column(
        String(32), nullable=False, default="accepted", server_default="accepted", index=True
    )
    #: 取值见 flux.enums.TurnRetryState：inference_started 时禁止换 Run 重试
    retry_state: Mapped[str] = mapped_column(
        String(32), nullable=False, default="none", server_default="none"
    )
    #: 受理器写入的补充事实（失败原因、幂等来源等），不含密钥
    extra: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "task_id": str(self.task_id),
            "client_message_id": self.client_message_id,
            "state": self.state,
            "retry_state": self.retry_state,
            "run_id": self.run_id,
            "selection_snapshot": self.selection_snapshot,
            "created_at": self.created_at.isoformat() if self.created_at is not None else None,
        }


class TurnInferenceRef(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """轮次里的一次逻辑推理与账务状态的本地关联（实施单 §5.3 第 3 条）。

    账本金额只在云端有写权限：这里只记录请求号、步骤、是否已出站与最近一次账务状态，
    供断线恢复时判断「是否允许重试」——已出站的请求必须查云端状态，不能换 Run 重试。
    """

    __tablename__ = "turn_inference_refs"
    __table_args__ = (
        UniqueConstraint("turn_id", "logical_request_id", name="uq_turn_inference_logical"),
    )

    turn_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("task_turns.id", ondelete="CASCADE"), index=True
    )
    run_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    logical_request_id: Mapped[str] = mapped_column(String(64), nullable=False)
    step_index: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    #: 是否已真正发往云端推理接口：True 之后禁止换 Run 重试
    dispatched: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=false()
    )
    #: 最近一次已知账务状态：held / settled / released / pending_reconcile / reversed
    billing_state: Mapped[str | None] = mapped_column(String(32), nullable=True)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "turn_id": str(self.turn_id),
            "run_id": self.run_id,
            "logical_request_id": self.logical_request_id,
            "step_index": self.step_index,
            "dispatched": bool(self.dispatched),
            "billing_state": self.billing_state,
        }


class PendingMessage(Base):
    __tablename__ = "task_pending_messages"
    __table_args__ = (UniqueConstraint("task_id", "client_message_id", name="uq_pending_client"),)
    seq: Mapped[int] = mapped_column(Integer, primary_key=True)
    task_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("tasks.id", ondelete="CASCADE"), index=True
    )
    client_message_id: Mapped[str] = mapped_column(String(64))
    launch_key: Mapped[str] = mapped_column(String(32), unique=True)
    content: Mapped[str] = mapped_column(Text)
    attachments: Mapped[list] = mapped_column(JSON)
    priority: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(String(20))
    preparation: Mapped[dict] = mapped_column(JSON, default=dict)
    deadline: Mapped[float] = mapped_column(Float, default=0)
    predecessor: Mapped[str | None] = mapped_column(String(64))
    run_id: Mapped[str | None] = mapped_column(String(64), unique=True)
