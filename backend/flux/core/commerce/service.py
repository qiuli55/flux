"""内置模型在本机的装配与执行收口（内置模型实施单 §7、§8）。

本模块把分散的部件装成两个对外能力：

- `CommerceService.capabilities()`：本机实际能力（`GET /api/v1/commerce/capabilities`）；
- `CommerceService.open_adapter(...)`：为一轮付费 Run 兑换授权并打开本机受限入口。

设计取舍：

- **只报真实能力**：`flux` 只有在总开关、目录开关、运行后端（官方 SDK）与设备签名密钥
  都就绪时才出现在 `supported_sources` 里；任何一项缺失就整条来源消失，客户端因此
  不展示付费发送。未验证的协议组合不进 `supported_wire_apis`。
- **失败即拒绝**：兑换授权、打开适配器、构造通道任何一步失败都抛错；绝不返回空通道让
  worker 回落到 Agent 原生配置（那等于静默改用别的来源，可能是用户的官方订阅）。
- **共享启动层拦截**：`ensure_paid_start_allowed` 供团队 / 自动化 / 自动重试等入口调用，
  这些路径没有本人授权就必须拒绝，不能只靠 UI 隐藏。
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Any

from flux.cloud.commerce import CommerceCloudClient
from flux.core.agent_runtime.runtimes.base import (
    RUNTIME_CLAUDE_CODE,
    RUNTIME_CODEX,
    RUNTIME_DSH,
    RUNTIME_OPENCODE,
    ModelChannel,
)
from flux.core.agent_runtime.runtimes.routing import execution_backend_for, sdk_enabled_for
from flux.core.commerce.device_keys import DeviceKey, load_or_create, sign_headers
from flux.core.commerce.grants import GrantService, ProtectedRef
from flux.core.commerce.local_adapter import (
    AdapterScope,
    LocalModelAdapter,
    assert_channel_is_restricted,
    build_restricted_channel,
)
from flux.core.commerce.request_store import TurnRequestStore
from flux.core.commerce.selection import CONTRACT_VERSION
from flux.core.context.secretbox import SecretBox
from flux.enums import ModelSource, PermissionMode, SelectionState
from flux.errors import (
    AIOSError,
    ConfigurationError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
)
from flux.logging import get_logger

logger = get_logger(__name__)

#: 已验证可用内置模型的 SDK runtime（其余 runtime 一律不进能力接口）
VERIFIED_RUNTIMES: tuple[str, ...] = (
    RUNTIME_DSH,
    RUNTIME_OPENCODE,
    RUNTIME_CODEX,
    RUNTIME_CLAUDE_CODE,
)
#: 已验证的协议组合：Codex 只验过 Responses，OpenCode 验过 chat，Claude Code 验过 messages
_RUNTIME_WIRE_APIS: dict[str, tuple[str, ...]] = {
    "dsh": ("chat",),
    "copilot": ("chat",),
    "antigravity": ("gemini",),
    "gemini": ("gemini",),
    RUNTIME_OPENCODE: ("chat",),
    RUNTIME_CODEX: ("responses",),
    RUNTIME_CLAUDE_CODE: ("messages",),
}


@dataclass(slots=True)
class PaidRunContext:
    """一轮付费 Run 的受限上下文：适配器 + 通道 + 快照事实。

    `close()` 是唯一收尾入口：Run 结束、取消、启动失败、账号解绑都调它。
    """

    adapter: LocalModelAdapter
    channel: ModelChannel
    turn_id: uuid.UUID
    run_id: str
    grant_id: str
    binding: dict[str, Any] = field(default_factory=dict)

    async def close(self) -> None:
        await self.adapter.close()


class CommerceService:
    """内置模型的装配、能力声明与受限通道构造。"""

    def __init__(
        self,
        settings: Any,
        *,
        client: CommerceCloudClient | None = None,
        request_store: TurnRequestStore | None = None,
        box: SecretBox | None = None,
        box_provider: Any = None,
    ) -> None:
        self._settings = settings
        self._client = client or CommerceCloudClient(settings, signer=self._sign_request)
        self._requests = request_store
        self._box = box
        #: 懒加载的信封来源：密钥库主密钥文件在首次使用时才生成
        self._box_provider = box_provider
        self._device_key: DeviceKey | None = None
        self._grants: GrantService | None = None
        self._device_id = str(getattr(settings, "commerce_device_id", "") or "").strip()

    # --- 装配 ---

    @property
    def client(self) -> CommerceCloudClient:
        return self._client

    @property
    def device_id(self) -> str:
        return self._device_id or _device_id_from_settings(self._settings)

    def device_key(self) -> DeviceKey:
        """懒加载本机设备签名密钥（0600 落盘，私钥不离开本进程）。"""
        if self._device_key is None:
            device_id = self.device_id
            if not device_id:
                raise ConfigurationError("本机尚未绑定设备身份，内置模型不可用")
            self._device_key = load_or_create(
                self._settings.commerce_device_key_path, device_id=device_id
            )
        return self._device_key

    def grant_service(self) -> GrantService:
        if self._grants is None:
            key = self.device_key()
            self._grants = GrantService(
                self._client,
                box=self.box,
                device_id=key.device_id,
                device_key_id=key.key_id,
            )
        return self._grants

    @property
    def box(self) -> SecretBox | None:
        if self._box is None and self._box_provider is not None:
            self._box = self._box_provider()
        return self._box

    def set_request_store(self, store: TurnRequestStore) -> None:
        self._requests = store

    def _sign_request(
        self,
        *,
        method: str,
        url: str,
        body: bytes,
        authorization_ref: str,
        logical_request_id: str,
    ) -> dict[str, str]:
        """给云端客户端用的签名器：每次出站换新 nonce（重试也不能复用）。"""
        return sign_headers(
            self.device_key(),
            method=method,
            url=url,
            body=body,
            authorization_ref=authorization_ref,
            logical_request_id=logical_request_id,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    # --- 能力 ---

    def flux_available(self) -> bool:
        """`flux` 来源当前是否真的可执行（任何一项缺失都返回 False）。"""
        if not bool(getattr(self._settings, "commerce_enabled", False)):
            return False
        if not bool(getattr(self._settings, "commerce_catalog_enabled", False)):
            return False
        if not self.device_id:
            return False
        return bool(self.verified_runtimes())

    def verified_runtimes(self) -> tuple[str, ...]:
        """本节点真正会走官方 SDK、且协议组合已验证的 runtime。"""
        return tuple(
            runtime
            for runtime in (
                _RUNTIME_WIRE_APIS
                if getattr(self._settings, "commerce_personal_gateway", False)
                else VERIFIED_RUNTIMES
            )
            if (runtime == "dsh" and getattr(self._settings, "dsh_enabled", False))
            or (
                sdk_enabled_for(self._settings, runtime)
                and execution_backend_for(self._settings, runtime) == "sdk"
            )
        )

    def wire_api_for(self, runtime: str) -> str:
        """该 runtime 已验证的协议；未验证返回空串（调用方据此拒绝启动）。"""
        apis = _RUNTIME_WIRE_APIS.get(str(runtime or "").strip().lower(), ())
        return apis[0] if apis else ""

    def supported_wire_apis(self) -> tuple[str, ...]:
        seen: list[str] = []
        for runtime in self.verified_runtimes():
            for wire in _RUNTIME_WIRE_APIS.get(runtime, ()):
                if wire not in seen:
                    seen.append(wire)
        return tuple(seen)

    def capabilities(self) -> dict[str, Any]:
        """只返回本机实际能力；客户端据此决定是否展示付费发送。

        `runtime_backend` 是本节点真实的执行后端（SDK 清单决定的，与是否开通付费无关）；
        `supported_wire_apis` 只在付费来源真的可用时才有意义，否则为空——
        客户端据此判断"这个节点能不能跑内置模型"，而不是看它有没有装 SDK。
        """
        runtimes = self.verified_runtimes()
        sources: list[str] = [ModelSource.NATIVE.value, ModelSource.BYOK.value]
        flux = self.flux_available()
        if flux:
            sources.append(ModelSource.FLUX.value)
        return {
            "contract_version": CONTRACT_VERSION,
            "supported_sources": sources,
            "runtime_backend": {
                runtime: execution_backend_for(self._settings, runtime) for runtime in runtimes
            },
            "supported_wire_apis": list(self.supported_wire_apis()) if flux else [],
            "permission_modes": [mode.value for mode in PermissionMode],
            "device_binding_state": "bound" if self.device_id else "unbound",
            "supports_signed_inference": self.device_id != "",
            # 本节点没有持久化排队：运行中发送会被拒绝（turn_busy），不模拟排队。
            "supports_turn_queue": False,
            "commerce_enabled": bool(getattr(self._settings, "commerce_enabled", False)),
            "commerce_mock": bool(getattr(self._settings, "commerce_cloud_mock", True)),
        }

    # --- 付费 Run ---

    def ensure_paid_start_allowed(self, *, origin: str, grant_id: str | None) -> None:
        """共享启动层的统一闸门：没有本人授权的付费 Run 一律拒绝。

        团队派活、自动化、自动重试、后台修复这些入口没有「用户刚刚点了发送」这一事实，
        因此没有有效 `grant_id` 就不能启动付费来源。原生与自备路径不受影响。
        """
        if not bool(getattr(self._settings, "commerce_enabled", False)):
            return
        if not (grant_id or "").strip():
            raise PermissionDeniedError(
                "该入口没有本人发送授权，不能启动内置付费模型",
                code="grant_denied",
                details={"origin": origin, "reason": "grant_required"},
            )

    async def open_paid_run(
        self,
        *,
        run_id: str,
        task: Any,
        turn_id: uuid.UUID,
        client_message_id: str,
        model: str,
        wire_api: str,
        permission_mode: str,
        offer_id: str,
        price_version: str,
        selection_revision: int | None,
        grant_id: str,
        content_commitment: str = "",
        max_output_tokens: int = 4096,
        runtime_id: str = "",
    ) -> PaidRunContext:
        """兑换授权并打开本轮受限入口；任何一步失败都抛错（绝不返回空通道）。"""
        if not self.flux_allowed_for_runtime(permission_mode=permission_mode):
            raise ConfigurationError("本节点当前不能执行内置模型")
        if not (grant_id or "").strip():
            raise PermissionDeniedError(
                "内置模型必须携带本条发送授权",
                code="grant_denied",
                details={"reason": "grant_required"},
            )
        if not self.client.mock and grant_id.startswith("grant_mock_"):
            raise PermissionDeniedError("模拟授权不能用于真实消费", code="grant_denied")
        key = self.device_key()
        grants = self.grant_service()
        task_id = str(getattr(task, "id", "") or "")
        personal = self._settings.commerce_personal_gateway
        if personal:
            import time

            from flux.cloud.commerce import RunBinding
            from flux.core.commerce.personal import is_domestic_model

            if (
                not grant_id.startswith("na_")
                or not offer_id.startswith("na_")
                or runtime_id not in self.verified_runtimes()
                or wire_api != self.wire_api_for(runtime_id)
                or (runtime_id == "dsh" and not is_domestic_model(model))
                or permission_mode != "normal"
            ):
                raise PermissionDeniedError("个人网关授权与所选模型不符", code="grant_denied")
            binding = RunBinding(
                run_id=run_id,
                authorization_ref=grant_id,
                expires_at=time.time() + 120,
                model=model,
                wire_api=wire_api,
            )
        else:
            binding = await grants.exchange(
                grant_id=grant_id,
                run_id=run_id,
                turn_id=str(turn_id),
                task_id=task_id,
                client_message_id=client_message_id,
                content_commitment=content_commitment,
                runtime=str(getattr(task, "agent_runtime", "") or ""),
                permission_mode=permission_mode,
                model=model,
                wire_api=wire_api,
            )
        scope = AdapterScope(
            run_id=binding.run_id,
            task_id=task_id,
            turn_id=str(turn_id),
            client_message_id=client_message_id,
            model=model,
            wire_api=binding.wire_api or wire_api,
            permission_mode=permission_mode,
            offer_id=offer_id,
            price_version=price_version,
            selection_revision=selection_revision,
            content_commitment=content_commitment,
            max_output_tokens=max_output_tokens,
        )

        async def _record_dispatch(logical_request_id: str, step_index: int) -> None:
            if self._requests is None:
                return
            try:
                await self._requests.record(
                    turn_id=turn_id,
                    logical_request_id=logical_request_id,
                    run_id=binding.run_id,
                    step_index=step_index,
                    dispatched=True,
                )
            except Exception:
                logger.error("登记内置推理请求失败 turn=%s", turn_id)
                raise

        from flux.core.commerce.personal import PersonalAdapter

        adapter_type = PersonalAdapter if personal else LocalModelAdapter
        adapter = adapter_type(
            **({"settings": self._settings} if personal else {}),
            client=self._client,
            device_key=key,
            scope=scope,
            authorization_ref=binding.authorization_ref,
            # `x-flux-grant` 放用户授权引用；短期 `authorization_ref` 只用于
            # `X-Flux-Authorization` 业务头，两者不能混用
            grant_ref=grant_id,
            on_dispatch=_record_dispatch,
        )
        try:
            adapter_binding = await adapter.open()
            if personal and runtime_id == "dsh":
                adapter_binding.provider = "deepseek"
        except Exception:
            # 打开失败：撤销未用授权并清理，避免留下一个没人用的付费入口
            await adapter.close()
            if not personal:
                await self._safe_revoke(grants, grant_id)
            raise
        channel = build_restricted_channel(adapter_binding)
        assert_channel_is_restricted(channel)
        return PaidRunContext(
            adapter=adapter,
            channel=channel,
            turn_id=turn_id,
            run_id=binding.run_id,
            grant_id=grant_id,
            binding=binding.to_dict(),
        )

    def flux_allowed_for_runtime(self, *, permission_mode: str) -> bool:
        """总开关 + 目录开关 + 已验证 runtime 三项齐全才允许执行付费来源。"""
        if not self.flux_available():
            return False
        return permission_mode in {mode.value for mode in PermissionMode}

    async def _safe_revoke(self, grants: GrantService, grant_id: str) -> None:
        try:
            await grants.revoke(grant_id)
        except Exception:  # noqa: BLE001 - 撤销失败只记日志，不影响主错误
            logger.warning("撤销内置模型授权失败 grant=%s", grant_id, exc_info=True)

    # --- 任务选择 ---

    async def offers(self, runtime: str, mode: str) -> list[dict[str, Any]]:
        if (
            not self.flux_allowed_for_runtime(permission_mode=mode)
            or runtime not in self.verified_runtimes()
        ):
            return []
        if self._settings.commerce_personal_gateway:
            from flux.core.commerce import personal

            if mode != "normal" or self.client.mock:
                return []
            return [
                dict(item, wire_api=self.wire_api_for(runtime))
                for item in await personal.personal_catalog(self._settings)
                if runtime != "dsh" or personal.is_domestic_model(item.get("model_id"))
            ]
        from flux.core.commerce.personal import is_domestic_model

        catalog = await self._client.catalog(device_id=self.device_id, runtime=runtime, mode=mode)
        if not isinstance(catalog, dict):
            raise ConfigurationError("内置模型目录不可用")
        items = catalog.get("items", [catalog])
        return [
            item
            for item in items
            if isinstance(item, dict)
            and item.get("availability") == "available"
            and (runtime != "dsh" or self._client.mock or is_domestic_model(item.get("model_id")))
            and item.get("wire_api") == self.wire_api_for(runtime)
            and item.get("model_id")
            and item.get("offer_id")
            and item.get("price_version")
            and (
                not item.get("routes")
                or any(
                    route.get("runtime") == runtime
                    and route.get("backend") == execution_backend_for(self._settings, runtime)
                    and mode in route.get("modes", [])
                    for route in item["routes"]
                )
            )
        ]

    async def ensure_offer(
        self, *, offer_id: str, price_version: str, model: str, runtime: str, mode: str
    ) -> dict[str, Any]:
        offers = await self.offers(runtime, mode)
        offer = next(
            (it for it in offers if it["offer_id"] == offer_id and it["model_id"] == model), None
        )
        if offer is None:
            raise NotFoundError(
                "内置模型不可用，请刷新目录",
                code="unsupported_route",
                details={"offer_id": offer_id},
            )
        if str(offer.get("price_version") or "") != price_version:
            raise ConflictError(
                "报价版本已变化，请刷新后重新确认",
                code="price_changed",
                details={
                    "expected": price_version,
                    "current": str(offer.get("price_version") or ""),
                },
            )
        return offer

    # --- 取消 ---

    async def cancel_turn(
        self,
        *,
        grant_id: str | None,
        run_id: str | None,
        dispatched: bool,
        reason: str = "cancelled",
    ) -> dict[str, Any]:
        """未出站：撤销未用授权；已出站：只传停止意图，保留云端结算。"""
        result: dict[str, Any] = {"grant_revoked": False, "stop_intent": False}
        if self._settings.commerce_personal_gateway:
            return result
        if dispatched:
            if run_id:
                key = self.device_key()
                closing = self._client.close_run(
                    device_id=key.device_id,
                    run_id=run_id,
                    reason=reason,
                    grant_ref=grant_id or "",
                )
                try:
                    result["close"] = await closing
                except Exception:  # noqa: BLE001 - 云端不可达不影响本地取消
                    logger.warning("内置模型停止意图未送达 run=%s", run_id, exc_info=True)
            result["stop_intent"] = True
            return result
        if grant_id:
            try:
                result["revoke"] = await self.grant_service().revoke(grant_id)
                result["grant_revoked"] = True
            except Exception:  # noqa: BLE001
                logger.warning("撤销授权失败 grant=%s", grant_id, exc_info=True)
        return result


def _device_id_from_settings(settings: Any) -> str:
    """设备标识来源顺序：显式配置 → 设备凭据文件（flux-device-agent 写入）。"""
    configured = str(getattr(settings, "commerce_device_id", "") or "").strip()
    if configured:
        return configured
    path = getattr(settings, "device_credentials_path", None)
    if path is None:
        return ""
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return ""
    for line in raw.splitlines():
        key, _, value = line.strip().partition("=")
        if key.strip() == "FLUX_DEVICE_ID":
            return value.strip().strip("\"'")
    return ""


def seal_grant_ref(box: SecretBox | None, grant_id: str) -> bytes | None:
    """把授权引用封成密文供落库；没有密钥时返回 None（调用方据此拒绝付费发送）。"""
    if not grant_id:
        return None
    if box is None:
        raise ConfigurationError("内置模型缺少引用加密密钥")
    return box.seal(f"grant\n{grant_id}".encode())


def open_grant_ref(box: SecretBox | None, sealed: bytes | None) -> ProtectedRef | None:
    if not sealed:
        return None
    if box is None:
        raise ConfigurationError("内置模型缺少引用加密密钥")
    raw = box.open(bytes(sealed)).decode("utf-8")
    kind, _, value = raw.partition("\n")
    return ProtectedRef(kind=kind, value=value)


def selection_is_flux(task: Any) -> bool:
    return str(getattr(task, "model_source", "") or "") == ModelSource.FLUX.value


def ensure_selection_state(task: Any) -> None:
    """启动前确认选择有效；失效选择要求用户重选，不自动回落成别的来源。"""
    state = str(getattr(task, "selection_state", "") or "")
    if state and state != SelectionState.READY.value:
        raise ConflictError(
            "当前模型选择已失效，请重新选择后再发送",
            code="selection_changed",
            details={"selection_state": state},
        )


def summarize_error(exc: AIOSError) -> dict[str, Any]:
    return {"code": exc.code, "message": exc.message}


class CommerceRunRegistry:
    """进行中的付费 Run → 本机适配器（进程内）。

    只用来在 Run 终态时关闭入口；进程重启后它为空，此时按「适配器已随进程退出」
    处理——云端仍以 Run 关闭请求与请求状态查询为准（§8.1 第 6 条）。
    """

    def __init__(self) -> None:
        self._runs: dict[str, Any] = {}

    def add(self, run_id: str, paid: Any) -> None:
        self._runs[run_id] = paid

    def pop(self, run_id: str) -> Any | None:
        return self._runs.pop(run_id, None)

    def get(self, run_id: str) -> Any | None:
        return self._runs.get(run_id)

    def run_ids(self) -> tuple[str, ...]:
        return tuple(self._runs)

    async def close_run(self, run_id: str) -> bool:
        paid = self._runs.pop(run_id, None)
        if paid is None:
            return False
        try:
            await paid.close()
        except Exception:  # noqa: BLE001 - 关闭失败只记日志
            logger.warning("关闭本机适配器失败 run=%s", run_id, exc_info=True)
        return True

    async def aclose(self) -> None:
        for run_id in list(self._runs):
            await self.close_run(run_id)


class TurnGrantStore:
    """轮次授权引用的读写（落库只有密文）。

    `write()` 在受理时把 `grant_id` 封进 `task_turns.grant_ref`；`read()` 在执行与取消时
    解出明文。两个方向都不经过任务投影，接口响应永远看不到授权引用。
    """

    def __init__(self, commerce: CommerceService) -> None:
        self._commerce = commerce

    def seal(self, grant_id: str) -> bytes | None:
        return seal_grant_ref(self._commerce.box, grant_id)

    def read(self, turn: Any) -> str | None:
        ref = open_grant_ref(self._commerce.box, getattr(turn, "grant_ref", None))
        return ref.value if ref is not None else None

    async def attach(self, turn: Any, grant_id: str) -> None:
        """把授权引用写进轮次（调用方负责提交事务）。"""
        turn.grant_ref = self.seal(grant_id)


__all__ = [
    "CommerceRunRegistry",
    "CommerceService",
    "PaidRunContext",
    "TurnGrantStore",
    "VERIFIED_RUNTIMES",
    "ensure_selection_state",
    "open_grant_ref",
    "seal_grant_ref",
    "selection_is_flux",
]
