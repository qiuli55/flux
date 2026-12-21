"""账号云 / B 机 commerce 接口的客户端封装（内置模型实施单 §6、§8）。

本模块只负责**请求与响应形状**，不做账务判断：钱包、授权、冻结与结算的权威都在云端。
执行端拿到的是「本轮受限引用」，不是可复用凭据。

两种模式：

- `mock=True`（默认）：返回与文档契约同形的模拟数据，不发起任何网络请求。
  用于本地联调、单测与 D 线的契约对齐；模拟数据不代表真实可用供应。
- `mock=False`：按文档路径请求真实云端，签名头由 `core.commerce.device_keys` 生成。

契约假设（A/B 尚未发布最终字段，均按主文档 §6 写，差异在交付报告中列出）：

- `POST /api/me/commerce/grants` → `grant_id、expires_at、max_charge_mu、price_version`
- `GET /api/me/commerce/grants/{grant_id}` → 授权状态与剩余预算
- `POST /api/me/commerce/grants/{grant_id}/revoke` → 撤销未用授权
- `POST /api/devices/{device_id}/commerce/runs` → 兑换授权，返回短期授权引用与限制
- `POST /api/devices/{device_id}/commerce/runs/{run_id}/inferences` → 结构化事件流
- `GET /api/devices/{device_id}/commerce/runs/{run_id}/requests/{logical_request_id}`
- `POST /api/devices/{device_id}/commerce/runs/{run_id}/close`
- `GET /api/me/commerce/catalog?device_id=&runtime=&mode=`
"""

from __future__ import annotations

import json
import secrets
import time
import uuid
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import httpx

from flux.core.commerce.device_keys import json_body
from flux.errors import ConfigurationError, ProviderError
from flux.logging import get_logger

if TYPE_CHECKING:
    from flux.config import Settings

logger = get_logger(__name__)

#: 云 commerce 接口的默认超时（秒）
DEFAULT_TIMEOUT = 30.0
#: 一次推理事件流的最长空闲时间（秒）；超过按通道不可用处理，不重放
STREAM_IDLE_TIMEOUT = 300.0

#: 模拟目录：字段与主文档 §6.1 的商品样例一致，数值仅供测试
MOCK_OFFER: dict[str, Any] = {
    "catalog_revision": 1,
    "offer_id": "offer_demo",
    "display_name": "示例代码模型",
    "model_id": "demo-code",
    "wire_api": "chat",
    "routes": [
        {"runtime": "dsh", "backend": "dsh", "modes": ["normal"]},
        {"runtime": "opencode", "backend": "sdk", "modes": ["normal"]},
    ],
    "context_window": 131072,
    "max_output": 4096,
    "capabilities": {
        "stream": True,
        "tools": True,
        "vision": False,
        "reasoning_levels": ["none"],
    },
    "price_version": "pv_1",
    "currency": "CNY",
    "rates_mu_per_million": {
        "input_uncached": "2000000",
        "cache_read": "500000",
        "cache_write": "2000000",
        "output": "8000000",
    },
    "availability": "available",
    "valid_until": None,
}


@dataclass(frozen=True, slots=True)
class Grant:
    """一条发送授权（云端签发）。`grant_id` 本身不能单独调用推理服务。"""

    grant_id: str
    expires_at: float
    max_charge_mu: str
    price_version: str
    state: str = "issued"

    def expired(self, *, now: float | None = None) -> bool:
        return (now if now is not None else time.time()) >= self.expires_at

    def to_dict(self) -> dict[str, Any]:
        return {
            "grant_id": self.grant_id,
            "expires_at": _iso(self.expires_at),
            "max_charge_mu": self.max_charge_mu,
            "price_version": self.price_version,
            "state": self.state,
        }


@dataclass(frozen=True, slots=True)
class RunBinding:
    """兑换授权后的 Run 绑定事实（短期授权引用只在内存里用于本轮请求）。"""

    run_id: str
    authorization_ref: str = field(repr=False)
    expires_at: float
    wire_api: str = "chat"
    max_charge_mu: str = "0"
    model: str = ""

    def to_dict(self) -> dict[str, Any]:
        # 授权引用不外露：任务投影、日志、事件都只看到 run 级事实
        return {
            "run_id": self.run_id,
            "expires_at": _iso(self.expires_at),
            "wire_api": self.wire_api,
            "max_charge_mu": self.max_charge_mu,
            "model": self.model,
        }


@dataclass(frozen=True, slots=True)
class RequestStatus:
    logical_request_id: str
    status: str
    billing_state: str = ""
    charge_mu: str = "0"

    def to_dict(self) -> dict[str, Any]:
        return {
            "logical_request_id": self.logical_request_id,
            "status": self.status,
            "billing_state": self.billing_state,
            "charge_mu": self.charge_mu,
        }


def _iso(timestamp: float) -> str:
    from datetime import datetime, timezone

    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat()


class CommerceCloudClient:
    """commerce 云端客户端；`mock=True` 时完全不发网络请求。"""

    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        signer: Callable[..., dict[str, str]] | None = None,
    ) -> None:
        self._settings = settings
        self._base_url = str(getattr(settings, "cloud_base_url", "") or "").rstrip("/")
        self._mock = bool(getattr(settings, "commerce_cloud_mock", True))
        self._timeout = float(getattr(settings, "commerce_timeout_seconds", DEFAULT_TIMEOUT))
        self._transport = transport
        self._signer = signer
        self._client: httpx.AsyncClient | None = None

    @property
    def mock(self) -> bool:
        return self._mock

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    # --- 目录 ---

    async def catalog(self, *, device_id: str, runtime: str, mode: str) -> dict[str, Any]:
        """可用商品目录；模拟模式返回固定一条，真实模式转发云端。"""
        if self._mock:
            return dict(MOCK_OFFER)
        return await self._request(
            "GET",
            "/api/me/commerce/catalog",
            params={"device_id": device_id, "runtime": runtime, "mode": mode},
        )

    # --- 授权 ---

    async def create_grant(
        self,
        *,
        device_id: str,
        device_key_id: str,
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
        body = {
            "device_id": device_id,
            "device_key_id": device_key_id,
            "client_message_id": client_message_id,
            "offer_id": offer_id,
            "price_version": price_version,
            "selection_revision": selection_revision,
            "max_charge_mu": max_charge_mu,
            "runtime": runtime,
            "permission_mode": permission_mode,
            "task_id": task_id,
            "client_request_id": client_request_id,
            "commitment_version": 1,
            "commitment_salt": commitment_salt,
            "content_commitment": content_commitment,
        }
        if self._mock:
            now = time.time()
            return Grant(
                grant_id=f"grant_mock_{uuid.uuid4().hex[:16]}",
                expires_at=now + 90.0,
                max_charge_mu=max_charge_mu,
                price_version=price_version,
            )
        payload = await self._request("POST", "/api/me/commerce/grants", json=body)
        return Grant(
            grant_id=str(payload.get("grant_id") or ""),
            expires_at=_parse_iso(payload.get("expires_at")),
            max_charge_mu=str(payload.get("max_charge_mu") or "0"),
            price_version=str(payload.get("price_version") or price_version),
            state=str(payload.get("state") or "issued"),
        )

    async def get_grant(self, grant_id: str) -> dict[str, Any]:
        if self._mock:
            return {
                "grant_id": grant_id,
                "state": "issued",
                "remaining_mu": "500000",
            }
        return await self._request("GET", f"/api/me/commerce/grants/{grant_id}")

    async def revoke_grant(self, grant_id: str) -> dict[str, Any]:
        """撤销未用授权；在途请求继续由云端对账（不释放已发生的结算）。"""
        if self._mock:
            return {"grant_id": grant_id, "state": "revoked"}
        return await self._request("POST", f"/api/me/commerce/grants/{grant_id}/revoke")

    # --- Run 绑定与推理 ---

    async def exchange_run(
        self,
        *,
        device_id: str,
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
    ) -> RunBinding:
        if self._mock:
            return RunBinding(
                run_id=run_id,
                authorization_ref=f"auth_mock_{secrets.token_hex(12)}",
                expires_at=time.time() + 300.0,
                wire_api=wire_api,
                max_charge_mu="500000",
                model=model,
            )
        path = f"/api/devices/{device_id}/commerce/runs"
        body = {
            "grant_id": grant_id,
            "run_id": run_id,
            "turn_id": turn_id,
            "task_id": task_id,
            "client_message_id": client_message_id,
            "content_commitment": content_commitment,
            "runtime": runtime,
            "permission_mode": permission_mode,
            "model": model,
            "wire_api": wire_api,
        }
        # 先序列化再签名，然后把同一份字节原样发出：`Content-Digest` 必须对得上
        encoded = json_body(body)
        headers = self._signed_headers(
            "POST", path, encoded, grant_ref=grant_id, logical_request_id=run_id
        )
        payload = await self._request(
            "POST",
            path,
            content=encoded,
            headers=headers,
            no_store=True,
        )
        return RunBinding(
            run_id=str(payload.get("run_id") or run_id),
            authorization_ref=str(payload.get("authorization_ref") or ""),
            expires_at=_parse_iso(payload.get("expires_at")),
            wire_api=str(payload.get("wire_api") or wire_api),
            max_charge_mu=str(payload.get("max_charge_mu") or "0"),
            model=str(payload.get("model") or model),
        )

    def _signed_headers(
        self,
        method: str,
        path: str,
        body: bytes,
        *,
        grant_ref: str,
        logical_request_id: str,
    ) -> dict[str, str]:
        """按真实路径与真实字节生成签名头；没有签名器时返回空头。"""
        if self._signer is None:
            return {}
        return self._signer(
            method=method,
            url=self.target_uri(path),
            body=body,
            authorization_ref=grant_ref,
            logical_request_id=logical_request_id,
        )

    def target_uri(self, path: str) -> str:
        """拼出 `@target-uri` 用的绝对地址；签名必须覆盖真实请求的目标。

        模拟模式没有真实云端地址，用固定的测试入口，保证同一组输入生成同样的头。
        """
        base = self._base_url or ("https://cloud.flux.test" if self._mock else "")
        if not base:
            raise ConfigurationError("未配置账号云地址，内置模型不可用")
        return f"{base.rstrip('/')}{path if path.startswith('/') else '/' + path}"

    async def stream_inference(
        self,
        *,
        device_id: str,
        device_headers: dict[str, str],
        run_id: str,
        authorization_ref: str,
        payload: dict[str, Any],
        body: bytes | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        """一次模型步骤的结构化事件流（§8.3）。

        事件类型：`accepted / text_delta / tool_call_delta / tool_call_ready /
        usage_final / billing_state / completed / cancelled / failed`。

        `device_headers` 由本机适配器签好（它持有设备私钥，也知道真实字节）；
        `body` 是**已签名的那份字节**，真实请求必须原样发送它，不能再让 httpx
        按 `json=` 重新序列化，否则 `Content-Digest` 与正文对不上。
        """
        if self._mock:
            async for event in self._mock_stream(payload):
                yield event
            return
        encoded = body if body is not None else json_body(payload)
        path = f"/api/devices/{device_id}/commerce/runs/{run_id}/inferences"
        headers = {**device_headers}
        if authorization_ref:
            # 短期兑换引用走业务头；`x-flux-grant`（已参与签名）放的是用户授权引用
            headers["X-Flux-Authorization"] = authorization_ref
        async for event in self._real_stream(path=path, headers=headers, payload=encoded):
            yield event

    async def request_status(
        self,
        *,
        device_id: str,
        run_id: str,
        logical_request_id: str,
        grant_ref: str = "",
    ) -> RequestStatus:
        if self._mock:
            return RequestStatus(
                logical_request_id=logical_request_id,
                status="settled",
                billing_state="settled",
                charge_mu="1000",
            )
        path = f"/api/devices/{device_id}/commerce/runs/{run_id}/requests/{logical_request_id}"
        headers = self._signed_headers(
            "GET", path, b"", grant_ref=grant_ref, logical_request_id=logical_request_id
        )
        payload = await self._request("GET", path, headers=headers)
        return RequestStatus(
            logical_request_id=str(payload.get("logical_request_id") or logical_request_id),
            status=str(payload.get("status") or "unknown"),
            billing_state=str(payload.get("billing_state") or ""),
            charge_mu=str(payload.get("charge_mu") or "0"),
        )

    async def close_run(
        self,
        *,
        device_id: str,
        run_id: str,
        reason: str,
        grant_ref: str = "",
    ) -> dict[str, Any]:
        """记录本轮结束或取消并阻止新请求；不指定扣款、不释放在途冻结。"""
        if self._mock:
            return {"run_id": run_id, "closed": True, "reason": reason}
        path = f"/api/devices/{device_id}/commerce/runs/{run_id}/close"
        encoded = json_body({"reason": reason})
        headers = self._signed_headers(
            "POST", path, encoded, grant_ref=grant_ref, logical_request_id=run_id
        )
        return await self._request("POST", path, content=encoded, headers=headers)

    # --- 模拟事件流 ---

    async def _mock_stream(self, payload: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
        logical_request_id = str(payload.get("logical_request_id") or uuid.uuid4().hex)
        yield {
            "type": "accepted",
            "logical_request_id": logical_request_id,
            "step_index": int(payload.get("step_index") or 1),
            "held_mu": "200000",
        }
        text = _mock_reply(payload)
        for piece in _chunks(text):
            yield {"type": "text_delta", "text": piece}
        yield {
            "type": "usage_final",
            "usage": {
                "input_uncached": 10,
                "cache_read": 0,
                "cache_write": 0,
                "output": max(1, len(text) // 2),
            },
            "evidence_ref": "evidence_mock_01",
        }
        yield {
            "type": "billing_state",
            "state": "settled",
            "charge_mu": "56",
            "ledger_revision": 1,
        }
        yield {"type": "completed", "finish_reason": "stop"}

    # --- 真实请求 ---

    async def _real_stream(
        self,
        *,
        path: str,
        headers: dict[str, str],
        payload: bytes,
    ) -> AsyncIterator[dict[str, Any]]:
        request_headers = {
            **headers,
            "Accept": "text/event-stream",
            "Content-Type": "application/json",
            "Cache-Control": "no-store",
        }
        url = f"{self._base_url}{path}"
        timeout = httpx.Timeout(self._timeout, read=STREAM_IDLE_TIMEOUT)
        async with (
            httpx.AsyncClient(timeout=timeout, transport=self._transport) as client,
            client.stream("POST", url, content=payload, headers=request_headers) as response,
        ):
            if response.status_code >= 400:
                body = await response.aread()
                raise ProviderError(
                    "内置模型服务拒绝了本次推理",
                    details={
                        "status": response.status_code,
                        "body": body[:400].decode("utf-8", "replace"),
                    },
                )
            async for event in _iter_sse_events(response):
                yield event

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        content: bytes | None = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        no_store: bool = False,
    ) -> dict[str, Any]:
        if not self._base_url:
            raise ConfigurationError("未配置账号云地址，内置模型不可用")
        request_headers = {"Accept": "application/json", **(headers or {})}
        if content is not None:
            # 已签名的字节原样发出，不能再让 httpx 重新序列化
            request_headers["Content-Type"] = "application/json"
        if no_store:
            request_headers["Cache-Control"] = "no-store"
        client = self._client
        if client is None:
            client = httpx.AsyncClient(
                timeout=self._timeout, transport=self._transport, base_url=self._base_url
            )
            self._client = client
        response = await client.request(
            method,
            path,
            json=json if content is None else None,
            content=content,
            params=params,
            headers=request_headers,
        )
        if response.status_code >= 400:
            raise ProviderError(
                "内置模型服务暂不可用",
                details={"status": response.status_code, "path": path},
            )
        try:
            body = response.json()
        except ValueError as exc:
            raise ProviderError("内置模型服务返回了非 JSON 响应") from exc
        return body.get("data", body) if isinstance(body, dict) else {}


def _mock_reply(payload: dict[str, Any]) -> str:
    """模拟回复：固定前缀 + 本轮用户内容，便于断言"内容确实过了一遍适配器"。"""
    current = (payload.get("input") or {}).get("current_user") or ""
    text = current if isinstance(current, str) else str(current)
    return f"[flux-mock] {text.strip() or 'ok'}"


def _chunks(text: str, size: int = 8) -> list[str]:
    return [text[index : index + size] for index in range(0, len(text), size)] or [""]


async def _iter_sse_events(response: httpx.Response) -> AsyncIterator[dict[str, Any]]:
    """把云端 SSE 解析成**扁平**事件字典；`[DONE]` 结束，忽略空行与注释。

    B 的帧形如 `event: tool_call_ready` + `data: {"gateway_request_id":…,"seq":…,"data":{…}}`：
    真正的事件字段在 `data` 信封里，事件名在 `event:` 行。这里统一摊平成
    `{"type": <事件名>, **<字段>}`，并按 `(gateway_request_id, seq)` 去重——重连补发
    不会把同一段文本追加两次，也不会让同一个工具调用重复生效。
    """
    event_name = ""
    seen: set[tuple[str, int]] = set()
    async for line in response.aiter_lines():
        if not line:
            event_name = ""
            continue
        if line.startswith(":"):
            continue
        if line.startswith("event:"):
            event_name = line[6:].strip()
            continue
        if not line.startswith("data:"):
            continue
        raw = line[5:].strip()
        if raw == "[DONE]":
            return
        try:
            body = json.loads(raw)
        except ValueError:
            logger.warning("内置模型事件不是合法 JSON，已跳过")
            continue
        if not isinstance(body, dict):
            continue
        event = _flatten_event(body, event_name)
        request_id = str(body.get("gateway_request_id") or "")
        seq = body.get("seq")
        if request_id and isinstance(seq, int):
            if (request_id, seq) in seen:
                continue
            seen.add((request_id, seq))
        yield event


def _flatten_event(body: dict[str, Any], event_name: str) -> dict[str, Any]:
    """把 B 的 `{gateway_request_id, seq, data}` 信封摊平成带 `type` 的事件。"""
    inner = body.get("data")
    if isinstance(inner, dict) and ("seq" in body or "gateway_request_id" in body):
        event = dict(inner)
        if isinstance(body.get("seq"), int):
            event.setdefault("seq", body["seq"])
        if body.get("gateway_request_id"):
            event.setdefault("gateway_request_id", body["gateway_request_id"])
    else:
        event = dict(body)
    if event_name and "type" not in event:
        event["type"] = event_name
    return event


def _parse_iso(value: Any) -> float:
    from datetime import datetime

    if isinstance(value, (int, float)):
        return float(value)
    raw = str(value or "").strip()
    if not raw:
        return 0.0
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


__all__ = [
    "MOCK_OFFER",
    "CommerceCloudClient",
    "Grant",
    "RequestStatus",
    "RunBinding",
]
