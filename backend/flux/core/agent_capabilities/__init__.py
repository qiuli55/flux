"""执行 Agent 附加能力（R5）：按 Agent 独立存储的五个开关。"""

from flux.core.agent_capabilities.service import (
    AGENT_CAPABILITY_DEFAULTS,
    AGENT_CAPABILITY_FIELDS,
    DESKTOP_CONTROL_OFFLINE_REASON,
    DESKTOP_CONTROL_READY_REASON,
    KNOWN_CAPABILITY_AGENTS,
    AgentCapabilityService,
    capability_values,
    desktop_control_reason,
    ensure_automation_creation_allowed,
    ensure_browser_allowed,
    ensure_desktop_allowed,
    permission_rank,
    pop_choices_enabled,
)

__all__ = [
    "AGENT_CAPABILITY_DEFAULTS",
    "AGENT_CAPABILITY_FIELDS",
    "DESKTOP_CONTROL_OFFLINE_REASON",
    "DESKTOP_CONTROL_READY_REASON",
    "KNOWN_CAPABILITY_AGENTS",
    "AgentCapabilityService",
    "capability_values",
    "desktop_control_reason",
    "ensure_automation_creation_allowed",
    "ensure_browser_allowed",
    "ensure_desktop_allowed",
    "permission_rank",
    "pop_choices_enabled",
]
