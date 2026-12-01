"""执行 Agent 的附加能力开关（R5）。

按执行 Agent **独立存储**：每个 runtime 一行，缺行时 API 返回默认值，不靠全局总开关。
开关只在该 Agent 的下一次会话生效；会话启动时把当时的取值快照到任务上，运行中改设置
不会影响正在跑的这一轮。
"""

from __future__ import annotations

from sqlalchemy import Boolean, String
from sqlalchemy.orm import Mapped, mapped_column

from flux.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class AgentCapability(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "agent_capabilities"

    #: 执行 Agent 标识：codex / opencode / claude-code / dsh（内置 DSH 也有同一组开关）
    agent: Mapped[str] = mapped_column(String(64), unique=True, index=True, nullable=False)
    #: 实时汇报进度：打开后运行中持续给出额外进度事件；关闭时只保留 thinking/tool/text 时间线
    report_progress: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: 弹选择题：关闭后新会话强制 auto 决策，不渲染选择题卡
    pop_choices: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    #: 操作内置浏览器：关闭时 Agent 调 browser.open 一律中文拒绝
    builtin_browser: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: 操作桌面：仅桌面端可开；需用户用系统选择器分享窗口或屏幕后，Agent 只能操作被分享范围
    desktop_control: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    #: 创建定时任务：关闭时 agent 来源的自动化创建被 403 拒绝
    create_automations: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
