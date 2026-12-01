"""OAuth 授权 nonce（state）的基础件：生成、哈希、Cookie 读写与校验。

背景：flux-cloud#1 安全审查 P1 指出，OAuth state 没有绑定发起授权的浏览器——攻击者
可以把自己的回调链接塞给受害者，从而完成登录 CSRF。这里提供最小的一套纯函数，让后续
回调流程能把 state 落到一个只有发起浏览器才持有的 Cookie 上。

约定：

- **Cookie 名按连接器分开**：github 与 mcp 各自一个 Cookie，避免并行授权互相覆盖；
- **Path 取回调 URL 的目录部分**：例如生产回调
  `https://flux.qiuli55.top/api/connectors/github/oauth/callback` 对应
  `Path=/api/connectors/github/oauth/`，既不会发给全站，也能在同一连接器的回调上读到。
  推导结果只允许是具体的多级目录：回调路径至少要有两段，结果若为 `/` 或 `//` 一律抛
  ValueError（单层回调如 `/callback` 无法安全限定 Cookie 的作用范围）；
- **Path 只接受安全字符**：`[A-Za-z0-9._~/-]`。非 ASCII、任何百分号编码（含
  `%2e%2e`、`%0d%0a`）、引号、反斜线、空段（含开头 `//`）、`.` / `..` 段，以及带
  userinfo 的地址全部拒绝；回调地址只接受 https、无 query / fragment，并且有长度上限
  `REDIRECT_URI_MAX_LENGTH`；
- **Max-Age 用账号云返回的 `expires_in`**：与授权会话的寿命对齐，而不是随手拍一个值；
  函数默认 `MAX_AGE_DEFAULT = 600`，与 state 的有效期一致；
- **服务端只存 nonce 的 sha256**：`nonce_hash` 对 43 个字符的 ASCII nonce 字符串做
  sha256（取小写 hex），不是对原始 32 字节做哈希；即使会话存储泄露，也无法反推出可用
  的 nonce；
- **Cookie 默认带 `Secure`**：`build_set_cookie` / `build_clear_cookie` 默认写入
  `Secure`，只有显式传入 `secure=False` 才省略（不读取环境变量或配置）；
- **回调处理完后清 Cookie**：nonce 是一次性的。Cookie 由 flux-cloud 读取、核对并清除，
  成功、失败或取消都要清；A 端（本模块所在侧）不读这个 cookie。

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

#: 授权 nonce Cookie 的默认有效期（秒），与 state 的有效期一致。
MAX_AGE_DEFAULT = 600

#: 回调地址允许的最大长度；超过直接拒绝。
REDIRECT_URI_MAX_LENGTH = 2048

#: 当前支持的连接器。大小写必须完全一致。
SUPPORTED_PROVIDERS = ("github", "mcp")

_NONCE_RE = re.compile(r"[A-Za-z0-9_-]{43}")
_NONCE_HASH_RE = re.compile(r"[0-9a-f]{64}")

#: 回调路径允许的字符集；不包含 `%`、引号、反斜线、空白与 `;` / `,`。
_PATH_RE = re.compile(r"[A-Za-z0-9._~/-]+")


def new_nonce() -> str:
    """生成一个新的 nonce：32 字节随机数，base64url 无填充，43 个字符。"""
    raw = secrets.token_bytes(NONCE_BYTES)
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _decode_nonce(value: str) -> bytes | None:
    """把形如 nonce 的字符串按 base64url 解码；解码失败返回 None。"""
    try:
        return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except ValueError:
        return None


def is_valid_nonce(value: object) -> bool:
    """判断 `value` 是否是格式合法的 nonce；非字符串一律返回 False。

    除了长度与字符集，还要求是 base64url 的规范编码（末位多余比特必须为 0），
    避免同一串 32 字节随机数出现多个可接受的文本形式。
    """
    if not isinstance(value, str):
        return False
    if _NONCE_RE.fullmatch(value) is None:
        return False
    raw = _decode_nonce(value)
    if raw is None or len(raw) != NONCE_BYTES:
        return False
    canonical = base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")
    return canonical == value


def is_valid_nonce_hash(value: object) -> bool:
    """判断 `value` 是否是格式合法的 nonce 哈希（64 位小写 hex）。"""
    if not isinstance(value, str):
        return False
    return _NONCE_HASH_RE.fullmatch(value) is not None


def nonce_hash(nonce: str) -> str:
    """对 43 个字符的 ASCII nonce 字符串做 sha256，返回 64 位小写 hex。

    哈希的是 nonce 的文本形式，不是原始 32 字节；nonce 非法时抛 ValueError。
    """
    if not is_valid_nonce(nonce):
        raise ValueError("nonce 格式不合法")
    return hashlib.sha256(nonce.encode("ascii")).hexdigest()


def cookie_name(provider: str) -> str:
    """返回连接器对应的 Cookie 名；未知连接器（含大小写不同、非 str）抛 ValueError。"""
    if not isinstance(provider, str) or provider not in SUPPORTED_PROVIDERS:
        raise ValueError(f"不支持的连接器：{provider!r}")
    return f"{COOKIE_NAME_PREFIX}{provider}"


def cookie_path_from_redirect_uri(redirect_uri: str) -> str:
    """从回调 URL 推导 Cookie 的 Path（回调路径的目录部分，含末尾 `/`）。

    只接受 https、无 query / fragment、无 userinfo 的回调地址，且地址本身必须是
    ASCII 并不超过 `REDIRECT_URI_MAX_LENGTH`。路径必须至少两段（例如 `/callback`
    这种单层回调会被拒绝），目录部分只允许 `[A-Za-z0-9._~/-]`：百分号编码、引号、
    反斜线、空段（含开头 `//`）、`.` / `..` 段都不会被接受。推导结果为 `/` 或 `//`
    时同样抛 ValueError。任何可疑或无法解析的输入一律抛 ValueError，避免把宽泛或
    畸形的 Path 写进 Cookie。
    """
    if not isinstance(redirect_uri, str) or not redirect_uri:
        raise ValueError("回调地址必须是非空字符串")
    if len(redirect_uri) > REDIRECT_URI_MAX_LENGTH:
        raise ValueError(f"回调地址不能超过 {REDIRECT_URI_MAX_LENGTH} 个字符")
    # urlsplit 会静默剥离制表符/换行，所以在解析前先拒绝原始串里的空白与控制字符。
    if any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in redirect_uri):
        raise ValueError("回调地址不能包含空白或控制字符")
    if not redirect_uri.isascii():
        raise ValueError("回调地址不能包含非 ASCII 字符")

    try:
        parts = urlsplit(redirect_uri)
    except (TypeError, ValueError) as exc:
        raise ValueError("回调地址无法解析") from exc

    if parts.scheme != "https":
        raise ValueError("回调地址必须使用 https")
    if "@" in parts.netloc:
        raise ValueError("回调地址不能包含 userinfo")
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
    if _PATH_RE.fullmatch(path) is None:
        raise ValueError("回调路径包含不允许的字符")

    segments = path.split("/")[1:]
    if len(segments) < 2:
        raise ValueError("回调路径至少需要两级，单层回调无法安全限定 Cookie 范围")
    for segment in segments:
        if not segment:
            raise ValueError("回调路径不能包含空段")
        if segment in {".", ".."}:
            raise ValueError("回调路径不能包含 . 或 .. 段")

    directory = "/" + "/".join(segments[:-1])
    if directory in {"", "/", "//"}:
        raise ValueError("无法从回调地址推导出有效的 Cookie Path")
    return f"{directory}/"


def _validate_max_age(max_age: object) -> int:
    if isinstance(max_age, bool) or not isinstance(max_age, int):
        raise ValueError("max_age 必须是整数")
    if not MAX_AGE_MIN <= max_age <= MAX_AGE_MAX:
        raise ValueError(f"max_age 必须在 {MAX_AGE_MIN}–{MAX_AGE_MAX} 秒之间")
    return max_age


def _validate_secure(secure: object) -> bool:
    if not isinstance(secure, bool):
        raise ValueError("secure 必须是布尔值")
    return secure


def _cookie_attributes(provider: str, redirect_uri: str) -> tuple[str, str]:
    name = cookie_name(provider)
    path = cookie_path_from_redirect_uri(redirect_uri)
    return name, path


def build_set_cookie(
    provider: str,
    nonce: str,
    redirect_uri: str,
    max_age: int = MAX_AGE_DEFAULT,
    *,
    secure: bool = True,
) -> str:
    """构造写入授权 nonce 的 Set-Cookie 值；不包含 Domain。

    `max_age` 应传入 B 端（账号云）返回的 `expires_in`；默认 600 秒与 state 的
    有效期一致。`secure` 默认 True，只有显式传入 False 才省略 `Secure` 属性。
    """
    want_secure = _validate_secure(secure)
    if not is_valid_nonce(nonce):
        raise ValueError("nonce 格式不合法")
    age = _validate_max_age(max_age)
    name, path = _cookie_attributes(provider, redirect_uri)
    secure_attr = "; Secure" if want_secure else ""
    return f"{name}={nonce}; Max-Age={age}; Path={path}; HttpOnly{secure_attr}; SameSite=Lax"


def build_clear_cookie(provider: str, redirect_uri: str, *, secure: bool = True) -> str:
    """构造清除授权 nonce 的 Set-Cookie 值；属性与设置头保持一致。

    `secure` 默认为 True，只有显式传入 False 才省略 `Secure`，以便设置头与清除头
    的属性集合始终一致。
    """
    want_secure = _validate_secure(secure)
    name, path = _cookie_attributes(provider, redirect_uri)
    secure_attr = "; Secure" if want_secure else ""
    return f"{name}=; Max-Age=0; Path={path}; HttpOnly{secure_attr}; SameSite=Lax"


def read_nonce(cookies: Mapping[str, str], provider: str) -> str | None:
    """从 Cookie 中读取并校验 nonce；缺失或格式非法返回 None（不回显原值）。

    `cookies` 必须是 `Mapping`（例如 `dict`），否则抛 TypeError。
    """
    if not isinstance(cookies, Mapping):
        raise TypeError(f"cookies 必须是 Mapping，实际为 {type(cookies).__name__}")
    name = cookie_name(provider)
    value = cookies.get(name)
    if not is_valid_nonce(value):
        return None
    return value


def constant_time_equals(a: str, b: str) -> bool:
    """以恒定时间比较两个字符串；非 str 返回 False。

    任一侧含无法按 UTF-8 编码的孤立代理字符（如 `"\\ud800"`）时也返回 False，
    不抛 UnicodeEncodeError。
    """
    if not isinstance(a, str) or not isinstance(b, str):
        return False
    try:
        a_bytes = a.encode("utf-8")
        b_bytes = b.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return hmac.compare_digest(a_bytes, b_bytes)


def verify_nonce(nonce: str, expected_hash: str) -> bool:
    """校验 nonce 是否匹配预期哈希；任一格式非法都返回 False。"""
    if not is_valid_nonce(nonce) or not is_valid_nonce_hash(expected_hash):
        return False
    return constant_time_equals(nonce_hash(nonce), expected_hash)


__all__ = [
    "COOKIE_NAME_PREFIX",
    "MAX_AGE_DEFAULT",
    "MAX_AGE_MAX",
    "MAX_AGE_MIN",
    "NONCE_BYTES",
    "NONCE_LENGTH",
    "REDIRECT_URI_MAX_LENGTH",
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
