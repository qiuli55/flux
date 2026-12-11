"""密钥库（api_keys 表）。

存的是一条可用于 Agent 模型通道的供应商凭据：

- `provider`：deepseek / openai / openai_compatible / anthropic；
- `base_url`：空 = 用该供应商在 Flux 配置里的默认地址；
- `key_ciphertext`：`SecretBox` 信封密文（主密钥来自 FLUX_KEY_VAULT_SECRET 或
  `~/.flux/key-vault.key`）；**明文不落库、不出接口**；
- `key_hint`：末 4 位，仅供界面辨识；
- `models`：这条 key 可用的模型 id 列表，至少一项。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import JSON, Boolean, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from flux.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class ApiKey(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "api_keys"

    name: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    provider: Mapped[str] = mapped_column(String(32), index=True)
    base_url: Mapped[str] = mapped_column(String(256), default="", server_default="")
    #: AC（Anthropic Compatible）格式端点：供 Claude Code 等仅支持 AC 协议的 Agent 使用
    anthropic_base_url: Mapped[str] = mapped_column(String(256), default="", server_default="")
    #: codex 的 wire_api；空 = 按 provider 推导
    wire_api: Mapped[str] = mapped_column(String(16), default="", server_default="")
    model_profiles: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    models: Mapped[list[Any]] = mapped_column(JSON, default=list)
    key_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    key_hint: Mapped[str] = mapped_column(String(16), default="", server_default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1", nullable=False)

    def profiles_for_models(self, models: list[str]) -> list[dict[str, Any]]:
        saved = {profile["id"]: profile for profile in self.model_profiles or []}
        return [saved.get(model, {"id": model, "reasoning_mode": "auto"}) for model in models]

    def to_dict(self) -> dict[str, Any]:
        """对外表示**不含**密文：密钥库列表只回元数据与掩码。"""
        return {
            "id": str(self.id),
            "name": self.name,
            "provider": self.provider,
            "base_url": self.base_url,
            "anthropic_base_url": self.anthropic_base_url,
            "wire_api": self.wire_api,
            "models": list(self.models or []),
            "model_profiles": self.profiles_for_models(self.models or []),
            "key_hint": self.key_hint,
            "enabled": self.enabled,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


__all__ = ["ApiKey"]
