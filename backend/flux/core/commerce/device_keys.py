"""本机设备密钥与 RFC 9421 请求签名（内置模型实施单 §6.2）。

设备私钥只用于给**本机适配器发出的请求**签名，绝不进入 `ModelChannel`、任务投影、
日志或任何会序列化给 worker 的对象。密钥落盘在 Flux 私有目录（0600），
可配置固定密钥供测试复用。

签名按 [RFC 9421](https://www.rfc-editor.org/rfc/rfc9421.html) 与
[RFC 9530](https://www.rfc-editor.org/rfc/rfc9530.html) 实现，与账号云网关
（B 线 `app/gateway/signing.py`）逐条对齐：

- **固定算法集合**：`ed25519` / `ecdsa-p256-sha256` / `rsa-pss-sha512` /
  `rsa-v1_5-sha256`。本机只生成 Ed25519，其余算法只在验签侧接受。
- **必须覆盖的组件**：`@method`、`@target-uri`、`content-digest`、
  `x-flux-grant`、`x-flux-logical-request-id`；少一个云端就拒绝，避免把签名
  挪到别的路径、别的授权或别的请求号上重用。
- **正文摘要覆盖真实字节**：`Content-Digest` 是 `sha-256=:<base64>:`；签名与
  发送必须用同一份字节，"签完再序列化"会让摘要对不上。
- **签名参数**：`created` / `keyid` / `alg` / `expires` / `nonce` 全部参与签名，
  缩短有效期或换 nonce 必须重新签名。
- **公钥格式**：32 字节裸 Ed25519 公钥的 base64url（无填充），与 A 线注册的
  格式一致，不是 PEM / DER。
- **nonce 一次性**：每次出站（含重试）都必须换新 nonce，云端落库去重。

`sign_headers()` 是唯一的签名入口；`verify_headers()` 是本地对应实现，用于
自检与固定向量测试（云端以 B 的验签结果为准）。
"""

from __future__ import annotations

import base64
import json
import os
import secrets
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from http_message_signatures import (
    ContentDigest,
    HTTPMessageSigner,
    HTTPMessageVerifier,
    HTTPSignatureKeyResolver,
    InvalidSignature,
)
from http_message_signatures.algorithms import (
    ECDSA_P256_SHA256,
    ED25519,
    RSA_PSS_SHA512,
    RSA_V1_5_SHA256,
)
from http_message_signatures.structures import CaseInsensitiveDict

from flux.core.agent_runtime.platforms import secure_file
from flux.errors import ConfigurationError
from flux.logging import get_logger

logger = get_logger(__name__)

#: 客户端可声明的算法名 → 库里的算法实现。不在表里的一律拒绝。
ALGORITHMS: dict[str, Any] = {
    "ed25519": ED25519,
    "ecdsa-p256-sha256": ECDSA_P256_SHA256,
    "rsa-pss-sha512": RSA_PSS_SHA512,
    "rsa-v1_5-sha256": RSA_V1_5_SHA256,
}

#: 签名必须覆盖的组件。少任何一个云端都不放行。
REQUIRED_COMPONENTS: tuple[str, ...] = (
    "@method",
    "@target-uri",
    "content-digest",
    "x-flux-grant",
    "x-flux-logical-request-id",
)

#: 与签名无关但需要在业务层核对的头（同名常量给调用方引用）
GRANT_HEADER = "x-flux-grant"
LOGICAL_ID_HEADER = "x-flux-logical-request-id"

#: 签名有效期：文档建议短期签名 30 秒；云端按 60 秒窗口容忍时钟偏差
MAX_SIGNATURE_AGE_SEC = 30

#: 本机只生成 Ed25519 密钥（其它算法仅用于验签）
_LOCAL_ALGORITHM = "ed25519"
_SEED_BYTES = 32


class SignatureError(Exception):
    """签名校验失败。`code` 与云端错误码同义，`reason` 只进日志。"""

    def __init__(self, code: str, reason: str) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason


@dataclass(frozen=True, slots=True)
class DeviceKey:
    """一台设备的签名身份（私钥只在本对象里，repr 不暴露）。

    `secret` 是 32 字节 Ed25519 种子；`public_key()` 输出的 base64url 裸公钥
    就是注册给账号云的那份材料。
    """

    device_id: str
    key_id: str
    secret: bytes = None  # type: ignore[assignment]
    algorithm: str = _LOCAL_ALGORITHM

    def __post_init__(self) -> None:
        if not self.device_id or not self.key_id:
            raise ConfigurationError("设备签名需要设备标识与密钥版本")
        if not self.secret:
            raise ConfigurationError("设备签名缺少私钥材料")
        if len(bytes(self.secret)) != _SEED_BYTES:
            raise ConfigurationError("Ed25519 私钥必须是 32 字节种子")
        if self.algorithm != _LOCAL_ALGORITHM:
            raise ConfigurationError(f"本机只生成 Ed25519 设备密钥，收到 {self.algorithm!r}")

    def __repr__(self) -> str:
        return f"DeviceKey(device_id={self.device_id!r}, key_id={self.key_id!r})"

    def private_key(self) -> Ed25519PrivateKey:
        return Ed25519PrivateKey.from_private_bytes(bytes(self.secret))

    def public_key(self) -> str:
        """32 字节裸公钥的 base64url（无填充），与 A 线注册格式一致。"""
        raw = (
            self.private_key()
            .public_key()
            .public_bytes(
                encoding=serialization.Encoding.Raw,
                format=serialization.PublicFormat.Raw,
            )
        )
        return _b64url(raw)


@dataclass(frozen=True, slots=True)
class VerifiedSignature:
    """一次验签通过的事实（本地自检 / 固定向量测试用）。"""

    key_id: str
    algorithm: str
    nonce: str
    grant_ref: str
    logical_request_id: str
    created: datetime | None
    expires: datetime | None
    body: bytes


class NonceCache:
    """进程内 nonce 一次性占用。

    云端以数据库唯一约束为准（`gateway_nonces` 主键 `key_id + nonce`）；这里只服务
    本地自检与测试，`claim` 返回 False 表示这个 nonce 已经被用过。
    """

    def __init__(self) -> None:
        self._seen: dict[tuple[str, str], datetime] = {}

    def claim(self, key_id: str, nonce: str, expires_at: datetime) -> bool:
        now = datetime.now(timezone.utc)
        for key, expiry in list(self._seen.items()):
            if expiry <= now:
                del self._seen[key]
        if (key_id, nonce) in self._seen:
            return False
        self._seen[(key_id, nonce)] = expires_at
        return True


class _KeyResolver(HTTPSignatureKeyResolver):
    """按 key_id 取密钥；验签只需要公钥，签名用同一份映射里的私钥。"""

    def __init__(self, keys: dict[str, Any]) -> None:
        self._keys = keys

    def resolve_public_key(self, key_id: str):
        return self._keys.get(key_id)

    def resolve_private_key(self, key_id: str):
        key = self._keys.get(key_id)
        if key is None:
            raise InvalidSignature(f"未知的 key_id {key_id!r}")
        return key


class _Message:
    """给签名库用的最小 HTTP 消息形状（库会就地写入 Signature-Input / Signature）。"""

    def __init__(self, method: str, url: str, headers: list[tuple[str, str]]) -> None:
        self.method = method.upper()
        self.url = url
        self.headers = CaseInsensitiveDict()
        for name, value in headers:
            self.headers[name] = value

    def as_list(self) -> list[tuple[str, str]]:
        return [(name, str(value)) for name, value in self.headers.items()]


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _unb64url(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _public_key_object(value: Any) -> Any:
    """把 base64url 裸公钥或已是密钥对象的值统一成 cryptography 公钥。"""
    if not isinstance(value, str):
        return value
    raw = _unb64url(value.strip())
    if len(raw) != _SEED_BYTES:
        raise SignatureError("signature_invalid", "Ed25519 公钥必须是 32 字节")
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    return Ed25519PublicKey.from_public_bytes(raw)


def content_digest(body: bytes) -> str:
    """RFC 9530 的 `Content-Digest` 字段值（`sha-256=:<base64>:`）。"""
    return ContentDigest.create(bytes(body))


def json_body(payload: Any) -> bytes:
    """与 httpx 发送时一致的正文编码：签名必须覆盖真实发出的字节。"""
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def load_or_create(path: Path, *, device_id: str, key_id: str | None = None) -> DeviceKey:
    """读取本机设备密钥；不存在时生成一份并 0600 落盘。"""
    path = Path(path).expanduser()
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ConfigurationError(f"设备密钥文件损坏：{path}") from exc
        secret_hex = str(data.get("secret") or "")
        if not secret_hex:
            raise ConfigurationError(f"设备密钥文件缺少私钥：{path}")
        return DeviceKey(
            device_id=str(data.get("device_id") or device_id),
            key_id=str(data.get("key_id") or key_id or "k1"),
            secret=bytes.fromhex(secret_hex),
            algorithm=str(data.get("algorithm") or _LOCAL_ALGORITHM),
        )
    secret = os.urandom(_SEED_BYTES)
    key = DeviceKey(
        device_id=device_id,
        key_id=key_id or f"k{int(time.time())}",
        secret=secret,
    )
    payload = {
        "device_id": key.device_id,
        "key_id": key.key_id,
        "algorithm": key.algorithm,
        # 公钥可公开：注册给账号云的就是这一份 base64url 裸公钥
        "public_key": key.public_key(),
        "secret": secret.hex(),
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(payload), encoding="utf-8")
        if not secure_file(tmp):
            logger.warning("设备密钥文件无法收权：%s", tmp)
        os.replace(tmp, path)
    except OSError as exc:
        raise ConfigurationError(f"无法写入设备密钥文件：{path}") from exc
    return key


def sign_headers(
    key: DeviceKey,
    *,
    method: str,
    url: str,
    body: bytes | None = None,
    authorization_ref: str = "",
    logical_request_id: str = "",
    timestamp: int | None = None,
    nonce: str | None = None,
    expires_in: int = MAX_SIGNATURE_AGE_SEC,
) -> dict[str, str]:
    """生成一组 RFC 9421 签名头（唯一签名入口）。

    `url` 必须是**实际请求的绝对地址**：`@target-uri` 参与签名，换成别的 host
    或路径云端就会拒绝。`body` 必须是**实际发出的字节**，签名与发送共用同一份
    序列化结果。同一组输入（含固定 `timestamp` / `nonce`）生成完全相同的头；
    生产里每次出站都要换新 nonce，云端按 `key_id + nonce` 去重。
    """
    target = (url or "").strip()
    if not target.startswith(("http://", "https://")):
        raise ConfigurationError("@target-uri 必须是 http(s) 绝对地址")
    if expires_in <= 0 or expires_in > MAX_SIGNATURE_AGE_SEC:
        raise ConfigurationError(f"签名有效期必须在 1–{MAX_SIGNATURE_AGE_SEC} 秒之间")

    raw = bytes(body or b"")
    created = (
        datetime.fromtimestamp(int(timestamp), tz=timezone.utc)
        if timestamp is not None
        else datetime.now(timezone.utc).replace(microsecond=0)
    )
    expires = created + timedelta(seconds=expires_in)
    once = nonce or secrets.token_urlsafe(24)

    headers: list[tuple[str, str]] = [("Content-Digest", content_digest(raw))]
    if raw:
        headers.insert(0, ("Content-Type", "application/json"))
    headers += [(GRANT_HEADER, authorization_ref), (LOGICAL_ID_HEADER, logical_request_id)]

    message = _Message(method, target, headers)
    signer = HTTPMessageSigner(
        signature_algorithm=ALGORITHMS[key.algorithm],
        key_resolver=_KeyResolver({key.key_id: key.private_key()}),
    )
    signer.sign(
        message,
        key_id=key.key_id,
        created=created,
        expires=expires,
        nonce=once,
        include_alg=True,
        covered_component_ids=REQUIRED_COMPONENTS,
        append_if_signature_exists=True,
        use_existing_digest=True,
    )
    return dict(message.as_list())


def _header_value(headers: list[tuple[str, str]], name: str) -> str:
    lowered = name.lower()
    for key, value in headers:
        if key.lower() == lowered:
            return value
    return ""


def _signature_params(header_value: str) -> dict[str, str]:
    """从 `Signature-Input` 里粗略取出第一个标签的参数。

    真正的解析交给库；这里只为了在调用库之前就拒绝不支持的算法，避免把未知
    alg 送进验证器。
    """
    params: dict[str, str] = {}
    for part in header_value.split(";"):
        if "=" not in part:
            continue
        key, _, value = part.partition("=")
        key = key.strip().strip(",").strip()
        if key in {"sig1", "sig"}:
            continue
        params[key] = value.strip().strip('"')
    return params


def parse_signature_input(header_value: str) -> dict[str, str]:
    """调试 / 测试用：把 `Signature-Input` 解析成参数字典。"""
    return _signature_params(header_value)


def _parse_epoch(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromtimestamp(int(value), tz=timezone.utc)
    except (ValueError, OverflowError, OSError):
        raise SignatureError("signature_invalid", "签名时间参数不是整数") from None


def verify_headers(
    *,
    method: str,
    url: str,
    headers: list[tuple[str, str]] | dict[str, str],
    body: bytes = b"",
    resolve_key,
    nonces: NonceCache,
    now: datetime | None = None,
    max_age_sec: int = MAX_SIGNATURE_AGE_SEC,
) -> VerifiedSignature:
    """校验一次设备请求的签名与正文摘要（本地自检；云端以 B 为准）。

    顺序与云端一致：先看头是否齐全 → 再看算法白名单 → 再验签名与正文摘要
    （库会同时校验 `content-digest` 覆盖的字节）→ 最后占用 nonce。
    nonce 放最后，避免被伪造包刷掉真实请求的 nonce。
    """
    pairs = list(headers.items()) if isinstance(headers, dict) else list(headers)
    moment = now or datetime.now(timezone.utc)

    signature_input = _header_value(pairs, "signature-input")
    signature = _header_value(pairs, "signature")
    if not signature_input or not signature:
        raise SignatureError("signature_required", "缺少 Signature-Input / Signature")

    params = _signature_params(signature_input)
    algorithm_name = (params.get("alg") or "").strip().lower()
    if algorithm_name not in ALGORITHMS:
        raise SignatureError("signature_algorithm_unsupported", f"不支持的算法 {algorithm_name!r}")

    key_id = (params.get("keyid") or "").strip()
    if not key_id:
        raise SignatureError("signature_invalid", "签名缺少 keyid")

    created = _parse_epoch(params.get("created"))
    expires = _parse_epoch(params.get("expires"))
    if expires is not None and expires < moment - timedelta(seconds=max_age_sec):
        raise SignatureError("signature_expired", "签名已过期")
    if created is not None and created > moment + timedelta(seconds=max_age_sec):
        raise SignatureError("signature_invalid", "签名时间在未来")
    if created is not None and expires is not None and expires < created:
        raise SignatureError("signature_invalid", "签名有效期倒挂")

    nonce = (params.get("nonce") or "").strip()
    if not nonce:
        raise SignatureError("signature_invalid", "签名缺少 nonce")

    grant_ref = _header_value(pairs, GRANT_HEADER)
    logical_id = _header_value(pairs, LOGICAL_ID_HEADER)
    if not grant_ref or not logical_id:
        raise SignatureError("signature_invalid", "缺少授权引用或逻辑请求号")

    resolved = resolve_key(key_id)
    if resolved is None:
        raise SignatureError("signature_key_unknown", f"未知或已撤销的 key_id {key_id!r}")
    public_key = _public_key_object(resolved)

    verifier = HTTPMessageVerifier(
        signature_algorithm=ALGORITHMS[algorithm_name],
        key_resolver=_KeyResolver({key_id: public_key}),
    )
    message = _Message(method, url, pairs)
    try:
        results = verifier.verify(
            message,
            max_age=timedelta(seconds=max_age_sec),
            require_components=REQUIRED_COMPONENTS,
            body=bytes(body),
        )
    except InvalidSignature as exc:
        raise SignatureError("signature_invalid", str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - 库的其它异常同样按签名无效处理
        raise SignatureError("signature_invalid", f"{type(exc).__name__}: {exc}") from exc

    if not results:
        raise SignatureError("signature_invalid", "没有可验证的签名")
    if not any(name.strip('"') == "content-digest" for name in results[0].covered_components):
        raise SignatureError("signature_invalid", "签名未覆盖 content-digest")

    verified_nonce = results[0].nonce or nonce
    deadline = expires or (moment + timedelta(seconds=max_age_sec))
    if not nonces.claim(key_id, verified_nonce, deadline):
        raise SignatureError("signature_replayed", "nonce 已被使用")

    return VerifiedSignature(
        key_id=key_id,
        algorithm=algorithm_name,
        nonce=verified_nonce,
        grant_ref=grant_ref,
        logical_request_id=logical_id,
        created=created,
        expires=expires,
        body=bytes(body),
    )


__all__ = [
    "ALGORITHMS",
    "GRANT_HEADER",
    "LOGICAL_ID_HEADER",
    "MAX_SIGNATURE_AGE_SEC",
    "REQUIRED_COMPONENTS",
    "DeviceKey",
    "NonceCache",
    "SignatureError",
    "VerifiedSignature",
    "content_digest",
    "json_body",
    "load_or_create",
    "parse_signature_input",
    "sign_headers",
    "verify_headers",
]
