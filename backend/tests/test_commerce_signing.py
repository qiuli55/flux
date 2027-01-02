"""设备签名：RFC 9421 覆盖组件、RFC 9530 正文摘要、重放与篡改（C 线）。

与 B 线 `app/gateway/signing.py` 的测试对齐：固定向量、属性用例，外加一条
**跨实现互验**——C 造的头必须能过 B 的验签器，B 造的头也必须能过 C 的验签器，
这样"设备侧与网关侧各写一份实现"不会悄悄跑偏。

向量约定：

- 私钥是 32 字节 `0x01..0x20` 的 Ed25519 种子，任何语言都能复现同一把私钥；
- 公钥是 32 字节裸公钥的 base64url（无填充），与 A 线注册格式一致；
- 固定 `created` / `nonce` 时，同一组输入必须生成完全相同的签名头。
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from flux.core.commerce.device_keys import (
    ALGORITHMS,
    GRANT_HEADER,
    LOGICAL_ID_HEADER,
    MAX_SIGNATURE_AGE_SEC,
    REQUIRED_COMPONENTS,
    DeviceKey,
    NonceCache,
    SignatureError,
    content_digest,
    json_body,
    parse_signature_input,
    sign_headers,
    verify_headers,
)

#: 固定种子（32 字节 0x01..0x20），与 B 线测试同一把私钥
SEED = bytes(range(1, 33))
#: 固定请求目标与正文
VECTOR_URL = "https://api.flux.test/api/devices/dev_vector/commerce/runs/run_vector_01/inferences"
VECTOR_BODY = b'{"logical_request_id":"req_vector_01","step_index":1}'
VECTOR_GRANT = "grant_vector_01"
VECTOR_LOGICAL_ID = "req_vector_01"
VECTOR_NONCE = "nonce_vector_01"
#: 固定签名时刻（Unix 秒）
VECTOR_TS = 1766000000
#: 期望的 base64url 裸公钥（32 字节种子 0x01..0x20 的 Ed25519 公钥）
VECTOR_PUBLIC_KEY = "ebVWLo_mVPlAeLES6KmLp5AfhTrmlb7X4OORC60ElmQ"
#: 期望的 `Content-Digest`（RFC 9530，`sha-256=:<base64>:`）
VECTOR_DIGEST = "sha-256=:5FMBFThL1lUocdLCs/CJ2M0S8AKEbEs4ODvVKrStu9g=:"
#: 期望的签名（固定 created / expires / nonce 下逐字节稳定，B 线同向量同结果）
VECTOR_SIGNATURE = (
    "pyhms=:LqYY/7AwAU7KzogIp7M6Nncp4n7yMTNLT1Clwb/UkmzWcyTtxbPkP6uWHsiakxWrm+4o9a"
    "/iHlNvJdtYco6qCw==:"
)
VECTOR_SIGNATURE_INPUT = (
    'pyhms=("@method" "@target-uri" "content-digest" "x-flux-grant" '
    '"x-flux-logical-request-id");created=1766000000;keyid="key_vector";alg="ed25519";'
    'expires=1766000030;nonce="nonce_vector_01"'
)

BACKEND_ROOT = Path(__file__).resolve().parents[1]
#: B 线参考实现（存在时额外跑一条跨实现互验）
B_SIGNING = Path("E:/work/flux-cloud/app/gateway/signing.py")


def _key() -> DeviceKey:
    return DeviceKey(device_id="dev_vector", key_id="key_vector", secret=SEED)


def _vector_headers(**overrides) -> dict[str, str]:
    """固定 `created` / `nonce` 的向量头（字节稳定，用于跨语言比对）。"""
    kwargs = {
        "method": "POST",
        "url": VECTOR_URL,
        "body": VECTOR_BODY,
        "authorization_ref": VECTOR_GRANT,
        "logical_request_id": VECTOR_LOGICAL_ID,
        "timestamp": VECTOR_TS,
        "nonce": VECTOR_NONCE,
    }
    kwargs.update(overrides)
    return sign_headers(_key(), **kwargs)


def _live_headers(**overrides) -> dict[str, str]:
    """以**当前时刻**为锚点的向量头：签名库按真实时钟校验 created / expires。"""
    kwargs = {
        "method": "POST",
        "url": VECTOR_URL,
        "body": VECTOR_BODY,
        "authorization_ref": VECTOR_GRANT,
        "logical_request_id": VECTOR_LOGICAL_ID,
        "nonce": VECTOR_NONCE,
    }
    kwargs.update(overrides)
    return sign_headers(_key(), **kwargs)


def _created_of(headers: dict[str, str]) -> datetime:
    params = parse_signature_input(headers["Signature-Input"])
    return datetime.fromtimestamp(int(params["created"]), tz=timezone.utc)


def _verify(headers, *, body: bytes = VECTOR_BODY, url: str = VECTOR_URL, nonces=None):
    return verify_headers(
        method="POST",
        url=url,
        headers=headers,
        body=body,
        resolve_key=lambda _kid: _key().public_key(),
        nonces=nonces or NonceCache(),
    )


# ---------------------------------------------------------------- 固定向量


def test_content_digest_is_rfc9530_structured_field() -> None:
    """`Content-Digest` 必须是 RFC 9530 的 `sha-256=:<base64>:` 形式。"""
    value = content_digest(VECTOR_BODY)
    assert value == VECTOR_DIGEST
    raw = base64.b64decode(value[len("sha-256=:") : -1])
    assert raw == hashlib.sha256(VECTOR_BODY).digest()


def test_public_key_is_bare_base64url_ed25519() -> None:
    """公钥是 32 字节裸公钥的 base64url，不是 PEM / DER。"""
    public = _key().public_key()
    assert public == VECTOR_PUBLIC_KEY
    assert "BEGIN" not in public
    assert len(base64.urlsafe_b64decode(public + "=" * (-len(public) % 4))) == 32


def test_fixed_vector_is_stable_across_calls() -> None:
    """同一组固定输入两次生成完全相同的头。"""
    first = _vector_headers()
    second = _vector_headers()
    assert first == second
    assert first["Content-Digest"] == VECTOR_DIGEST
    assert first["Signature-Input"] == VECTOR_SIGNATURE_INPUT
    assert first["Signature"] == VECTOR_SIGNATURE


def test_fixed_vector_covers_required_components_and_params() -> None:
    """覆盖组件是固定集合，签名参数带 created / keyid / alg / expires / nonce。"""
    headers = _vector_headers()
    params = parse_signature_input(headers["Signature-Input"])
    assert params["keyid"] == "key_vector"
    assert params["alg"] == "ed25519"
    assert params["nonce"] == VECTOR_NONCE
    assert int(params["created"]) == VECTOR_TS
    assert int(params["expires"]) == VECTOR_TS + MAX_SIGNATURE_AGE_SEC
    for component in REQUIRED_COMPONENTS:
        assert f'"{component}"' in headers["Signature-Input"]


def test_fixed_vector_verifies() -> None:
    """固定向量必须能验通，并把授权引用与逻辑请求号解出来。"""
    headers = _live_headers()
    verified = _verify(headers)
    assert verified.key_id == "key_vector"
    assert verified.algorithm == "ed25519"
    assert verified.nonce == VECTOR_NONCE
    assert verified.grant_ref == VECTOR_GRANT
    assert verified.logical_request_id == VECTOR_LOGICAL_ID
    assert verified.body == VECTOR_BODY


def test_nonce_and_timestamp_default_to_fresh_values() -> None:
    """不传 nonce / timestamp 时每次出站都换新值（云端按 nonce 去重）。"""
    first = sign_headers(
        _key(),
        method="POST",
        url=VECTOR_URL,
        body=VECTOR_BODY,
        authorization_ref=VECTOR_GRANT,
        logical_request_id=VECTOR_LOGICAL_ID,
    )
    second = sign_headers(
        _key(),
        method="POST",
        url=VECTOR_URL,
        body=VECTOR_BODY,
        authorization_ref=VECTOR_GRANT,
        logical_request_id=VECTOR_LOGICAL_ID,
    )
    assert first["Signature-Input"] != second["Signature-Input"]
    assert first["Signature"] != second["Signature"]


# ---------------------------------------------------------------- 拒绝用例


def test_expired_signature_is_rejected() -> None:
    """签名过期：`now` 远晚于 `expires`。"""
    headers = _live_headers()
    with pytest.raises(SignatureError) as exc:
        verify_headers(
            method="POST",
            url=VECTOR_URL,
            headers=headers,
            body=VECTOR_BODY,
            resolve_key=lambda _kid: _key().public_key(),
            nonces=NonceCache(),
            now=_created_of(headers) + timedelta(minutes=10),
        )
    assert exc.value.code == "signature_expired"


def test_replayed_nonce_is_rejected() -> None:
    headers = _live_headers()
    nonces = NonceCache()
    _verify(headers, nonces=nonces)
    with pytest.raises(SignatureError) as exc:
        _verify(headers, nonces=nonces)
    assert exc.value.code == "signature_replayed"


def test_tampered_body_is_rejected() -> None:
    with pytest.raises(SignatureError) as exc:
        _verify(_live_headers(), body=VECTOR_BODY + b" ")
    assert exc.value.code == "signature_invalid"


def test_signature_bound_to_target_uri() -> None:
    """把签名挪到另一个路径上必须失败（`@target-uri` 参与签名）。"""
    with pytest.raises(SignatureError):
        _verify(_live_headers(), url=VECTOR_URL.replace("/inferences", "/close"))


def test_signature_bound_to_grant_reference() -> None:
    """换掉授权引用头必须失败（`x-flux-grant` 参与签名）。"""
    headers = {**_live_headers(), GRANT_HEADER: "grant_other"}
    with pytest.raises(SignatureError):
        _verify(headers)


def test_signature_bound_to_logical_request_id() -> None:
    headers = {**_live_headers(), LOGICAL_ID_HEADER: "req_other"}
    with pytest.raises(SignatureError):
        _verify(headers)


def test_unknown_key_id_is_rejected() -> None:
    other = DeviceKey(device_id="dev_vector", key_id="key_unknown", secret=SEED)
    headers = sign_headers(
        other,
        method="POST",
        url=VECTOR_URL,
        body=VECTOR_BODY,
        authorization_ref=VECTOR_GRANT,
        logical_request_id=VECTOR_LOGICAL_ID,
        nonce=VECTOR_NONCE,
    )
    with pytest.raises(SignatureError) as exc:
        verify_headers(
            method="POST",
            url=VECTOR_URL,
            headers=headers,
            body=VECTOR_BODY,
            resolve_key=lambda _kid: None,
            nonces=NonceCache(),
        )
    assert exc.value.code == "signature_key_unknown"


def test_unsupported_algorithm_is_rejected_before_verification() -> None:
    """不支持的算法在验签前就被拒，不会送进验证器。"""
    headers = _live_headers()
    headers["Signature-Input"] = headers["Signature-Input"].replace(
        'alg="ed25519"', 'alg="hmac-sha256"'
    )
    with pytest.raises(SignatureError) as exc:
        _verify(headers)
    assert exc.value.code == "signature_algorithm_unsupported"


def test_missing_signature_headers() -> None:
    with pytest.raises(SignatureError) as exc:
        verify_headers(
            method="POST",
            url=VECTOR_URL,
            headers={"Content-Type": "application/json"},
            body=VECTOR_BODY,
            resolve_key=lambda _kid: None,
            nonces=NonceCache(),
        )
    assert exc.value.code == "signature_required"


def test_missing_grant_or_logical_id_is_rejected() -> None:
    headers = {key: value for key, value in _live_headers().items() if key != GRANT_HEADER}
    with pytest.raises(SignatureError):
        _verify(headers)


def test_sign_headers_requires_absolute_target_uri() -> None:
    from flux.errors import ConfigurationError

    with pytest.raises(ConfigurationError):
        sign_headers(_key(), method="POST", url="/api/devices/dev_x/commerce/runs")


def test_sign_headers_rejects_overlong_validity() -> None:
    from flux.errors import ConfigurationError

    with pytest.raises(ConfigurationError):
        _vector_headers(expires_in=MAX_SIGNATURE_AGE_SEC + 1)


def test_ecdsa_p256_signature_verifies() -> None:
    """算法集合里的其它算法同样可验（设备侧只生成 Ed25519，网关侧要能验）。"""
    from cryptography.hazmat.primitives.asymmetric import ec

    assert set(ALGORITHMS) == {
        "ed25519",
        "ecdsa-p256-sha256",
        "rsa-pss-sha512",
        "rsa-v1_5-sha256",
    }
    key = ec.generate_private_key(ec.SECP256R1())
    # 用库直接造一份 ECDSA 头，确认我们的验签分支认得这个算法
    from http_message_signatures import HTTPMessageSigner
    from http_message_signatures.algorithms import ECDSA_P256_SHA256

    from flux.core.commerce.device_keys import _KeyResolver, _Message

    message = _Message(
        "POST",
        VECTOR_URL,
        [
            ("Content-Digest", content_digest(VECTOR_BODY)),
            (GRANT_HEADER, VECTOR_GRANT),
            (LOGICAL_ID_HEADER, VECTOR_LOGICAL_ID),
        ],
    )
    now = datetime.now(timezone.utc).replace(microsecond=0)
    HTTPMessageSigner(
        signature_algorithm=ECDSA_P256_SHA256,
        key_resolver=_KeyResolver({"key_p256": key}),
    ).sign(
        message,
        key_id="key_p256",
        created=now,
        expires=now + timedelta(seconds=30),
        nonce="nonce_p256",
        include_alg=True,
        covered_component_ids=REQUIRED_COMPONENTS,
        append_if_signature_exists=True,
        use_existing_digest=True,
    )
    verified = verify_headers(
        method="POST",
        url=VECTOR_URL,
        headers=dict(message.as_list()),
        body=VECTOR_BODY,
        resolve_key=lambda _kid: key.public_key(),
        nonces=NonceCache(),
    )
    assert verified.algorithm == "ecdsa-p256-sha256"


# ---------------------------------------------------------------- 跨实现互验


def _load_b_signing():
    if not B_SIGNING.is_file():  # pragma: no cover - 只在有 B 线仓库的机器上跑
        pytest.skip("B 线参考实现不在本机")
    spec = importlib.util.spec_from_file_location("b_gateway_signing", B_SIGNING)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_c_headers_verify_with_b_gateway_implementation() -> None:
    """C 造的头必须能过 B 的验签器（跨实现互验）。"""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    b_signing = _load_b_signing()
    headers = _live_headers()

    class _MemNonces:
        def __init__(self) -> None:
            self.seen: set[tuple[str, str]] = set()

        def claim(self, key_id: str, nonce: str, expires_at) -> bool:
            if (key_id, nonce) in self.seen:
                return False
            self.seen.add((key_id, nonce))
            return True

    verified = b_signing.verify_request(
        method="POST",
        url=VECTOR_URL,
        headers=list(headers.items()),
        body=VECTOR_BODY,
        resolve_key=lambda _kid: Ed25519PrivateKey.from_private_bytes(SEED).public_key(),
        nonces=_MemNonces(),
    )
    assert verified.grant_ref == VECTOR_GRANT
    assert verified.logical_request_id == VECTOR_LOGICAL_ID
    assert verified.algorithm == "ed25519"


def test_b_headers_verify_with_c_implementation() -> None:
    """B 造的头必须能过 C 的验签器；同一组输入两边逐字节一致。"""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    b_signing = _load_b_signing()
    private = Ed25519PrivateKey.from_private_bytes(SEED)
    created = datetime.now(timezone.utc).replace(microsecond=0)
    b_headers = dict(
        b_signing.build_headers(
            method="POST",
            url=VECTOR_URL,
            body=VECTOR_BODY,
            grant_ref=VECTOR_GRANT,
            logical_request_id=VECTOR_LOGICAL_ID,
            key_id="key_vector",
            private_key=private,
            created=created,
            expires=created + timedelta(seconds=MAX_SIGNATURE_AGE_SEC),
            nonce=VECTOR_NONCE,
        )
    )
    ours = _live_headers(timestamp=int(created.timestamp()))
    assert b_headers["Content-Digest"] == ours["Content-Digest"]
    assert b_headers["Signature-Input"] == ours["Signature-Input"]
    assert b_headers["Signature"] == ours["Signature"]

    verified = _verify(b_headers)
    assert verified.grant_ref == VECTOR_GRANT


def test_adapter_body_matches_signed_bytes() -> None:
    """适配器的正文编码与签名共用同一份字节（`json_body` 是唯一序列化）。"""
    payload = {"logical_request_id": "req_demo_01", "input": {"current_user": "中文"}}
    body = json_body(payload)
    headers = sign_headers(
        _key(),
        method="POST",
        url=VECTOR_URL,
        body=body,
        authorization_ref=VECTOR_GRANT,
        logical_request_id="req_demo_01",
    )
    verified = verify_headers(
        method="POST",
        url=VECTOR_URL,
        headers=headers,
        body=body,
        resolve_key=lambda _kid: _key().public_key(),
        nonces=NonceCache(),
    )
    assert verified.body == body
    # 重新序列化（默认 separators）会改变字节，摘要必须对不上
    reserialized = __import__("json").dumps(payload, ensure_ascii=False).encode()
    with pytest.raises(SignatureError):
        verify_headers(
            method="POST",
            url=VECTOR_URL,
            headers=headers,
            body=reserialized,
            resolve_key=lambda _kid: _key().public_key(),
            nonces=NonceCache(),
        )
