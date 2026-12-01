"""OAuth 授权 nonce（state）的基础件：生成、哈希、Cookie 读写与校验。

背景：flux-cloud#1 安全审查 P1 指出，OAuth state 没有绑定发起授权的浏览器——攻击者
可以把自己的回调链接塞给受害者，从而完成登录 CSRF。这里提供最小的一套纯函数，让后续
回调流程能把 state 落到一个只有发起浏览器才持有的 Cookie 上。

约定：

- **Cookie 名按连接器分开**：github 与 mcp 各自一个 Cookie，避免并行授权互相覆盖；
- **Path 取回调 URL 的目录部分**：例如回调 `/api/v1/github/oauth/callback` 对应
  `Path=/api/v1/github/oauth/`，既不会发给全站，也能在同一连接器的回调上读到；
- **Max-Age 用账号云返回的 `expires_in`**：与授权会话的寿命对齐，而不是随手拍一个值；
- **服务端只存 nonce 的 sha256**：即使会话存储泄露，也无法反推出可用的 nonce；
- **回调处理完后清 Cookie**：nonce 是一次性的，校验通过或失败都应当立即删除。

这里只是基础件，没有接任何路由或调用点；调用点等 #54/#55 解冻合入后再接。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
from collections.abc import Mapping
from urllib.parse import urlsplit

#: nonce 的随机字节数。32 字节 base64url 无填充后恰好 43 个字符。
NONCE_BYTES = 32

#: nonce 的字符长度（32 字节按 base64url 编码、去掉 `=` 填充后的长度）。
NONCE_LENGTH = 43

#: Cookie 名前缀，完整名称再拼上连接器名。
COOKIE_NAME_PREFIX = "flux_oauth_nonce_"

#: 授权 nonce Cookie 的最短有效期（秒）。
MAX_AGE_MIN = 1

#: 授权 nonce Cookie 的最长有效期（秒）。
MAX_AGE_MAX = 3600

#: 当前支持的连接器。大小写必须完全一致。
SUPPORTED_PROVIDERS = ("github", "mcp")

_NONCE_RE = re.compile(r"[A-Za-z0-9_-]{43}")
_NONCE_HASH_RE = re.compile(r"[0-9a-f]{64}")

#: 回调路径中不允许出现的字符（分号、逗号会破坏 Cookie 属性，空白与控制字符同理）。
_PATH_FORBIDDEN_CHARS = frozenset({";", ","})


def new_nonce() -> str:
    """生成一个新的 nonce：32 字节随机数，base64url 无填充，43 个字符。"""
    raw = secrets.token_bytes(NONCE_BYTES)
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def is_valid_nonce(value: object) -> bool:
    """判断 `value` 是否是格式合法的 nonce；非字符串一律返回 False。"""
    if not isinstance(value, str):
        return False
    return _NONCE_RE.fullmatch(value) is not None


def is_valid_nonce_hash(value: object) -> bool:
    """判断 `value` 是否是格式合法的 nonce 哈希（64 位小写 hex）。"""
    if not isinstance(value, str):
        return False
    return _NONCE_HASH_RE.fullmatch(value) is not None


def nonce_hash(nonce: str) -> str:
    """计算 nonce 的 sha256，返回 64 位小写 hex；nonce 非法时抛 ValueError。"""
    if not is_valid_nonce(nonce):
        raise ValueError("nonce 格式不合法")
    return hashlib.sha256(nonce.encode("utf-8")).hexdigest()


def cookie_name(provider: str) -> str:
    """返回连接器对应的 Cookie 名；未知连接器（含大小写不同、非 str）抛 ValueError。"""
    if not isinstance(provider, str) or provider not in SUPPORTED_PROVIDERS:
        raise ValueError(f"不支持的连接器：{provider!r}")
    return f"{COOKIE_NAME_PREFIX}{provider}"


def _has_forbidden_path_char(path: str) -> bool:
    for ch in path:
        if ch in _PATH_FORBIDDEN_CHARS or ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F:
            return True
    return False


def cookie_path_from_redirect_uri(redirect_uri: str) -> str:
    """从回调 URL 推导 Cookie 的 Path（回调路径的目录部分，含末尾 `/`）。

    只接受 https、无 query / fragment、且至少包含一级文件名的回调地址。任何可疑或
    无法解析的输入一律抛 ValueError，避免把宽泛或畸形的 Path 写进 Cookie。
    """
    if not isinstance(redirect_uri, str) or not redirect_uri:
        raise ValueError("回调地址必须是非空字符串")
    # urlsplit 会静默剥离制表符/换行，所以在解析前先拒绝原始串里的空白与控制字符。
    if any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in redirect_uri):
        raise ValueError("回调地址不能包含空白或控制字符")

    try:
        parts = urlsplit(redirect_uri)
    except (TypeError, ValueError) as exc:
        raise ValueError("回调地址无法解析") from exc

    if parts.scheme != "https":
        raise ValueError("回调地址必须使用 https")
    if not parts.hostname:
        raise ValueError("回调地址缺少主机名")
    if parts.query or parts.fragment:
        raise ValueError("回调地址不能带 query 或 fragment")

    path = parts.path
    if path in {"", "/"}:
        raise ValueError("回调地址缺少路径")
    if not path.startswith("/"):
        raise ValueError("回调路径必须以 / 开头")
    if path.endswith("/"):
        raise ValueError("回调路径缺少文件名")
    if _has_forbidden_path_char(path):
        raise ValueError("回调路径包含不允许的字符")
    if ".." in path.split("/"):
        raise ValueError("回调路径不能包含 .. 段")

    directory = path.rsplit("/", 1)[0]
    return f"{directory}/"


def _validate_max_age(max_age: object) -> int:
    if isinstance(max_age, bool) or not isinstance(max_age, int):
        raise ValueError("max_age 必须是整数")
    if not MAX_AGE_MIN <= max_age <= MAX_AGE_MAX:
        raise ValueError(f"max_age 必须在 {MAX_AGE_MIN}–{MAX_AGE_MAX} 秒之间")
    return max_age


def _cookie_attributes(provider: str, redirect_uri: str) -> tuple[str, str]:
    name = cookie_name(provider)
    path = cookie_path_from_redirect_uri(redirect_uri)
    return name, path


def build_set_cookie(provider: str, nonce: str, redirect_uri: str, max_age: int) -> str:
    """构造写入授权 nonce 的 Set-Cookie 值；不包含 Domain。"""
    if not is_valid_nonce(nonce):
        raise ValueError("nonce 格式不合法")
    age = _validate_max_age(max_age)
    name, path = _cookie_attributes(provider, redirect_uri)
    return f"{name}={nonce}; Max-Age={age}; Path={path}; HttpOnly; Secure; SameSite=Lax"


def build_clear_cookie(provider: str, redirect_uri: str) -> str:
    """构造清除授权 nonce 的 Set-Cookie 值；属性与设置头保持一致。"""
    name, path = _cookie_attributes(provider, redirect_uri)
    return f"{name}=; Max-Age=0; Path={path}; HttpOnly; Secure; SameSite=Lax"


def read_nonce(cookies: Mapping[str, str], provider: str) -> str | None:
    """从 Cookie 中读取并校验 nonce；缺失或格式非法返回 None（不回显原值）。"""
    name = cookie_name(provider)
    value = cookies.get(name)
    if not is_valid_nonce(value):
        return None
    return value


def constant_time_equals(a: str, b: str) -> bool:
    """以恒定时间比较两个字符串；非 str 返回 False。"""
    if not isinstance(a, str) or not isinstance(b, str):
        return False
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def verify_nonce(nonce: str, expected_hash: str) -> bool:
    """校验 nonce 是否匹配预期哈希；任一格式非法都返回 False。"""
    if not is_valid_nonce(nonce) or not is_valid_nonce_hash(expected_hash):
        return False
    return constant_time_equals(nonce_hash(nonce), expected_hash)


__all__ = [
    "COOKIE_NAME_PREFIX",
    "MAX_AGE_MAX",
    "MAX_AGE_MIN",
    "NONCE_BYTES",
    "NONCE_LENGTH",
    "SUPPORTED_PROVIDERS",
    "build_clear_cookie",
    "build_set_cookie",
    "constant_time_equals",
    "cookie_name",
    "cookie_path_from_redirect_uri",
    "is_valid_nonce",
    "is_valid_nonce_hash",
    "new_nonce",
    "nonce_hash",
    "read_nonce",
    "verify_nonce",
]
