"""`flux.cloud.oauth_nonce` 的单元测试：只测纯函数，不依赖 fixture、不联网。"""

from __future__ import annotations

import ast
import base64
import hashlib
from pathlib import Path

import pytest

from flux.cloud import oauth_nonce
from flux.cloud.oauth_nonce import (
    COOKIE_NAME_PREFIX,
    MAX_AGE_DEFAULT,
    MAX_AGE_MAX,
    MAX_AGE_MIN,
    NONCE_LENGTH,
    REDIRECT_URI_MAX_LENGTH,
    SUPPORTED_PROVIDERS,
    build_clear_cookie,
    build_set_cookie,
    constant_time_equals,
    cookie_name,
    cookie_path_from_redirect_uri,
    is_valid_nonce,
    is_valid_nonce_hash,
    new_nonce,
    nonce_hash,
    read_nonce,
    verify_nonce,
)

#: base64url 字母表（无填充）。
BASE64URL_ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"

#: 固定哈希向量：字节 0x00..0x1f 的 base64url 无填充编码。
VECTOR_NONCE = "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8"

#: 上面 nonce 的 sha256（由 Python 实际计算得出，作为与账号云对齐的向量）。
VECTOR_HASH = "ea866a757e4c38babfa8127cbe9a409d3e1f93a00ff1488ff735fcf917afffd0"

#: 另一个固定向量：43 个 `A`。
VECTOR_A_NONCE = "A" * 43

#: 上面 nonce 的 sha256（同样由 Python 实际计算得出）。
VECTOR_A_HASH = "0f007385b6f9d4b7eeb2748605afe1a984a0a3bfa3f014d09e2a784ce9e5cd1a"

#: 生产环境的回调地址。
GITHUB_CALLBACK = "https://flux.qiuli55.top/api/connectors/github/oauth/callback"
MCP_CALLBACK = "https://flux.qiuli55.top/api/connectors/mcp/oauth/callback"

GITHUB_PATH = "/api/connectors/github/oauth/"
MCP_PATH = "/api/connectors/mcp/oauth/"


# --------------------------------------------------------------------------- nonce


def test_vector_nonce_matches_expected_bytes() -> None:
    expected = base64.urlsafe_b64encode(bytes(range(32))).rstrip(b"=").decode()
    assert expected == VECTOR_NONCE


def test_new_nonce_shape_and_charset() -> None:
    nonce = new_nonce()
    assert isinstance(nonce, str)
    assert len(nonce) == NONCE_LENGTH == 43
    assert is_valid_nonce(nonce)
    # 字符集只允许 base64url 的字母表。
    assert set(nonce) <= set(BASE64URL_ALPHABET)


def test_new_nonce_decodes_to_32_bytes() -> None:
    nonce = new_nonce()
    padding = "=" * (-len(nonce) % 4)
    assert len(base64.urlsafe_b64decode(nonce + padding)) == 32


def test_new_nonce_is_unique() -> None:
    values = {new_nonce() for _ in range(200)}
    assert len(values) == 200


# --------------------------------------------------------------------------- 哈希向量


def test_nonce_hash_vectors() -> None:
    assert nonce_hash(VECTOR_NONCE) == VECTOR_HASH
    assert nonce_hash(VECTOR_A_NONCE) == VECTOR_A_HASH
    assert len(VECTOR_HASH) == 64
    assert len(VECTOR_A_HASH) == 64


def test_nonce_hash_matches_hashlib() -> None:
    nonce = new_nonce()
    assert nonce_hash(nonce) == hashlib.sha256(nonce.encode("utf-8")).hexdigest()
    assert is_valid_nonce_hash(nonce_hash(nonce))


# --------------------------------------------------------------------------- 非法 nonce


@pytest.mark.parametrize(
    "value",
    [
        "A" * 42,
        "A" * 44,
        "A" * 21 + "+" + "A" * 21,
        "A" * 21 + "/" + "A" * 21,
        "A" * 21 + "=" + "A" * 21,
        "A" * 21 + " " + "A" * 21,
        "A" * 42 + "\n",
        "A" * 42 + "\r\n",
    ],
)
def test_invalid_nonce_rejected(value: str) -> None:
    assert not is_valid_nonce(value)
    with pytest.raises(ValueError):
        nonce_hash(value)


# 长度与字符集都合法，但末位多余比特不为 0（再编码与原文不一致）的非规范编码。
NON_CANONICAL_NONCES = [
    "A" * 42 + "B",
    "A" * 42 + "C",
    "A" * 42 + "D",
    VECTOR_NONCE[:-1] + "9",
]


@pytest.mark.parametrize("value", NON_CANONICAL_NONCES)
def test_non_canonical_nonce_rejected(value: str) -> None:
    assert len(value) == NONCE_LENGTH
    assert set(value) <= set(BASE64URL_ALPHABET)
    # 正则长度/字符集都通过，但编码本身不是规范形式。
    assert not is_valid_nonce(value)
    with pytest.raises(ValueError):
        nonce_hash(value)


@pytest.mark.parametrize("value", [None, 123, b"A" * 43, ["A" * 43]])
def test_non_str_nonce_rejected(value: object) -> None:
    assert not is_valid_nonce(value)
    with pytest.raises(ValueError):
        nonce_hash(value)  # type: ignore[arg-type]


def test_is_valid_nonce_hash() -> None:
    assert is_valid_nonce_hash(VECTOR_HASH)
    assert not is_valid_nonce_hash(VECTOR_HASH.upper())
    assert not is_valid_nonce_hash(VECTOR_HASH[:-1])
    assert not is_valid_nonce_hash(None)


# --------------------------------------------------------------------------- cookie_name


def test_cookie_name_for_supported_providers() -> None:
    assert cookie_name("github") == f"{COOKIE_NAME_PREFIX}github"
    assert cookie_name("github") == "flux_oauth_nonce_github"
    assert cookie_name("mcp") == "flux_oauth_nonce_mcp"
    assert SUPPORTED_PROVIDERS == ("github", "mcp")


@pytest.mark.parametrize("provider", ["GitHub", "MCP", "gitlab", "", None, 123])
def test_cookie_name_rejects_unknown_provider(provider: object) -> None:
    with pytest.raises(ValueError):
        cookie_name(provider)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- cookie path


def test_cookie_path_for_production_callbacks() -> None:
    assert cookie_path_from_redirect_uri(GITHUB_CALLBACK) == GITHUB_PATH
    assert cookie_path_from_redirect_uri(MCP_CALLBACK) == MCP_PATH


def test_cookie_path_without_prefix() -> None:
    # 单层回调无法安全限定 Cookie 范围，必须拒绝。
    with pytest.raises(ValueError):
        cookie_path_from_redirect_uri("https://example.com/callback")
    assert (
        cookie_path_from_redirect_uri("https://example.com/api/v1/github/oauth/callback")
        == "/api/v1/github/oauth/"
    )


@pytest.mark.parametrize(
    "redirect_uri",
    [
        "http://flux.qiuli55.top/api/connectors/github/oauth/callback",  # 非 https
        "flux.qiuli55.top/api/connectors/github/oauth/callback",  # 无 scheme
        "https://flux.qiuli55.top/api/connectors/github/oauth/callback?code=1",  # 带 query
        "https://flux.qiuli55.top/api/connectors/github/oauth/callback#frag",  # 带 fragment
        "https://flux.qiuli55.top/api/connectors/github/oauth/callback?a=1#b",  # 两者都有
        "https://flux.qiuli55.top/api/connectors/github/oauth/",  # 以 / 结尾
        "https://flux.qiuli55.top/",  # 根路径
        "https://flux.qiuli55.top",  # 无路径
        "https://example.com/callback",  # 单层
        "https://h.example/cb",  # 单层
        "https://flux.qiuli55.top//callback",  # 开头双斜杠
        "https://example.com//callback",  # 开头双斜杠
        "https://example.com/api//callback",  # 中间空段
        # userinfo 必须显式拒绝，不能解析后忽略。
        "https://user@flux.qiuli55.top/api/connectors/github/oauth/callback",
        "https://user:pass@flux.qiuli55.top/api/connectors/github/oauth/callback",
        "https://flux.qiuli55.top/api/%2e%2e/oauth/callback",  # 百分号编码 ..
        "https://flux.qiuli55.top/api/%0d%0a/oauth/callback",  # 百分号编码 CRLF
        "https://flux.qiuli55.top/api/%20/oauth/callback",  # 百分号编码空格
        "https://flux.qiuli55.top/api/中文/oauth/callback",  # 非 ASCII
        "https://flux.qiuli55.top/api/​/oauth/callback",  # 零宽字符
        "https://flux.qiuli55.top/api/a\\b/oauth/callback",  # 反斜线
        "https://flux.qiuli55.top/a/./b/callback",  # . 段
        "https://flux.qiuli55.top/a/../b/callback",  # .. 段
        'https://flux.qiuli55.top/a"b/callback',  # 双引号
        "https://flux.qiuli55.top/a'b/callback",  # 单引号
        "https://flux.qiuli55.top/a;b/callback",  # 分号
        "https://flux.qiuli55.top/a,b/callback",  # 逗号
        "https://flux.qiuli55.top/a b/callback",  # 空白
        "https://flux.qiuli55.top/a\tb/callback",  # 控制字符
        "https://flux.qiuli55.top/a\x00b/callback",  # 控制字符
        "",  # 空串
    ],
)
def test_cookie_path_rejects_bad_redirect_uri(redirect_uri: str) -> None:
    with pytest.raises(ValueError):
        cookie_path_from_redirect_uri(redirect_uri)


@pytest.mark.parametrize("redirect_uri", [None, 123, b"https://example.com/cb"])
def test_cookie_path_rejects_non_str(redirect_uri: object) -> None:
    with pytest.raises(ValueError):
        cookie_path_from_redirect_uri(redirect_uri)  # type: ignore[arg-type]


def test_cookie_path_accepts_uri_at_max_length() -> None:
    head = "https://example.com/api/"
    tail = "/callback"
    filler = "a" * (REDIRECT_URI_MAX_LENGTH - len(head) - len(tail))
    redirect_uri = f"{head}{filler}{tail}"
    assert len(redirect_uri) == REDIRECT_URI_MAX_LENGTH
    assert cookie_path_from_redirect_uri(redirect_uri) == f"/api/{filler}/"


def test_cookie_path_rejects_uri_over_max_length() -> None:
    head = "https://example.com/api/"
    tail = "/callback"
    filler = "a" * (REDIRECT_URI_MAX_LENGTH - len(head) - len(tail) + 1)
    redirect_uri = f"{head}{filler}{tail}"
    assert len(redirect_uri) == REDIRECT_URI_MAX_LENGTH + 1
    with pytest.raises(ValueError):
        cookie_path_from_redirect_uri(redirect_uri)


# --------------------------------------------------------------------------- set cookie


def test_build_set_cookie_fields() -> None:
    nonce = new_nonce()
    header = build_set_cookie("github", nonce, GITHUB_CALLBACK, 600)
    assert "HttpOnly" in header
    assert "Secure" in header
    assert "SameSite=Lax" in header
    assert f"Path={GITHUB_PATH}" in header
    assert "Max-Age=600" in header
    assert "Domain" not in header
    assert nonce in header


def test_build_set_cookie_defaults() -> None:
    nonce = new_nonce()
    header = build_set_cookie("github", nonce, GITHUB_CALLBACK)
    assert MAX_AGE_DEFAULT == 600
    assert f"Max-Age={MAX_AGE_DEFAULT}" in header
    assert "Secure" in header


def test_build_set_cookie_attribute_set() -> None:
    nonce = new_nonce()
    header = build_set_cookie("mcp", nonce, MCP_CALLBACK, 900)
    assert set(header.split("; ")) == {
        f"flux_oauth_nonce_mcp={nonce}",
        "Max-Age=900",
        f"Path={MCP_PATH}",
        "HttpOnly",
        "Secure",
        "SameSite=Lax",
    }


def test_build_set_cookie_secure_true() -> None:
    header = build_set_cookie("github", new_nonce(), GITHUB_CALLBACK, 600, secure=True)
    assert "Secure" in header


def test_build_set_cookie_secure_false() -> None:
    nonce = new_nonce()
    header = build_set_cookie("github", nonce, GITHUB_CALLBACK, 600, secure=False)
    assert "Secure" not in header
    assert set(header.split("; ")) == {
        f"flux_oauth_nonce_github={nonce}",
        "Max-Age=600",
        f"Path={GITHUB_PATH}",
        "HttpOnly",
        "SameSite=Lax",
    }


@pytest.mark.parametrize("max_age", [MAX_AGE_MIN, MAX_AGE_MAX, MAX_AGE_DEFAULT])
def test_build_set_cookie_valid_max_age(max_age: int) -> None:
    nonce = new_nonce()
    assert f"Max-Age={max_age}" in build_set_cookie("github", nonce, GITHUB_CALLBACK, max_age)


@pytest.mark.parametrize("max_age", [0, -1, 3601, True, False, "600", 600.0, None])
def test_build_set_cookie_rejects_bad_max_age(max_age: object) -> None:
    with pytest.raises(ValueError):
        build_set_cookie("github", new_nonce(), GITHUB_CALLBACK, max_age)  # type: ignore[arg-type]


@pytest.mark.parametrize("nonce", ["", "A" * 42, "A" * 43 + "\n", None])
def test_build_set_cookie_rejects_bad_nonce(nonce: object) -> None:
    with pytest.raises(ValueError):
        build_set_cookie("github", nonce, GITHUB_CALLBACK, 600)  # type: ignore[arg-type]


@pytest.mark.parametrize("secure", [0, 1, "false", "true", None])
def test_build_cookies_reject_non_bool_secure(secure: object) -> None:
    with pytest.raises(ValueError):
        build_set_cookie("github", new_nonce(), GITHUB_CALLBACK, 600, secure=secure)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        build_clear_cookie("github", GITHUB_CALLBACK, secure=secure)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- clear cookie


def test_build_clear_cookie() -> None:
    header = build_clear_cookie("github", GITHUB_CALLBACK)
    assert header.startswith("flux_oauth_nonce_github=;")
    assert "Max-Age=0" in header
    assert "Domain" not in header
    assert "Secure" in header
    assert set(header.split("; ")) == {
        "flux_oauth_nonce_github=",
        "Max-Age=0",
        f"Path={GITHUB_PATH}",
        "HttpOnly",
        "Secure",
        "SameSite=Lax",
    }


def test_build_clear_cookie_without_secure() -> None:
    header = build_clear_cookie("github", GITHUB_CALLBACK, secure=False)
    assert "Secure" not in header
    assert f"Path={GITHUB_PATH}" in header


@pytest.mark.parametrize("secure", [True, False])
def test_build_clear_cookie_attributes_match_set_cookie(secure: bool) -> None:
    nonce = new_nonce()
    set_header = build_set_cookie("mcp", nonce, MCP_CALLBACK, 600, secure=secure)
    clear_header = build_clear_cookie("mcp", MCP_CALLBACK, secure=secure)
    set_attrs = set(set_header.split("; ")) - {f"flux_oauth_nonce_mcp={nonce}", "Max-Age=600"}
    clear_attrs = set(clear_header.split("; ")) - {"flux_oauth_nonce_mcp=", "Max-Age=0"}
    assert set_attrs == clear_attrs
    assert ("Secure" in set_header) == ("Secure" in clear_header) == secure


# --------------------------------------------------------------------------- read_nonce


def test_read_nonce_ok() -> None:
    nonce = new_nonce()
    cookies = {"flux_oauth_nonce_github": nonce}
    assert read_nonce(cookies, "github") == nonce


def test_read_nonce_missing_returns_none() -> None:
    assert read_nonce({}, "github") is None
    assert read_nonce({"flux_oauth_nonce_mcp": new_nonce()}, "github") is None


def test_read_nonce_invalid_format_returns_none() -> None:
    assert read_nonce({"flux_oauth_nonce_github": "not-a-nonce"}, "github") is None
    assert read_nonce({"flux_oauth_nonce_github": 123}, "github") is None  # type: ignore[dict-item]


@pytest.mark.parametrize(
    "cookies",
    [None, [], ["flux_oauth_nonce_github"], "flux_oauth_nonce_github=", 123],
)
def test_read_nonce_rejects_non_mapping(cookies: object) -> None:
    with pytest.raises(TypeError):
        read_nonce(cookies, "github")  # type: ignore[arg-type]


def test_read_nonce_rejects_bad_provider() -> None:
    with pytest.raises(ValueError):
        read_nonce({}, "GitHub")


def test_read_nonce_does_not_cross_providers() -> None:
    github_nonce = new_nonce()
    mcp_nonce = new_nonce()
    cookies = {
        "flux_oauth_nonce_github": github_nonce,
        "flux_oauth_nonce_mcp": mcp_nonce,
    }
    assert read_nonce(cookies, "github") == github_nonce
    assert read_nonce(cookies, "mcp") == mcp_nonce
    # 只有 github 的 Cookie 时，不能当作 mcp 的。
    assert read_nonce({"flux_oauth_nonce_github": github_nonce}, "mcp") is None


# --------------------------------------------------------------------------- 比较与校验


def test_constant_time_equals() -> None:
    assert constant_time_equals("abc", "abc")
    assert not constant_time_equals("abc", "abd")
    assert not constant_time_equals("abc", "abcd")
    assert not constant_time_equals("", "a")
    assert constant_time_equals("", "")
    assert not constant_time_equals(None, "abc")  # type: ignore[arg-type]
    assert not constant_time_equals("abc", 123)  # type: ignore[arg-type]


def test_constant_time_equals_lone_surrogates() -> None:
    # 孤立代理字符无法按 UTF-8 编码，必须返回 False 而不是抛异常。
    assert not constant_time_equals("\ud800", "\ud800")
    assert not constant_time_equals("\ud800", "abc")
    assert not constant_time_equals("abc", "\ud800")
    assert not constant_time_equals("\udfff", "\ud800")


def test_verify_nonce() -> None:
    nonce = new_nonce()
    digest = nonce_hash(nonce)
    assert verify_nonce(nonce, digest)
    assert verify_nonce(VECTOR_NONCE, VECTOR_HASH)
    assert verify_nonce(VECTOR_A_NONCE, VECTOR_A_HASH)
    assert not verify_nonce(nonce, nonce_hash(new_nonce()))
    assert not verify_nonce(nonce, digest.upper())
    assert not verify_nonce("bad", digest)
    assert not verify_nonce(nonce, "bad")
    assert not verify_nonce(nonce, None)  # type: ignore[arg-type]
    assert not verify_nonce(None, digest)  # type: ignore[arg-type]


# --------------------------------------------------------------------------- 依赖约束


def test_module_does_not_import_other_flux_modules() -> None:
    source = Path(oauth_nonce.__file__).read_text(encoding="utf-8")
    tree = ast.parse(source)
    own_module = oauth_nonce.__name__
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert not alias.name.startswith("flux.") or alias.name == own_module
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            assert not module.startswith("flux.") or module == own_module
