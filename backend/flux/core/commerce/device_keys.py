"""本机设备密钥与签名请求头（内置模型实施单 §6.2）。

设备私钥只用于给**本机适配器发出的请求**签名，绝不进入 `ModelChannel`、任务投影、
日志或任何会序列化给 worker 的对象。密钥落盘在 Flux 私有目录（0600），
可配置固定密钥供测试复用。

签名头按 RFC 9421 的思路裁剪到本仓库能独立验证的范围：

- `X-Flux-Device-Id`：设备标识；
- `X-Flux-Key-Id`：密钥版本；
- `X-Flux-Timestamp`：Unix 秒，云端按窗口拒绝过期请求；
- `X-Flux-Nonce`：一次性随机数，云端按（密钥版本, nonce）去重；
- `X-Flux-Signature`：把下列字段按换行拼接后取 `HMAC-SHA256(secret, ...)` 的十六进制：
  `method` / `uri` / `digest` / `authorization_ref` / `logical_request_id` /
  `timestamp` / `nonce`。

这是一条**可替换的签名实现**：A/B 定稿 RFC 9421 的 `Signature-Input` 之后，
只需替换 `sign_headers` 的编码方式，调用方不变。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from flux.core.agent_runtime.platforms import secure_file
from flux.errors import ConfigurationError
from flux.logging import get_logger

logger = get_logger(__name__)

_KEY_BYTES = 32
_SIG_LABEL = b"flux-device-sig-v1"


@dataclass(frozen=True, slots=True)
class DeviceKey:
    """一台设备的签名身份（私钥只在本对象里，repr 不暴露）。"""

    device_id: str
    key_id: str
    secret: bytes = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if not self.device_id or not self.key_id:
            raise ConfigurationError("设备签名需要设备标识与密钥版本")
        if not self.secret:
            raise ConfigurationError("设备签名缺少私钥材料")

    def __repr__(self) -> str:
        return f"DeviceKey(device_id={self.device_id!r}, key_id={self.key_id!r})"


def _derive_key(material: str) -> bytes:
    return hmac.new(material.encode("utf-8"), _SIG_LABEL, hashlib.sha256).digest()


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
        )
    secret = os.urandom(_KEY_BYTES)
    payload = {
        "device_id": device_id,
        "key_id": key_id or f"k{int(time.time())}",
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
    return DeviceKey(device_id=payload["device_id"], key_id=payload["key_id"], secret=secret)


def body_digest(body: bytes | None) -> str:
    """正文摘要（RFC 9530 的 `sha-256` 风格，输出 `sha-256=:base64:` 语义的十六进制）。"""
    if body is None:
        return hashlib.sha256(b"").hexdigest()
    return hashlib.sha256(body).hexdigest()


def sign_headers(
    key: DeviceKey,
    *,
    method: str,
    uri: str,
    body: bytes | None = None,
    authorization_ref: str = "",
    logical_request_id: str = "",
    timestamp: int | None = None,
    nonce: str | None = None,
) -> dict[str, str]:
    """生成一组签名头；同一请求的重试必须换新 nonce（云端按 nonce 去重）。"""
    stamp = str(timestamp if timestamp is not None else int(time.time()))
    once = nonce or secrets.token_hex(16)
    digest = body_digest(body)
    canonical = "\n".join(
        [
            method.upper(),
            uri,
            digest,
            authorization_ref,
            logical_request_id,
            stamp,
            once,
        ]
    )
    signature = hmac.new(key.secret, canonical.encode("utf-8"), hashlib.sha256).hexdigest()
    return {
        "X-Flux-Device-Id": key.device_id,
        "X-Flux-Key-Id": key.key_id,
        "X-Flux-Timestamp": stamp,
        "X-Flux-Nonce": once,
        "X-Flux-Content-Digest": digest,
        "X-Flux-Signature": signature,
    }


def json_body(payload: Any) -> bytes:
    """与 httpx 发送时一致的正文编码：签名必须覆盖真实发出的字节。"""
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


__all__ = ["DeviceKey", "body_digest", "json_body", "load_or_create", "sign_headers"]
