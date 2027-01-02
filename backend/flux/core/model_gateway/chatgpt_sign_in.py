"""Authorize a ChatGPT plan for the Flux assistant on the computer running the browser."""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import secrets
import time
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from flux.config import get_settings
from flux.core.model_gateway.providers.chatgpt_plan import (
    PLAN_SCOPE,
    RESOURCE,
    TOKEN_URL,
    read_plan,
    write_private_json,
)

ISSUER = "https://auth.openai.com"
SCOPE = f"openid profile email offline_access resource.invoke {PLAN_SCOPE}"


def _authorize(directory: Path, account: str, models: list[str], label: str, port: int) -> None:
    try:
        import jwt  # type: ignore[import-not-found]
    except ImportError:
        raise SystemExit("需要安装 PyJWT[crypto] 以验证 OpenID Connect 签名") from None

    path = directory / "chatgpt" / (account + ".json")
    previous = read_plan(path)
    if path.exists() and not previous:
        raise SystemExit("已有授权文件无法读取，请保留备份并使用新的账号标签")
    previous_client = previous.get("client_id")
    host_file = directory / "chatgpt-host.json"
    if not host_file.exists():
        write_private_json(host_file, {"id": f"urn:uuid:{uuid.uuid4()}"})
    host_id = json.loads(host_file.read_text(encoding="utf-8"))["id"]
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    callback: dict[str, str] = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            # OAuth codes must never enter the local HTTP server's access log.
            pass

        def do_GET(self) -> None:
            url = urlsplit(self.path)
            query = parse_qs(url.query)
            returned_state = query.get("state", [""])[0]
            if url.path != "/auth/callback" or not secrets.compare_digest(returned_state, state):
                self.send_error(400)
                return
            callback.update({key: values[0] for key, values in query.items() if len(values) == 1})
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.end_headers()
            self.wfile.write("请返回终端查看 Flux 授权结果。".encode())

    with HTTPServer(("127.0.0.1", port), Handler) as server:
        server.timeout = 1
        redirect_uri = f"http://127.0.0.1:{server.server_port}/auth/callback"
        query = {
            "client_id": previous_client or "dynamic_agent_client",
            "ext_agent_host_id": host_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": SCOPE,
            "resource": RESOURCE,
            "state": state,
            "nonce": nonce,
            "code_challenge_method": "S256",
            "code_challenge": challenge.decode().rstrip("="),
        }
        if not previous_client:
            query["agent_name_hint"] = "Flux"
        url = f"{ISSUER}/api/accounts/authorize?{urlencode(query)}"
        if not webbrowser.open(url):
            print(f"请在本机浏览器打开此授权地址\n{url}")
        deadline = time.monotonic() + 300
        while not callback and time.monotonic() < deadline:
            server.handle_request()
    code = callback.get("code")
    client_id = callback.get("client_id") or previous_client
    if (
        callback.get("error")
        or not code
        or not client_id
        or not client_id.startswith("oaiapp_")
        or (previous_client and client_id != previous_client)
    ):
        raise SystemExit("ChatGPT 授权未完成")
    with httpx.Client(timeout=20, trust_env=False) as client:
        response = client.post(
            TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "client_id": client_id,
                "code": code,
                "redirect_uri": redirect_uri,
                "code_verifier": verifier,
                "resource": RESOURCE,
            },
        )
        if response.is_error:
            raise SystemExit(f"ChatGPT 授权交换失败（HTTP {response.status_code}）")
        token = response.json()
        id_token = token.get("id_token")
        expires = token.get("expires_in")
        if (
            not id_token
            or not token.get("access_token")
            or not token.get("refresh_token")
            or not isinstance(expires, int)
            or expires <= 0
            or PLAN_SCOPE not in str(token.get("scope", "")).split()
        ):
            raise SystemExit("ChatGPT 未授予订阅推理与续期所需权限")
        jwks = client.get(f"{ISSUER}/.well-known/jwks.json")
        jwks.raise_for_status()
        key_set = jwt.PyJWKSet.from_dict(jwks.json())
        kid = jwt.get_unverified_header(id_token).get("kid")
        key = next((item.key for item in key_set.keys if item.key_id == kid), None)
        if key is None:
            raise SystemExit("ChatGPT ID token 签名无法验证")
        claims = jwt.decode(
            id_token,
            key,
            algorithms=["RS256"],
            audience=client_id,
            issuer=ISSUER,
            options={"require": ["iss", "aud", "exp", "sub", "nonce"]},
        )
        if claims["nonce"] != nonce or previous and previous.get("sub") != claims["sub"]:
            raise SystemExit("ChatGPT 授权会话或账号不匹配")
    write_private_json(
        path,
        {
            "client_id": client_id,
            "access_token": token["access_token"],
            "refresh_token": token["refresh_token"],
            "id_token": id_token,
            "sub": claims["sub"],
            "expires_at": time.time() + expires,
            "scope": token["scope"],
            "label": label or previous.get("label") or f"ChatGPT · {account}",
            "models": models or previous.get("models") or [],
        },
    )
    print(f"Flux 助理授权已保存到 {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("account", nargs="?", default="default", help="本地账号标签")
    parser.add_argument("--label", default="", help="在 Flux 设置中显示的名称")
    parser.add_argument("--model", action="append", default=[], help="账号可用模型，可重复指定")
    parser.add_argument(
        "--directory", type=Path, default=Path(get_settings().dsh_home) / "assistant"
    )
    parser.add_argument("--init-host", action="store_true", help="只初始化本机的持久主机 ID")
    parser.add_argument("--port", type=int, default=0, help="本地回调端口，可通过 SSH 转发")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("端口需在 0–65535 之间")
    if args.init_host:
        host = args.directory / "chatgpt-host.json"
        if not host.exists():
            write_private_json(host, {"id": f"urn:uuid:{uuid.uuid4()}"})
        print(f"Flux 助理主机 ID 已就绪：{host}")
        return
    if not (
        1 <= len(args.account) <= 64
        and all(c.isascii() and (c.isalnum() or c in "_-") for c in args.account)
    ):
        parser.error("账号标签请使用 1–64 位字母、数字、连字符或下划线")
    if any(not model.strip() or len(model) > 128 for model in args.model):
        parser.error("模型名需为 1–128 个字符")
    if not args.model and not read_plan(args.directory / "chatgpt" / (args.account + ".json")):
        parser.error("首次授权须通过 --model 指定至少一个该账号可用的模型")
    _authorize(
        args.directory, args.account, list(dict.fromkeys(args.model)), args.label[:80], args.port
    )


if __name__ == "__main__":
    main()
