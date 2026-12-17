"""发送授权的兑换、保护存放与撤销（内置模型实施单 §5.1 / §6.2 / §7.4）。

授权引用（`grant_id` 与兑换得到的短期 `authorization_ref`）是**消费凭据**：

- 落库只存 `SecretBox` 信封密文，任务投影与事件永不返回；
- 兑换只在真正启动 Run 时发生，浏览与切换不冻结、不授权；
- 启动失败且确认未出站时撤销授权；已出站时只查云端状态，不重复兑换。

本模块不判断账务：金额、冻结、结算都以云端返回为准。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from flux.cloud.commerce import CommerceCloudClient, Grant, RunBinding
from flux.core.context.secretbox import SecretBox
from flux.errors import ConfigurationError, ConflictError
from flux.logging import get_logger

logger = get_logger(__name__)

#: 授权在本地保存的信封标签（区分"这是哪一种引用"）
_KIND_GRANT = "grant"
_KIND_AUTHORIZATION = "authorization"


@dataclass(frozen=True, slots=True)
class ProtectedRef:
    """一条保护存放的引用：明文只在内存里出现，落库只有密文。"""

    kind: str
    value: str

    def __repr__(self) -> str:
        return f"ProtectedRef(kind={self.kind!r}, value=<redacted>)"


class GrantService:
    """授权的兑换、保护存放与撤销。"""

    def __init__(
        self,
        client: CommerceCloudClient,
        *,
        box: SecretBox | None = None,
        device_id: str = "",
        device_key_id: str = "",
    ) -> None:
        self._client = client
        self._box = box
        self._device_id = device_id
        self._device_key_id = device_key_id

    def seal(self, ref: ProtectedRef) -> bytes:
        """把引用封成密文；没有 SecretBox 时拒绝（不能明文落库）。"""
        if self._box is None:
            raise ConfigurationError("内置模型缺少引用加密密钥，已拒绝保存授权引用")
        return self._box.seal(f"{ref.kind}\n{ref.value}".encode())

    def open(self, sealed: bytes | None) -> ProtectedRef | None:
        if not sealed:
            return None
        if self._box is None:
            raise ConfigurationError("内置模型缺少引用加密密钥，无法读取授权引用")
        raw = self._box.open(bytes(sealed)).decode("utf-8")
        kind, _, value = raw.partition("\n")
        return ProtectedRef(kind=kind, value=value)

    async def issue(
        self,
        *,
        client_message_id: str,
        offer_id: str,
        price_version: str,
        selection_revision: int | None,
        max_charge_mu: str,
        runtime: str,
        permission_mode: str,
        task_id: str | None = None,
        client_request_id: str | None = None,
        content_commitment: str = "",
        commitment_salt: str = "",
    ) -> Grant:
        """申请一条发送授权（不冻结、不出站）。"""
        if not self._device_id:
            raise ConfigurationError("本机尚未绑定可用于内置模型的设备身份")
        return await self._client.create_grant(
            device_id=self._device_id,
            device_key_id=self._device_key_id,
            client_message_id=client_message_id,
            offer_id=offer_id,
            price_version=price_version,
            selection_revision=selection_revision,
            max_charge_mu=max_charge_mu,
            runtime=runtime,
            permission_mode=permission_mode,
            task_id=task_id,
            client_request_id=client_request_id,
            content_commitment=content_commitment,
            commitment_salt=commitment_salt,
        )

    async def exchange(
        self,
        *,
        grant_id: str,
        run_id: str,
        turn_id: str,
        task_id: str,
        client_message_id: str,
        content_commitment: str,
        runtime: str,
        permission_mode: str,
        model: str,
        wire_api: str,
        device_headers: dict[str, str],
    ) -> RunBinding:
        """把授权兑换成本轮 Run 的短期引用（一次授权最多绑定一个 Run）。"""
        if not grant_id:
            raise ConflictError(
                "内置模型必须携带本条发送授权",
                code="grant_denied",
                details={"reason": "grant_required"},
            )
        return await self._client.exchange_run(
            device_id=self._device_id,
            device_headers=device_headers,
            grant_id=grant_id,
            run_id=run_id,
            turn_id=turn_id,
            task_id=task_id,
            client_message_id=client_message_id,
            content_commitment=content_commitment,
            runtime=runtime,
            permission_mode=permission_mode,
            model=model,
            wire_api=wire_api,
        )

    async def revoke(self, grant_id: str) -> dict[str, Any]:
        """撤销未用授权；已出站请求继续由云端对账。"""
        if not grant_id:
            return {"revoked": False, "reason": "no_grant"}
        return await self._client.revoke_grant(grant_id)

    async def state(self, grant_id: str) -> dict[str, Any]:
        return await self._client.get_grant(grant_id)


def ensure_grant_matches_snapshot(grant: Grant, snapshot: dict[str, Any]) -> None:
    """授权与轮次快照必须指向同一报价版本，否则拒绝出站（防止旧价被新价覆盖）。"""
    expected = str(snapshot.get("price_version") or "")
    if expected and grant.price_version and grant.price_version != expected:
        raise ConflictError(
            "报价版本已变化，请重新确认本轮费用",
            code="price_changed",
            details={"expected": expected, "actual": grant.price_version},
        )
    if grant.expired():
        raise ConflictError(
            "发送授权已过期，请重新确认后发送",
            code="grant_denied",
            details={"grant_id": grant.grant_id, "reason": "expired"},
        )


def selection_snapshot_of(turn: Any) -> dict[str, Any]:
    """轮次快照的安全投影（不含授权引用与任何密钥）。"""
    snapshot = getattr(turn, "selection_snapshot", None)
    return dict(snapshot) if isinstance(snapshot, dict) else {}


__all__ = [
    "GrantService",
    "ProtectedRef",
    "ensure_grant_matches_snapshot",
    "selection_snapshot_of",
]
