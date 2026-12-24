"""密钥库（api_keys 表）。

存的是一条可用于 Agent 模型通道的供应商凭据：

- `provider`：deepseek / openai / openai_compatible / anthropic；
- `base_url`：空 = 用该供应商在 Flux 配置里的默认地址；
- `key_ciphertext`：`SecretBox` 信封密文（主密钥来自 FLUX_KEY_VAULT_SECRET 或
  `~/.flux/key-vault.key`）；**明文不落库、不出接口**；
- `key_hint`：末 4 位，仅供界面辨识；
- `models`：这条 key 可用的模型 id 列表，至少一项；
- `last_probe`：最近一次连通性探测结果（服务端持久化，多设备一致）；从未探测为 NULL；
- `probe_generation`：探测配置版本，影响连通性的字段变更时递增，用于丢弃过期探测结果。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import JSON, Boolean, Integer, LargeBinary, String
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
    model_configurations: Mapped[dict | None] = mapped_column(JSON)
    model_catalog: Mapped[dict | None] = mapped_column(JSON)
    models: Mapped[list[Any]] = mapped_column(JSON, default=list)
    key_ciphertext: Mapped[bytes] = mapped_column(LargeBinary)
    key_hint: Mapped[str] = mapped_column(String(16), default="", server_default="")
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1", nullable=False)
    #: 最近一次连通性探测结果：{ok, error_code, latency_ms, model, checked_at}。
    #: 修改会影响连通性的字段（provider / base_url / wire_api / models / api_key）
    #: 后必须作废（置 NULL），由目录显示「未检查」。
    last_probe: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    #: 探测配置版本：影响连通性的字段每变一次 +1。探测开始时记下版本，写回时版本
    #: 不一致说明配置已改，旧结论必须丢弃（避免慢探测覆盖新配置的「未检查」状态）。
    probe_generation: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0, server_default="0"
    )

    def to_dict(self) -> dict[str, Any]:
        """对外表示**不含**密文：密钥库列表只回元数据与掩码。"""
        return {
            "id": str(self.id),
            "name": self.name,
            "provider": self.provider,
            "base_url": self.base_url,
            "anthropic_base_url": self.anthropic_base_url,
            "wire_api": self.wire_api,
            "profiles": self.model_configurations or {},
            "catalog": self.model_catalog or {},
            "models": list(self.models or []),
            "key_hint": self.key_hint,
            "enabled": self.enabled,
            "last_probe": dict(self.last_probe) if self.last_probe else None,
            "probe_generation": int(self.probe_generation or 0),
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


__all__ = ["ApiKey"]
