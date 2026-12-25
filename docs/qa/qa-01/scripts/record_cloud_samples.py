#!/usr/bin/env python3
"""在 /tmp 临时拷贝上录制账号云【已有】登录/注册/找回等接口样例。

规则：
- 绝不往 /workspace/b-account-service 写任何文件，也不连接线上账号云。
- 只录 main App 已在调用的旧接口（/api/auth/*、/api/devices）。
- 新产品裁定的 /api/app/*（无 v1、五段信封、连接器、中转透传、设备令牌）
  尚未实现，本脚本不编造响应，只由 README / pending.json 登记待补录。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

SHANGHAI = timezone(timedelta(hours=8), name="Asia/Shanghai")
REPO_ROOT = Path(__file__).resolve().parents[4]
SAMPLES_DIR = Path(__file__).resolve().parents[1] / "samples" / "cloud"
ACCOUNT_SRC = Path("/workspace/b-account-service")
EMAIL_RE = re.compile(r"\b[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}\b", re.I)
SECRET_KEYS = {
    "access_token",
    "refresh_token",
    "id_token",
    "api_key",
    "authorization",
    "password",
    "new_password",
    "device_token",
    "token",
    "code_verifier",
    "code_challenge",
}


def now_iso() -> str:
    return datetime.now(SHANGHAI).isoformat(timespec="seconds")


def git_baseline() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, text=True).strip()
    except Exception:
        return "unknown"


def redact_value(key: str | None, value):
    if isinstance(value, dict):
        return {k: redact_value(k, v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_value(key, v) for v in value]
    if not isinstance(value, str):
        return value
    lowered = (key or "").lower()
    if key in SECRET_KEYS or lowered in SECRET_KEYS:
        return "<redacted>"
    if lowered in {"email"}:
        return "user@example.com"
    if lowered == "code" and value and value not in {"ok"}:
        return "<redacted>"
    text = EMAIL_RE.sub("user@example.com", value)
    # 交接 URL 里的一次性 code
    text = re.sub(r"([?&]code=)[^&]+", r"\1<redacted>", text)
    if text.lower().startswith("bearer "):
        text = "Bearer <redacted>"
    return text


def write_sample(*, spec_id, slug, outcome, method, path, request_headers, request_body,
                 status, response_headers, response_body, notes, baseline, recorded_at,
                 spec_section, recording_mode="fastapi-testclient-tmp-copy"):
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    sample_id = f"{spec_id}-{slug}-{outcome}"
    payload = {
        "id": sample_id,
        "spec_id": spec_id,
        "spec_section": spec_section,
        "outcome": outcome,
        "recording_mode": recording_mode,
        "baseline": baseline,
        "recorded_at": recorded_at,
        "request": {
            "method": method,
            "path": path,
            "headers": redact_value(None, request_headers),
            "query": {},
            "body": redact_value(None, request_body),
        },
        "response": {
            "status": status,
            "headers": redact_value(None, response_headers),
            "body": redact_value(None, response_body),
            "body_encoding": "json",
            "body_file": None,
        },
        "notes": notes,
    }
    dest = SAMPLES_DIR / f"{sample_id}.json"
    dest.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return dest


class FakeSMTP:
    instances: list = []
    sent: list = []

    def __init__(self, host, port, timeout=None):
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def ehlo(self):
        return None

    def starttls(self):
        return None

    def login(self, username, password):
        return None

    def send_message(self, message):
        FakeSMTP.sent.append(message)


def capture(client, *, spec_id, slug, outcome, method, path, spec_section, notes,
            baseline, recorded_at, json_body=None, headers=None):
    req_headers = {"Accept": "application/json", "X-Request-Id": str(uuid4())}
    if json_body is not None:
        req_headers["Content-Type"] = "application/json"
    if headers:
        req_headers.update(headers)
    print(f"  {method} {path} ({outcome})", flush=True)
    kwargs = {"headers": req_headers}
    if json_body is not None:
        kwargs["json"] = json_body
    response = client.request(method, path, **kwargs)
    try:
        body = response.json()
    except Exception:
        body = response.text
    keep = {k: v for k, v in response.headers.items() if k.lower() in {"content-type"}}
    write_sample(
        spec_id=spec_id, slug=slug, outcome=outcome, method=method, path=path,
        request_headers=req_headers, request_body=json_body, status=response.status_code,
        response_headers=keep, response_body=body, notes=notes, baseline=baseline,
        recorded_at=recorded_at, spec_section=spec_section,
    )
    return response


def _ignore_account_copy(directory: str, names: list[str]) -> set[str]:
    ignored = set()
    base = Path(directory).name
    for name in names:
        if name in {".test-data", "__pycache__", ".venv", ".git"} or name.startswith("backup-"):
            ignored.add(name)
    return ignored


def copy_account_service(dest: Path) -> None:
    if not ACCOUNT_SRC.is_dir():
        raise SystemExit(f"找不到账号服务源码：{ACCOUNT_SRC}")
    shutil.copytree(ACCOUNT_SRC, dest, ignore=_ignore_account_copy, symlinks=True)


def main() -> int:
    if not ACCOUNT_SRC.exists():
        print("账号服务源码不在本机，跳过云接口录制", file=sys.stderr)
        return 0

    baseline = git_baseline()
    recorded_at = now_iso()
    tmp_root = Path(tempfile.mkdtemp(prefix="qa01-account-"))
    copy_dir = tmp_root / "src"
    data_dir = tmp_root / "data"
    data_dir.mkdir()
    written: list[Path] = []
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    for old in SAMPLES_DIR.glob("*.json"):
        old.unlink()

    # 必须在 import 之前设置，避免默认 data_dir=/var/lib/flux-cloud
    env = {
        "FLUX_CLOUD_DATA_DIR": str(data_dir),
        "FLUX_CLOUD_DATABASE_URL": f"sqlite:///{data_dir / 'flux-cloud.db'}",
        "FLUX_CLOUD_SECRET_KEY": "test-secret-key-for-local-tests-only-32bytes",
        "FLUX_CLOUD_COOKIE_SECURE": "0",
        "FLUX_CLOUD_ENV": "test",
        "FLUX_CLOUD_REGISTER_ENABLED": "1",
        "FLUX_CLOUD_PUBLIC_BASE_URL": "http://127.0.0.1:8500",
        "FLUX_CLOUD_MAIL_ENABLED": "1",
        "FLUX_CLOUD_SMTP_HOST": "smtp.example.com",
        "FLUX_CLOUD_SMTP_PORT": "587",
        "FLUX_CLOUD_SMTP_USERNAME": "bot@example.com",
        "FLUX_CLOUD_SMTP_PASSWORD": "fake-smtp-password-for-tests",
        "FLUX_CLOUD_LOGIN_RATE_PER_MIN": "1000",
        "FLUX_CLOUD_LOGIN_RATE_PER_ID_MIN": "1000",
        "FLUX_CLOUD_REFRESH_RATE_PER_MIN": "1000",
        "FLUX_CLOUD_REGISTER_RATE_PER_HOUR": "1000",
        "FLUX_CLOUD_EXCHANGE_RATE_PER_MIN": "1000",
        "FLUX_CLOUD_WEB_SESSION_RATE_PER_MIN": "1000",
    }
    os.environ.update(env)

    try:
        copy_account_service(copy_dir)
        sys.path.insert(0, str(copy_dir))

        from fastapi.testclient import TestClient
        from app import mail as mail_module
        from app.config import settings
        from app.db import SessionLocal
        from app.email_codes import PURPOSE_REGISTER, PURPOSE_RESET, issue_code
        from app.main import app
        from app.security import hash_password
        from app.models import User

        mail_module.smtplib.SMTP = FakeSMTP  # type: ignore[assignment]
        FakeSMTP.sent = []
        FakeSMTP.instances = []

        common_note = (
            "在 /tmp 临时拷贝 + 临时 SQLite 上用 TestClient 录制，SMTP 为假实现，"
            "未连接线上账号云，也未改动 /workspace/b-account-service。"
            "旧接口保持原响应形状（不是五段式信封）。"
        )

        with TestClient(app) as client:
            # mail-status：发信可用
            capture(client, spec_id="mail-status", slug="mail-status-get", outcome="success",
                    method="GET", path="/api/auth/mail-status", spec_section="main C3",
                    notes=common_note, baseline=baseline, recorded_at=recorded_at)

            # 发信关闭
            object.__setattr__(settings, "mail_switch", False)
            capture(client, spec_id="mail-status", slug="mail-status-get", outcome="success-disabled",
                    method="GET", path="/api/auth/mail-status", spec_section="main C3",
                    notes=common_note + " 本条关闭 mail_switch，enabled 应为 false。",
                    baseline=baseline, recorded_at=recorded_at)
            object.__setattr__(settings, "mail_switch", True)

            # 错误路径：错误密码（此时库中还没有用户，文案仍是统一的失败）
            capture(client, spec_id="001", slug="login-token-post", outcome="error",
                    method="POST", path="/api/auth/login/token",
                    json_body={"identifier": "user@example.com", "password": "wrong-password-1"},
                    spec_section="3.1", notes=common_note, baseline=baseline, recorded_at=recorded_at)

            # 注册发码（中性文案，无论是否新邮箱）
            capture(client, spec_id="register-send-code", slug="register-send-code-post", outcome="success",
                    method="POST", path="/api/auth/register/send-code",
                    json_body={"email": "user@example.com"},
                    spec_section="main C3", notes=common_note, baseline=baseline, recorded_at=recorded_at)

            # 用库内签发的验证码完成注册（请求里的 code 会脱敏）
            with SessionLocal() as session:
                code = issue_code(session, "user@example.com", PURPOSE_REGISTER)
            register = capture(
                client, spec_id="register-token", slug="register-token-post", outcome="success",
                method="POST", path="/api/auth/register/token",
                json_body={
                    "email": "user@example.com",
                    "username": "example-user",
                    "password": "password123",
                    "code": code,
                },
                spec_section="main C3", notes=common_note, baseline=baseline, recorded_at=recorded_at,
            )
            tokens = register.json() if register.status_code == 200 else {}
            access = tokens.get("access_token") or ""
            refresh = tokens.get("refresh_token") or ""

            # 重复注册 → 409
            with SessionLocal() as session:
                code2 = issue_code(session, "user@example.com", PURPOSE_REGISTER)
            capture(client, spec_id="register-token", slug="register-token-post", outcome="error-conflict",
                    method="POST", path="/api/auth/register/token",
                    json_body={
                        "email": "user@example.com",
                        "username": "example-user-2",
                        "password": "password123",
                        "code": code2,
                    },
                    spec_section="main C3", notes=common_note, baseline=baseline, recorded_at=recorded_at)

            # 无效验证码
            capture(client, spec_id="register-token", slug="register-token-post", outcome="error-bad-code",
                    method="POST", path="/api/auth/register/token",
                    json_body={
                        "email": "newuser@example.com",
                        "username": "new-user",
                        "password": "password123",
                        "code": "000000",
                    },
                    spec_section="main C3", notes=common_note, baseline=baseline, recorded_at=recorded_at)

            # 登录成功（同一账号）
            login = capture(
                client, spec_id="001", slug="login-token-post", outcome="success",
                method="POST", path="/api/auth/login/token",
                json_body={"identifier": "user@example.com", "password": "password123"},
                spec_section="3.1", notes=common_note, baseline=baseline, recorded_at=recorded_at,
            )
            if login.status_code == 200:
                access = login.json().get("access_token") or access
                refresh = login.json().get("refresh_token") or refresh

            auth = {"Authorization": f"Bearer {access}"}

            # 续期
            capture(client, spec_id="003", slug="token-refresh-post", outcome="success",
                    method="POST", path="/api/auth/token",
                    json_body={"refresh_token": refresh},
                    spec_section="3.3", notes=common_note, baseline=baseline, recorded_at=recorded_at)
            capture(client, spec_id="003", slug="token-refresh-post", outcome="error",
                    method="POST", path="/api/auth/token",
                    json_body={"refresh_token": "this-is-not-a-valid-refresh-token"},
                    spec_section="3.3", notes=common_note, baseline=baseline, recorded_at=recorded_at)

            # 设备列表（先空，再登记一台）
            capture(client, spec_id="004", slug="devices-get", outcome="success-empty",
                    method="GET", path="/api/devices", headers=auth,
                    spec_section="3.4", notes=common_note, baseline=baseline, recorded_at=recorded_at)
            capture(client, spec_id="004", slug="devices-post", outcome="success",
                    method="POST", path="/api/devices", headers=auth,
                    json_body={"name": "示例设备", "platform": "linux", "version": "0.9.19"},
                    spec_section="3.4",
                    notes=common_note + " device_token 只回这一次，样例已脱敏。此接口是旧的设备登记，不是新的 /api/app/*。",
                    baseline=baseline, recorded_at=recorded_at)
            capture(client, spec_id="004", slug="devices-get", outcome="success",
                    method="GET", path="/api/devices", headers=auth,
                    spec_section="3.4", notes=common_note, baseline=baseline, recorded_at=recorded_at)
            capture(client, spec_id="004", slug="devices-get", outcome="error-unauthenticated",
                    method="GET", path="/api/devices",
                    spec_section="3.4", notes=common_note, baseline=baseline, recorded_at=recorded_at)

            # 跨站登录码换会话
            handoff = client.get("/api/auth/handoff", params={"next": "flux://auth"}, headers=auth)
            code_ex = ""
            if handoff.status_code == 200:
                redirect = handoff.json().get("redirect") or ""
                code_ex = (parse_qs(urlparse(redirect).query).get("code") or [""])[0]
            capture(client, spec_id="002", slug="exchange-post", outcome="success",
                    method="POST", path="/api/auth/exchange",
                    json_body={"code": code_ex or "placeholder"},
                    spec_section="3.2", notes=common_note, baseline=baseline, recorded_at=recorded_at)
            capture(client, spec_id="002", slug="exchange-post", outcome="error",
                    method="POST", path="/api/auth/exchange",
                    json_body={"code": "invalid-login-code-xx"},
                    spec_section="3.2", notes=common_note, baseline=baseline, recorded_at=recorded_at)

            # 网页会话交接
            capture(client, spec_id="web-session", slug="web-session-post", outcome="success",
                    method="POST", path="/api/auth/web-session", headers=auth, json_body={},
                    spec_section="main C3", notes=common_note, baseline=baseline, recorded_at=recorded_at)
            capture(client, spec_id="web-session", slug="web-session-post", outcome="error-unauthenticated",
                    method="POST", path="/api/auth/web-session", json_body={},
                    spec_section="main C3", notes=common_note, baseline=baseline, recorded_at=recorded_at)

            # 找回 / 重置
            capture(client, spec_id="password-forgot", slug="password-forgot-post", outcome="success",
                    method="POST", path="/api/auth/password/forgot",
                    json_body={"email": "user@example.com"},
                    spec_section="main C3", notes=common_note, baseline=baseline, recorded_at=recorded_at)
            capture(client, spec_id="password-reset", slug="password-reset-post", outcome="error-bad-code",
                    method="POST", path="/api/auth/password/reset",
                    json_body={"email": "user@example.com", "code": "000000", "new_password": "new-password-456"},
                    spec_section="main C3", notes=common_note, baseline=baseline, recorded_at=recorded_at)
            with SessionLocal() as session:
                reset_code = issue_code(session, "user@example.com", PURPOSE_RESET)
            capture(client, spec_id="password-reset", slug="password-reset-post", outcome="success",
                    method="POST", path="/api/auth/password/reset",
                    json_body={"email": "user@example.com", "code": reset_code, "new_password": "new-password-456"},
                    spec_section="main C3", notes=common_note, baseline=baseline, recorded_at=recorded_at)

        # 脱敏扫描
        leaks = []
        for path in SAMPLES_DIR.glob("*.json"):
            text = path.read_text(encoding="utf-8")
            for token in (access, refresh, code if "code" in dir() else "", "password123",
                          "new-password-456", "fake-smtp-password-for-tests",
                          str(tmp_root), "/workspace/b-account-service"):
                if token and len(str(token)) >= 8 and str(token) in text and str(token) not in {
                    "/workspace/b-account-service",  # notes 里允许提到「未改动该目录」
                }:
                    if token == "/workspace/b-account-service" and "未改动" in text:
                        continue
                    # 路径出现在 notes 是允许的
                    if token == "/workspace/b-account-service":
                        continue
                    leaks.append(f"{path.name} leaked {token[:16]}…")
        # 更严：明文密码 / 未脱敏 token 形态
        for path in SAMPLES_DIR.glob("*.json"):
            text = path.read_text(encoding="utf-8")
            for bad in ("password123", "new-password-456", "fake-smtp-password"):
                if bad in text:
                    leaks.append(f"{path.name} contains {bad}")
        if leaks:
            print("LEAKS:", *leaks, sep="\n  ", file=sys.stderr)
            return 1
        print(f"wrote {len(list(SAMPLES_DIR.glob('*.json')))} cloud samples at {SAMPLES_DIR}")
        return 0
    finally:
        # 只删 /tmp 临时拷贝
        shutil.rmtree(tmp_root, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
