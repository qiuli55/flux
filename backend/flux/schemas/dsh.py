"""DSH Run API 请求模型（集成方案 §18 Phase 1）。"""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from flux.enums import PermissionMode


class DshRunCreateRequest(BaseModel):
    """起一次 DSH Run：instruction 必填，session_id 留空则由服务端生成。

    agent_id 留空 = 平台配置的内置 Agent；填 Agent Registry 的 canonical UUID
    则由该 Agent 执行这次 Run（「单独跟某一个 agent 干活」用它）。
    """

    instruction: str = Field(min_length=1)
    session_id: str | None = None
    agent_id: str | None = None
    task_id: UUID | None = None
    #: 任务级模型选择（Web Solo 对话用）：key_id 非空 = 使用密钥库中的模型
    model: str | None = Field(default=None, max_length=128)
    model_source: Literal["native", "byok", "flux"] = "native"
    offer_id: str | None = None
    price_version: str | None = None
    grant_id: str | None = None
    client_message_id: str | None = None
    selection_revision: int | None = None
    attachment_ids: list[str] = Field(default_factory=list, max_length=5)
    key_id: str | None = Field(default=None, max_length=64)
    #: 本轮权限模式（共享工作台输入栏旁的选择器）：内置 DSH 四种模式均由 Flux 闸门执行。
    permission_mode: PermissionMode = PermissionMode.NORMAL
    #: 思考档位（R2）：内置 DSH 当前只能开 / 关思考，非 none 档位会被中文拒绝。
    thinking_level: Literal["none", "low", "medium", "high"] = "none"


__all__ = ["DshRunCreateRequest"]
