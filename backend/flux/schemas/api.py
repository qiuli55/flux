"""API 请求模型（主规格 §12 各接口的入参契约）。"""

from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel, Field, StrictInt

from flux.core.key_vault.profiles import Profile
from flux.enums import (
    AcceptMode,
    AgentRole,
    BrainSection,
    Capability,
    CapabilityKind,
    DecisionMode,
    ModelProvider,
    PermissionMode,
    TaskOrigin,
)


class AgentCreateRequest(BaseModel):
    """登记一个 Agent 档案（身份 + 权限边界）。

    模型与 system prompt 不在登记范围内——那是 Agent 自己的事（目标架构 §1）。
    """

    name: str = Field(min_length=1, max_length=128)
    role: AgentRole
    description: str = ""
    skills: list[str] = Field(default_factory=list)
    tools: list[str] = Field(default_factory=list)
    permissions: list[Capability] = Field(default_factory=list)
    #: 执行该 Agent 的 runtime（P2-1 §6.2）：内置 DSH 默认，或本机 CLI
    #: （codex / opencode / claude-code）。
    #: 取值在边界即校验（非法 → 422），并由 AgentManager 再校验一次（内部调用方同样受约束）。
    runtime: Literal[
        "dsh",
        "codex",
        "opencode",
        "claude-code",
        "cursor",
        "antigravity",
        "kiro",
        "copilot",
        "gemini",
    ] = "dsh"
    #: 接入方式：local 由 Flux 执行并展示；external 只经 MCP 接入，不被 Flux 调用、不展示。
    kind: Literal["local", "external"] = "local"


class AgentTokenIssueRequest(BaseModel):
    """为某个 Agent 签发一枚 MCP 接入令牌（目标架构 §3.2）。

    `scopes` 决定这枚令牌能调用哪些工具；`secret.access` 不在可授予范围内（§3.5）。
    明文令牌只在签发响应里出现一次，之后任何接口都取不回——丢了就重新签一枚。
    """

    # 默认只给只读：让"什么都没配"的调用方拿到的是最小权限，而不是能写提案的权限
    scopes: list[Capability] = Field(default_factory=lambda: [Capability.FILE_READ])
    label: str = Field(default="", max_length=128)


class TaskCreateRequest(BaseModel):
    description: str = Field(min_length=1)
    project_id: str | None = None
    agent_id: str | None = None
    # 数字越小越优先（主规格 §5.1 调度依据）
    priority: int = 100
    # 任务级决策策略（文档 §5）：建任务时就定下来，之后可单独切换
    decision_mode: DecisionMode = DecisionMode.AUTO
    # 对话级权限模式（2026-10-25）：新建对话默认「正常模式」
    permission_mode: PermissionMode = PermissionMode.NORMAL
    # 思考档位（R2）：none / low / medium / high；只有当前 runtime + 模型支持时才接受。
    thinking_level: Literal["none", "low", "medium", "high"] = "none"
    # 任务级模型选择：model + key_id。key_id 留空 = 原生模型；两者都留空 = Agent 默认。
    model: str | None = Field(default=None, max_length=128)
    key_id: str | None = Field(default=None, max_length=64)
    # --- 模型来源（内置模型实施单 §7.1）：native / byok / flux，三者互斥 ---
    # 缺省时按原契约解释（有 key_id → byok，否则 native），历史请求行为不变。
    model_source: Literal["native", "byok", "flux"] | None = None
    # 内置商品与不可变报价版本；只有 flux 允许出现，其它来源带了就拒绝。
    offer_id: str | None = Field(default=None, max_length=64)
    price_version: str | None = Field(default=None, max_length=64)
    # 新建任务从选择版本 1 开始；客户端可显式传，服务端以实际落库版本为准。
    selection_revision: int | None = Field(default=None, ge=0)
    # 本条发送授权（只在真正发送时出现；切换与草稿不得携带）。
    grant_id: str | None = Field(default=None, max_length=128)
    # 本条消息的业务 ID：重试与节点接收必须保持同一值。
    client_message_id: str | None = Field(default=None, max_length=64)
    # v2 continuation uses an opaque, server-issued reference. Legacy inputs raise an upgrade error.
    source_ref: str | None = Field(default=None, max_length=64)
    summary: str | None = Field(default=None, max_length=8000, deprecated=True, exclude=True)
    summary_from: str | None = Field(default=None, max_length=64, deprecated=True, exclude=True)
    # 随首条消息一起发来的附件（先 POST /uploads 换 id，再在发送时带上）
    attachment_ids: list[str] = Field(default_factory=list, max_length=5)
    # 对话来源（2026-11-03）：助理页建的任务传 assistant，首页普通对话保持默认 chat。
    origin: TaskOrigin = TaskOrigin.CHAT
    # Bot 档案（2026-11-04）：每条对话都是一个 bot，历史群聊里用名称 + 头像区分。
    # 头像只接受「形状 × 颜色」组合，取值见 flux.core.group.avatar。
    bot_name: str | None = Field(default=None, max_length=64)
    avatar_shape: str | None = Field(default=None, max_length=32)
    avatar_color: str | None = Field(default=None, max_length=32)
    # 建 bot 时先落一条空对话、不把它当成需求去跑 Agent；第一条消息再走正常对话链路。
    start: bool = True
    # 客户端幂等键：超时重试沿用同一 ID，服务端返回原任务不重复建单。
    client_request_id: str | None = Field(default=None, max_length=64)


class TaskMessageCreateRequest(BaseModel):
    """发一条任务消息（任务执行中心的对话输入）。

    只有 user 能由调用方写入：assistant 的回复必须来自平台真实模型调用，
    不接受客户端伪造（role 不在请求体里，由服务端决定）。
    正文可以留空——只发附件也是合法的一条消息（"看看这个"）。
    """

    content: str = Field(default="", max_length=8000)
    attachment_ids: list[str] = Field(default_factory=list, max_length=5)
    failed_change_id: str | None = Field(default=None, max_length=64)
    request_id: uuid.UUID | None = None
    # --- 内置模型发送字段（§7.2 续聊示例）---
    # 消息业务 ID 与 `request_id` 等价；两者同时出现时必须一致。
    client_message_id: str | None = Field(default=None, max_length=64)
    model_source: Literal["native", "byok", "flux"] | None = None
    selection_revision: int | None = Field(default=None, ge=0)
    grant_id: str | None = Field(default=None, max_length=128)


class SecureInputRequest(BaseModel):
    """在安全输入卡片里提交一个密钥（明文只出现在这一次请求里，落库即加密）。

    `message_id` 指向那张助手卡片：密钥的用途（provider / models / 名称）以卡片上的
    描述为准，客户端只需要回传用户填的值，不能借卡片之外的参数改写入库字段。
    """

    message_id: str = Field(min_length=1, max_length=64)
    value: str = Field(min_length=1, max_length=4096)


class ConfirmationItem(BaseModel):
    """需求确认的一项：维度 + 结论（P0-06 六个固定维度，label 由服务端校验）。"""

    label: str = Field(min_length=1, max_length=32)
    value: str = Field(min_length=1, max_length=2000)


class ConfirmationUpdateRequest(BaseModel):
    """用户改后的需求确认内容：必须恰好覆盖六个维度（服务端 fail-closed 校验）。"""

    items: list[ConfirmationItem] = Field(min_length=1, max_length=8)


class DecisionModeRequest(BaseModel):
    """切换任务级决策策略（文档 §5 模式 A / B）。"""

    mode: DecisionMode


class PermissionModeRequest(BaseModel):
    """切换对话级权限模式（Plan / Normal / Full）。

    任何任务状态都允许切换；正在执行的 Run 按启动时的模式跑完，新模式从下一轮生效。
    """

    mode: PermissionMode


class ThinkingLevelRequest(BaseModel):
    """切换思考档位（R2）：只影响下一轮 Run，不支持时后端中文拒绝。"""

    level: Literal["none", "low", "medium", "high"]


class AgentUninstallRequest(BaseModel):
    """卸载执行 Agent 前的显式确认（取消接入不经过这里）。"""

    confirm: bool = False


class TaskAgentRequest(BaseModel):
    """切换任务的执行 Agent：同一对话继续，后续 Run 交给新 Agent。"""

    agent_id: str = Field(min_length=1)


class TaskModelRequest(BaseModel):
    """切换任务的执行模型：必须是该 Agent runtime 支持的模型。

    `key_id` 非空表示模型来自密钥库；两个字段都留空时使用 Agent 原生默认模型。
    `model_source` 显式声明来源（native / byok / flux）；缺省时按原契约解释。
    内置来源必须带商品与报价，且禁止携带 `key_id` 与授权字段。
    """

    model: str = Field(max_length=128)
    key_id: str | None = Field(default=None, max_length=64)
    model_source: Literal["native", "byok", "flux"] | None = None
    offer_id: str | None = Field(default=None, max_length=64)
    price_version: str | None = Field(default=None, max_length=64)
    #: 客户端看到的旧版本；不一致时 409 `selection_changed` 并返回当前版本。
    expected_selection_revision: int | None = Field(default=None, ge=0)
    #: 授权字段在切换阶段一律拒绝（切换不冻结、不授权）。
    grant_id: str | None = Field(default=None, max_length=128)


class ApiKeyCreateRequest(BaseModel):
    """在密钥库中登记一条 API Key。明文只在请求体里出现，落库即加密。"""

    name: str = Field(min_length=1, max_length=128)
    provider: Literal["deepseek", "openai", "openai_compatible", "anthropic", "gemini"]
    base_url: str = Field(default="", max_length=256)
    anthropic_base_url: str = Field(default="", max_length=256)
    api_key: str = Field(min_length=1, max_length=4096)
    profiles: dict[str, Profile] = Field(default_factory=dict, max_length=128)
    models: list[str] = Field(default_factory=list)
    #: codex 的 wire_api：空 = 按供应商推导；兼容端点可选 chat / responses
    wire_api: str = Field(default="", max_length=16)
    enabled: bool = True


class ApiKeyUpdateRequest(BaseModel):
    """修改密钥库条目；未出现的字段保持不变，api_key 留空也表示不改。"""

    name: str | None = Field(default=None, max_length=128)
    provider: Literal["deepseek", "openai", "openai_compatible", "anthropic", "gemini"] | None = (
        None
    )
    base_url: str | None = Field(default=None, max_length=256)
    anthropic_base_url: str | None = Field(default=None, max_length=256)
    api_key: str | None = Field(default=None, max_length=4096)
    profiles: dict[str, Profile] | None = None
    models: list[str] | None = None
    wire_api: str | None = Field(default=None, max_length=16)
    enabled: bool | None = None


class DecisionOption(BaseModel):
    """一个候选方案：做什么、带来什么影响、是不是推荐项。"""

    label: str = Field(min_length=1, max_length=64)
    description: str | None = Field(default=None, max_length=2000)
    impact: str | None = Field(default=None, max_length=2000)
    recommended: bool = False


class DecisionCreateRequest(BaseModel):
    """Agent 遇到决策点时向平台登记（文档 §5）：平台按任务策略自动拍板或挂起等用户。"""

    question: str = Field(min_length=1, max_length=2000)
    options: list[DecisionOption] = Field(min_length=2, max_length=6)
    context: str | None = Field(default=None, max_length=4000)
    recommendation: str | None = Field(default=None, max_length=2000)


class DecisionChooseRequest(BaseModel):
    """用户对挂起的决策点做选择：choose 需要给出 option，reject 表示全部候选都不接受。"""

    decision_id: str = Field(min_length=1, max_length=64)
    action: Literal["choose", "reject"] = "choose"
    option: str | None = Field(default=None, max_length=64)
    note: str | None = Field(default=None, max_length=2000)


class TaskStartRequest(BaseModel):
    """开始执行（P0-05）。confirmation 留空表示直接使用任务上已保存的确认内容。"""

    confirmation: list[ConfirmationItem] | None = None
    #: 已受理轮次的业务 ID；重复开始同一轮次拿回原结果，禁止无授权启动。
    client_message_id: str | None = Field(default=None, max_length=64)
    grant_id: str | None = Field(default=None, max_length=128)


class ChangeIdsRequest(BaseModel):
    change_ids: list[str] = Field(min_length=1)


class RejectRequest(ChangeIdsRequest):
    reason: str | None = None


class ExpireRequest(ChangeIdsRequest):
    """显式让一批提案失效（P0-02）。reason 留空时用默认的"过期"原因。"""

    reason: str | None = None


class GroupRequest(BaseModel):
    """按一次提交（group_id）整组操作（P0-02）。"""

    group_id: str = Field(min_length=1)
    reason: str | None = None


class RecoveryResolveRequest(BaseModel):
    """对一条崩溃恢复挂起项做人工决策（P0-1 §2.2，2026-10-05 定案）。

    cover = 用备份覆盖当前内容（还原为改动前原文，提案回 accepted，可重试）；
    keep = 保持磁盘现状、绝不覆盖用户改动（提案留 failed 作废）。
    """

    change_id: str = Field(min_length=1)
    action: Literal["cover", "keep"]


class WorkspaceRootRequest(BaseModel):
    """Native desktop-selected local workspace root."""

    root: str = Field(min_length=1, max_length=4096)


class WorkspaceFileCreateRequest(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
    content: str = Field(default="", max_length=262144)


class WorkspaceFileWriteRequest(BaseModel):
    """编辑器保存：覆写一个已存在的文件。"""

    path: str = Field(min_length=1, max_length=4096)
    content: str = Field(default="", max_length=262144)
    workspace_root: str | None = Field(default=None, max_length=4096)


class WorkspaceFilePathRequest(BaseModel):
    path: str = Field(min_length=1, max_length=4096)


class WorkspaceFileRenameRequest(BaseModel):
    path: str = Field(min_length=1, max_length=4096)
    new_path: str = Field(min_length=1, max_length=4096)


class WorkspaceFileReplaceRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    replacement: str = Field(max_length=10000)
    path: str | None = Field(default=None, max_length=4096)
    case_sensitive: bool = False
    regex: bool = False


class TerminalSessionCreateRequest(BaseModel):
    """开一个终端会话（Agent Terminal Console §6）。工作区根由服务端配置决定，不接受客户端指定。"""

    run_id: str | None = None


class TerminalCommandRequest(BaseModel):
    """在终端会话里执行一条命令（§4）。T1 只接 USER 来源；T2 起 Agent 走同一 Session Manager。"""

    command: str = Field(min_length=1, max_length=4000)


class TerminalStopRequest(BaseModel):
    """停止终端会话（§3.3 / §3.4）：force=true 直接 SIGKILL，false 走 SIGTERM → grace → SIGKILL。"""

    force: bool = False


class ChatMessageIn(BaseModel):
    role: str = Field(pattern="^(system|user|assistant)$")
    content: str


class ChatRequest(BaseModel):
    messages: list[ChatMessageIn] = Field(min_length=1)
    model: str | None = None
    provider: ModelProvider | None = None
    #: 指定 Agent 走 completion_resolver 的模型通道（Agent 原生模型或密钥库模型）。
    agent_id: str | None = None
    key_id: str | None = None
    #: 让上游按 JSON 对象输出（OpenAI 兼容协议的 response_format=json_object）。
    json_mode: bool = False
    temperature: float | None = None
    max_tokens: int | None = Field(default=None, ge=1)
    task_id: str | None = None
    project_id: str | None = None


class FimRequest(BaseModel):
    """行内补全（Fill-In-the-Middle）请求（AI_COMPLETION_SPEC §5.4）。

    服务端一次性构建三层上下文：`prefix`/`suffix` 是文件级 L0，`context` 可携带
    扩展已取到的 L1/L2 片段（可选，缺省时服务端自行从工作区补齐）。
    """

    prefix: str = ""
    suffix: str = ""
    # 扩展显式传入的上下文快照（见 /ide/completion/context 响应结构）；缺省时服务端构建
    context: dict[str, Any] | None = None
    path: str | None = Field(default=None, max_length=1024)
    project_id: str | None = Field(default=None, max_length=64)
    language_id: str | None = Field(default=None, max_length=64)
    # 光标位置（UTF-16 偏移或行号均可，仅用于上下文切片，不参与语义）
    caret: int | None = Field(default=None, ge=0)
    text: str | None = None
    # 模型解析：显式 model/key_id 优先；留空走 follow-agent → 偏好 → 默认
    model: str | None = Field(default=None, max_length=128)
    key_id: str | None = Field(default=None, max_length=64)
    agent_id: str | None = Field(default=None, max_length=64)
    max_tokens: int | None = Field(default=None, ge=16, le=8192)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    stop: list[str] = Field(default_factory=list, max_length=8)
    # 生成后最多保留多少行（多出的截断），由服务端统一处理，避免前端补丁式截断
    max_lines: int = Field(default=8, ge=1, le=64)


class CompletionContextRequest(BaseModel):
    """补全上下文查询（AI_COMPLETION_SPEC §3.2）：只读，不写任何文件。"""

    project_id: str | None = Field(default=None, max_length=64)
    path: str = Field(min_length=1, max_length=1024)
    caret: int | None = Field(default=None, ge=0)
    text: str | None = None
    language_id: str | None = Field(default=None, max_length=64)


class CompletionPrefsRequest(BaseModel):
    """补全偏好（AI_COMPLETION_SPEC §5.3）。

    所有字段都是可选的：未传的字段保持原值，避免 IDE 只切换开关时
    把桌面端 / Web 端已经选好的模型悄悄重置回默认。
    """

    enabled: bool | None = None
    model: str | None = Field(default=None, max_length=128)
    debounce_ms: int | None = Field(default=None, ge=100, le=2000)
    max_lines: int | None = Field(default=None, ge=1, le=64)


class ActiveAgentRequest(BaseModel):
    """当前生效的 Agent 选择（AI_COMPLETION_SPEC §7）。

    `model`/`key_id` 留空表示沿用该 Agent 自身默认。
    """

    agent_id: str | None = Field(default=None, max_length=64)
    model: str | None = Field(default=None, max_length=128)
    key_id: str | None = Field(default=None, max_length=64)


class CompletionAcceptedRequest(BaseModel):
    """补全接受埋点（AI_COMPLETION_SPEC §8）：只做计数，不记录代码内容。"""

    accepted: bool = True
    #: 展示这条补全时服务端实际用的通道（`fim` / `chat`），用于分模式看接受率
    mode: str | None = Field(default=None, max_length=16)
    model: str | None = Field(default=None, max_length=128)
    language_id: str | None = Field(default=None, max_length=64)
    #: 整行模式 / 插入模式的区分，便于对比两种交互的接受率
    completion_mode: str | None = Field(default=None, max_length=16)


class ConnectorExecuteRequest(BaseModel):
    connector: str = Field(min_length=1)
    action: str = Field(min_length=1)
    parameters: dict[str, Any] = Field(default_factory=dict)
    # 权限由服务端按 agent_id 解析（见 api/v1/connectors.py），客户端无法自行声明能力
    agent_id: str | None = None


class GitPathsRequest(BaseModel):
    paths: list[str] = Field(min_length=1, max_length=200)
    # 可选多仓库路由：缺省时操作服务端配置的当前工作区根
    project_id: str | None = Field(default=None, max_length=64)


class GitDiffRequest(BaseModel):
    """查看差异。paths 为空表示整个工作区。"""

    paths: list[str] = Field(default_factory=list)
    staged: bool = False
    project_id: str | None = Field(default=None, max_length=64)


class GitCheckoutRequest(BaseModel):
    target: str = Field(min_length=1, max_length=255)
    # True = 新建并切换（git checkout -b），False = 切换到已有分支
    create: bool = False
    project_id: str | None = Field(default=None, max_length=64)


class GitCommitRequest(BaseModel):
    """提交改动。message 由调用方给出（用户可改），Agent 无权直接决定提交信息。"""

    message: str = Field(min_length=1, max_length=2000)
    # 只允许提交 applied 状态的提案（已批准 + 已落盘 + 测试通过，§7.6）
    change_ids: list[str] = Field(default_factory=list)
    # 也可直接指定路径；与 change_ids 都为空时提交暂存区已有内容
    paths: list[str] = Field(default_factory=list)
    project_id: str | None = Field(default=None, max_length=64)


class GitReviewPreviewRequest(BaseModel):
    """按审阅记录提交（G2）：为任务冻结一次不可变审阅。"""

    task_id: str = Field(min_length=1, max_length=64)
    # 接受但忽略：审阅根目录由任务所属项目冻结（保持 review 行为不变）
    project_id: str | None = Field(default=None, max_length=64)


class GitReviewCommitRequest(BaseModel):
    """按审阅记录提交（G4/G5）：request_id 幂等，重复点击返回同一回执。"""

    review_id: str = Field(min_length=1, max_length=64)
    request_id: str = Field(min_length=1, max_length=64)
    message: str = Field(min_length=1, max_length=2000)
    # 接受但忽略：提交根目录使用审阅记录里冻结的 workspace_root
    project_id: str | None = Field(default=None, max_length=64)


class GitCloneRequest(BaseModel):
    """把已绑定 GitHub 账号下的仓库克隆到工作区并登记为项目。"""

    owner: str = Field(min_length=1, max_length=100)
    repo: str = Field(min_length=1, max_length=100)
    branch: str | None = Field(default=None, max_length=255)


class GitBranchDeleteRequest(BaseModel):
    """删除本地分支（当前分支与 main/master 会被拒绝）。"""

    name: str = Field(min_length=1, max_length=255)
    project_id: str | None = Field(default=None, max_length=64)


class GitRemoteRequest(BaseModel):
    """fetch / pull 的可选请求体（也可完全不带请求体）。"""

    project_id: str | None = Field(default=None, max_length=64)


class GitPushRequest(BaseModel):
    """推送当前分支：必须显式 confirm=true；force 一律拒绝。"""

    confirm: bool = False
    force: bool = False
    project_id: str | None = Field(default=None, max_length=64)


class ProjectCreateRequest(BaseModel):
    """登记一个项目（⑪ Project Brain 的宿主实体）。"""

    name: str = Field(min_length=1, max_length=128)
    repository: str | None = Field(default=None, max_length=255)
    metadata: dict[str, Any] = Field(default_factory=dict)


class GitHubTokenRequest(BaseModel):
    """手工保存 GitHub 令牌（Device Flow 不可用时的回退路径）。"""

    token: str = Field(min_length=1, max_length=1024)
    kind: str = Field(default="pat", max_length=32)


class GitHubOAuthCallbackRequest(BaseModel):
    """App 把浏览器回跳的授权码与 state 交回服务端换票。"""

    code: str = Field(min_length=1, max_length=1024)
    state: str = Field(min_length=1, max_length=256)


class GitHubFileWrite(BaseModel):
    """一次提交里的单个文件。"""

    path: str = Field(min_length=1, max_length=1024)
    content: str = Field(max_length=2_000_000)


class GitHubCommitRequest(BaseModel):
    """把一组文件提交到指定分支（Contents API，逐文件提交）。"""

    branch: str = Field(min_length=1, max_length=255)
    message: str = Field(min_length=1, max_length=2000)
    files: list[GitHubFileWrite] = Field(min_length=1, max_length=50)


class GitHubPullRequestCreate(BaseModel):
    """创建 Pull Request。"""

    title: str = Field(min_length=1, max_length=256)
    head: str = Field(min_length=1, max_length=255)
    base: str = Field(min_length=1, max_length=255)
    body: str = Field(default="", max_length=20000)


class MemoryWriteRequest(BaseModel):
    """写一条项目记忆。分区语义见 flux.enums.BrainSection。"""

    section: BrainSection
    content: str = Field(min_length=1)
    metadata: dict[str, Any] = Field(default_factory=dict)


class UserMemoryWriteRequest(BaseModel):
    """写一条 User Memory（跨 Workspace；只有用户侧入口，Agent 无直写通道）。

    上限与 `flux.core.memory.policies.MAX_CONTENT_CHARS` 对齐；密钥/令牌/凭证
    由服务层再次拦截（此处只做长度与形态校验，不做安全判定）。
    """

    content: str = Field(min_length=1, max_length=8000)
    source: str = Field(default="user", max_length=64)
    metadata: dict[str, Any] = Field(default_factory=dict)


class UserMemorySettingsRequest(BaseModel):
    """设备侧「自动记录用户记忆」开关。"""

    auto_capture: bool


class ScanRequest(BaseModel):
    """扫描被登记项目的工作区目录（⑩）。

    workspace_root 留空表示用服务端配置的 FLUX_WORKSPACE_ROOT；record=false
    时只返回画像，不把结果写进 Project Brain。
    """

    workspace_root: str | None = None
    record: bool = True


class CapabilityImportRequest(BaseModel):
    """导入一个扫描到的能力（批次③ §5）。

    - kind + name 定位候选；候选必须来自服务端扫描，调用方不能注入 spec；
    - 重复导入且内容有变化时，decision 必须显式给出 keep（保留现有）或
      replace（替换）；缺省时接口返回 409 冲突，details 里带字段级差异。
    """

    kind: CapabilityKind
    name: str = Field(min_length=1, max_length=128)
    decision: Literal["keep", "replace"] | None = None


class InstallationConnectRequest(BaseModel):
    """接入一个本机 CLI Agent（或全部已安装的）。

    - `agent`：adapter 名（codex / opencode / claude-code），必须是服务端内置 adapter 之一；
    - `all=true`：接入全部**已安装**的 Agent（未安装的跳过，不导致整体失败）；
    - 两者要么给一个，要么给 all，都不给按 422 拒绝（避免"接入什么"含糊不清）。
    """

    agent: str | None = Field(default=None, max_length=64)
    all: bool = False


class SupervisorEventRequest(BaseModel):
    """一条外部事件（飞书 / 微信 / Flux 内部）。

    `external_id` 必须是平台侧稳定标识：重复投递靠 `(source_key, event_type,
    external_id)` 幂等，重投只会命中同一条 trigger，不会再排一次动作。
    """

    source_key: str = Field(min_length=1, max_length=64)
    external_id: str = Field(min_length=1, max_length=255)
    event_type: str = Field(default="message", max_length=64)
    actor_id: str = Field(default="", max_length=255)
    actor_platform: str = Field(default="", max_length=32)
    thread_key: str = Field(default="", max_length=255)
    project_id: uuid.UUID | None = None
    content: str = Field(default="", max_length=20000)
    raw: dict[str, Any] = Field(default_factory=dict)


class SupervisorSettingsRequest(BaseModel):
    """Supervisor 设置的局部更新：字段为 None 表示"不改"。"""

    accept_mode: AcceptMode | None = None
    model_provider: str | None = Field(default=None, max_length=32)
    model_name: str | None = Field(default=None, max_length=128)
    max_tickets_per_thread: int | None = Field(default=None, ge=1, le=20)
    max_ticket_depth: int | None = Field(default=None, ge=1, le=3)
    max_concurrent_runs: int | None = Field(default=None, ge=1, le=8)


class SupervisorActionRequest(BaseModel):
    """工单动作（停止等）的附加说明；只做审计，不参与派发决策。"""

    note: str = Field(default="", max_length=2000)


class SupervisorSubscriptionRequest(BaseModel):
    """给工单订阅一个平台会话：报告落库后按 `mode` 直通投递回该会话。"""

    source_key: str = Field(min_length=1, max_length=64)
    external_id: str = Field(min_length=1, max_length=255)
    mode: str = Field(default="terminal", max_length=32)


class GroupCreateRequest(BaseModel):
    """历史群聊创建请求（对应路由已下线，仅保留 schema 兼容旧脚本）。"""

    name: str = Field(min_length=1, max_length=128)
    project_id: str | None = None
    description: str | None = Field(default=None, max_length=2000)
    #: 每个 epoch 的最大轮数（结构性闸门，不是预算）
    max_rounds: int = Field(default=2, ge=1, le=5)
    member_ids: list[str] = Field(default_factory=list, max_length=20)
    #: 指定群主（成员之一）；不指定则建群后由用户手动设置
    admin_task_id: str | None = None


class GroupMemberAddRequest(BaseModel):
    """把一条 bot 对话拉进群。"""

    task_id: str = Field(min_length=1)
    role: Literal["admin", "member"] = "member"


class GroupMemberUpdateRequest(BaseModel):
    """调整群成员的角色 / 模型 / 权限预设。

    只能由人通过 API 修改：bot 在群里的发言不会改自己的角色或权限。
    字段留空表示保持不变。
    """

    role: Literal["admin", "member"] | None = None
    model: str | None = Field(default=None, max_length=128)
    key_id: str | None = Field(default=None, max_length=64)
    permission_mode: PermissionMode | None = None


class GroupMessageCreateRequest(BaseModel):
    """在群里发一条消息；会打断正在进行的 epoch 并开启新一轮。"""

    content: str = Field(min_length=1, max_length=8000)


class ClaudeLoginCodeRequest(BaseModel):
    """把 Claude 授权页显示的 `code#state` 粘回登录进程。"""

    code: str = Field(min_length=1, max_length=4096)


class SubscriptionAccountLoginRequest(BaseModel):
    """多订阅账号登录：`account_id` 留空 = 新建一个账号槽，非空 = 重新登录该账号。"""

    account_id: str | None = Field(default=None, max_length=64)


class SubscriptionProfileCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    models: list[str] = Field(default_factory=list, max_length=64)


class McpConnectorAuth(BaseModel):
    """自定义连接器的认证方式（04 第 13.2 节）。

    `secret` 只在请求里出现：服务端用密钥库主密钥加密落盘，响应只回显类型与掩码。
    `type=none` 时不允许提供非空 `secret`（否则 422）；`type=bearer` 时必须提供非空 `secret`。
    """

    type: Literal["none", "bearer"] = "none"
    secret: str | None = Field(
        default=None,
        max_length=4096,
        description="Bearer 认证密钥；仅请求字段，响应不回显。",
    )


class McpConnectorCreateRequest(BaseModel):
    """新增自定义 MCP 连接器：名称 + Streamable HTTP 端点（可选认证）。"""

    name: str = Field(min_length=1, max_length=64)
    url: str = Field(min_length=1, max_length=2048)
    auth: McpConnectorAuth | None = Field(
        default=None,
        description="认证方式；缺省等价于 type=none（无需认证，不可携带密钥）。",
    )


class McpConnectorUpdateRequest(BaseModel):
    """修改自定义连接器（04 第 13.4 节）。

    `expected_version` 必填：与当前 `version` 不一致时返回 409，避免覆盖别人的修改。
    其余字段可选；未出现的字段沿用旧值。`auth` 缺省表示保留旧认证，
    `{"type": "none"}` 表示清除已保存的认证密钥。
    """

    expected_version: StrictInt = Field(
        ge=1, description="客户端看到的连接器版本；不一致返回 409。"
    )
    name: str | None = Field(default=None, min_length=1, max_length=64)
    url: str | None = Field(default=None, min_length=1, max_length=2048)
    auth: McpConnectorAuth | None = Field(
        default=None,
        description="认证方式；缺省保留旧认证，type=none 清除已保存密钥（不可携带密钥）。",
    )
