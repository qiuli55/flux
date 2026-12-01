#!/usr/bin/env python3
"""录制 Flux Android App 第一批接口的请求/响应样例（QA-01 前半段）。

用法（在仓库根目录）：

    PYTHONPATH=backend python docs/qa/qa-01/scripts/record_api_samples.py

默认把样例写到 docs/qa/qa-01/samples/。不访问生产 / 账号云，不改 B 机服务。
设计工作室、订阅登录、MCP 探活等需要外部系统的成功路径，按仓库已有测试同样
用本地桩（MockTransport / FakeProber / 方法桩），并在样例的 recording_mode
字段标明。start / continue / 运行中删除在测试库开启 DSH，并用 FakeDshHarness
替身录制真实成功或 409，不启动真实 runtime。账号云接口只给出客户端 DTO
形状夹具，不向线上发送请求。写完后会跑 check_sample_names.py：文件名含
success 的 response.status 必须是 2xx。
"""

from __future__ import annotations

import asyncio
import base64
import json
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
from fastapi.testclient import TestClient

from flux.api.v1 import designs as designs_api
from flux.config import Settings
from flux.core.delivery_store import create_delivery
from flux.core.mcp_connectors import McpProbeResult
from flux.db.session import create_engine
from flux.main import create_app
from flux.models import Base

SHANGHAI = timezone(timedelta(hours=8), name="Asia/Shanghai")
REPO_ROOT = Path(__file__).resolve().parents[4]
SAMPLES_ROOT = Path(__file__).resolve().parents[1] / "samples"
PREFIX = "/api/v1"
AUTH_TOKEN_FOR_401 = "qa-01-local-auth-token"

EMAIL_RE = re.compile(r"\b[A-Z0-9._%+\-]+@[A-Z0-9.\-]+\.[A-Z]{2,}\b", re.I)
PATH_RE = re.compile(r"(?:/home/|/tmp/|/opt/|/Users/|\\\\Users\\\\)[^\s\"']+")
SECRET_KEYS = {
    "access_token",
    "refresh_token",
    "id_token",
    "api_key",
    "authorization",
    "password",
    "new_password",
    "refreshToken",
    "accessToken",
    "client_secret",
    "secret",
    "token",
    "code_verifier",
    "code_challenge",
}


class FakeProber:
    def __init__(self, *, ok: bool = True, error: str = "拒绝连接") -> None:
        self.ok = ok
        self.error = error

    async def probe(self, url: str) -> McpProbeResult:
        if self.ok:
            return McpProbeResult(
                ok=True,
                tools=("search", "fetch"),
                protocol_version="2025-06-18",
                server_name="fake",
            )
        return McpProbeResult(ok=False, error=self.error)


def git_baseline() -> str:
    try:
        return (
            subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, text=True
            ).strip()
        )
    except Exception:
        return "unknown"


def now_iso() -> str:
    return datetime.now(SHANGHAI).isoformat(timespec="seconds")


def test_settings(tmp: Path, *, auth_token: str | None = None) -> Settings:
    return Settings(
        env="test",
        log_level="WARNING",
        database_url=f"sqlite+aiosqlite:///{tmp / 'flux-test.db'}",
        memory_cloud_sync=False,
        billing_cloud_sync=False,
        billing_sync_file=str(tmp / "billing-sync.json"),
        context_cloud_sync=False,
        supervisor_worker_enabled=False,
        knowledge_enabled=False,
        knowledge_worker_enabled=False,
        automation_scheduler_enabled=False,
        knowledge_embedding_api_key=None,
        memory_prefs_file=str(tmp / "memory-prefs.json"),
        completion_prefs_file=str(tmp / "completion-prefs.json"),
        completion_stats_file=str(tmp / "completion-stats.json"),
        openai_api_key=None,
        anthropic_api_key=None,
        deepseek_api_key=None,
        default_provider="local",
        key_vault_secret="flux-test-key-vault-secret",
        key_vault_key_file=str(tmp / "key-vault.key"),
        auth_token=auth_token,
        desktop_control_token=None,
        workspace_root=None,
        billing_plans_file="",
        billing_prices_file="",
        opencode_config_file="",
        codex_account_home=str(tmp / "codex-account"),
        claude_account_home=str(tmp / "claude-account"),
        mcp_connectors_file=str(tmp / "mcp-connectors.json"),
        uploads_dir=str(tmp / "uploads"),
        deliveries_dir=str(tmp / "deliveries"),
        cloud_secret_key=None,
        cloud_login_required=False,
    )


def create_schema(settings: Settings) -> None:
    engine = create_engine(settings.database_url)

    async def _create_all() -> None:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    try:
        asyncio.run(_create_all())
    finally:
        asyncio.run(engine.dispose())


def redact_value(key: str | None, value: Any) -> Any:
    if isinstance(value, dict):
        return {k: redact_value(k, v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_value(key, v) for v in value]
    if not isinstance(value, str):
        return value
    lowered = (key or "").lower()
    if key in SECRET_KEYS or lowered in SECRET_KEYS:
        if value.startswith("sk-"):
            return "sk-test-<redacted>"
        if value.lower().startswith("bearer "):
            return "Bearer <redacted>"
        return "<redacted>"
    if lowered in {"home", "binary", "path", "key_file"} or "file_path" in lowered:
        return "<redacted-path>"
    if lowered in {"email"}:
        return "user@example.com"
    # 不打码信封里的业务错误码（unauthenticated / not_found 等）。
    if lowered in {"authorization_code"}:
        return "<redacted>"
    text = EMAIL_RE.sub("user@example.com", value)
    text = PATH_RE.sub("<redacted-path>", text)
    if text.startswith("sk-"):
        text = "sk-test-<redacted>"
    if "Bearer " in text:
        text = re.sub(r"Bearer\s+\S+", "Bearer <redacted>", text)
    return text


def redact_headers(headers: dict[str, str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in headers.items():
        if key.lower() in {"authorization", "cookie", "set-cookie"}:
            out[key] = "<redacted>"
        else:
            out[key] = redact_value(key, value)
    return out


def maybe_json(text: str | bytes | None) -> Any:
    if text is None:
        return None
    if isinstance(text, bytes):
        try:
            text = text.decode("utf-8")
        except UnicodeDecodeError:
            return None
    text = text.strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        return text


def write_sample(
    *,
    group: str,
    spec_id: str,
    slug: str,
    outcome: str,
    method: str,
    path: str,
    request_headers: dict[str, str],
    request_query: dict[str, Any] | None,
    request_body: Any,
    status: int,
    response_headers: dict[str, str],
    response_body: Any,
    body_encoding: str = "json",
    body_file: str | None = None,
    notes: str = "",
    recording_mode: str = "fastapi-testclient",
    baseline: str,
    recorded_at: str,
    spec_section: str = "",
) -> Path:
    safe_id = f"{spec_id}-{slug}-{outcome}"
    rel_dir = SAMPLES_ROOT / group
    rel_dir.mkdir(parents=True, exist_ok=True)
    path_obj = rel_dir / f"{safe_id}.json"
    if "success" in outcome and not (200 <= status < 300):
        raise RuntimeError(
            f"拒绝写出名字与内容不符的夹具 {path_obj.name}：outcome={outcome!r} 但 status={status}"
        )
    if "success" not in outcome and any(
        marker in outcome
        for marker in (
            "error",
            "conflict",
            "unavailable",
            "not-found",
            "unauthenticated",
            "validation",
            "bad-",
            "empty",
        )
    ) and (not isinstance(status, int) or status < 400):
        raise RuntimeError(
            f"拒绝写出名字与内容不符的夹具 {path_obj.name}：outcome={outcome!r} 但 status={status}"
        )
    payload = {
        "id": safe_id,
        "spec_id": spec_id,
        "spec_section": spec_section,
        "outcome": outcome,
        "recording_mode": recording_mode,
        "baseline": baseline,
        "recorded_at": recorded_at,
        "request": {
            "method": method,
            "path": path,
            "headers": redact_headers(request_headers),
            "query": redact_value(None, request_query or {}),
            "body": redact_value(None, request_body),
        },
        "response": {
            "status": status,
            "headers": redact_headers(response_headers),
            "body": redact_value(None, response_body) if body_encoding != "base64" else None,
            "body_encoding": body_encoding,
            "body_file": body_file,
        },
        "notes": notes,
    }
    path_obj.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path_obj


def pick_headers(response) -> dict[str, str]:
    keep = {
        "content-type",
        "cache-control",
        "connection",
        "x-accel-buffering",
        "x-preview-screen",
        "x-preview-version",
        "retry-after",
        "content-disposition",
    }
    out = {}
    for key, value in response.headers.items():
        if key.lower() in keep:
            out[key] = value
    return out


class Recorder:
    def __init__(self, baseline: str, recorded_at: str) -> None:
        self.baseline = baseline
        self.recorded_at = recorded_at
        self.written: list[Path] = []

    def capture(
        self,
        client: TestClient,
        *,
        group: str,
        spec_id: str,
        slug: str,
        outcome: str,
        method: str,
        path: str,
        spec_section: str = "",
        notes: str = "",
        recording_mode: str = "fastapi-testclient",
        headers: dict[str, str] | None = None,
        json_body: Any = None,
        content: bytes | None = None,
        params: dict[str, Any] | None = None,
        stream: bool = False,
        stream_max_bytes: int = 8192,
    ) -> Any:
        req_headers = {"Accept": "application/json", "X-Request-Id": str(uuid4())}
        if headers:
            req_headers.update(headers)
        kwargs: dict[str, Any] = {"headers": req_headers, "params": params}
        request_body: Any = None
        if json_body is not None:
            kwargs["json"] = json_body
            request_body = json_body
        elif content is not None:
            kwargs["content"] = content
            request_body = f"<binary {len(content)} bytes>"

        print(f"  {method} {path} ({outcome})", flush=True)
        if stream:
            # TestClient.stream 对无限 SSE 可能一直等到连接结束；改用带读超时的 ASGI httpx。
            timeout = httpx.Timeout(connect=3.0, read=2.0, write=3.0, pool=3.0)
            chunks: list[bytes] = []
            status = 0
            resp_headers: dict[str, str] = {}
            try:
                with httpx.Client(
                    transport=httpx.ASGITransport(app=client.app),
                    base_url="http://qa01.test",
                    timeout=timeout,
                ) as hx:
                    with hx.stream(method, path, headers=req_headers, params=params) as response:
                        status = response.status_code
                        resp_headers = pick_headers(response)
                        try:
                            for chunk in response.iter_bytes():
                                chunks.append(chunk)
                                if sum(len(c) for c in chunks) >= stream_max_bytes:
                                    break
                        except (httpx.ReadTimeout, httpx.TimeoutException):
                            notes = (notes + "；读超时后保留已收到的 SSE 字节。").strip("；")
            except Exception as exc:  # noqa: BLE001
                notes = (notes + f"；SSE 录制结束：{type(exc).__name__}: {exc}").strip("；")
            raw = b"".join(chunks)
            text = raw.decode("utf-8", "replace")
            if not text:
                notes = (notes + "；未收到 SSE 字节时请对照同任务的 /events 样例。").strip("；")
            sample = write_sample(
                group=group,
                spec_id=spec_id,
                slug=slug,
                outcome=outcome,
                method=method,
                path=path,
                request_headers=req_headers,
                request_query=params,
                request_body=request_body,
                status=status or 0,
                response_headers=resp_headers,
                response_body=text,
                body_encoding="sse" if "text/event-stream" in resp_headers.get("content-type", "") else "text",
                notes=notes,
                recording_mode=recording_mode,
                baseline=self.baseline,
                recorded_at=self.recorded_at,
                spec_section=spec_section,
            )
            self.written.append(sample)
            return text

        response = client.request(method, path, **kwargs)
        content_type = response.headers.get("content-type", "")
        if content_type.startswith("image/") or content_type.startswith("application/octet-stream") or "image/png" in content_type:
            ext = "png" if "png" in content_type else "bin"
            bin_name = f"{spec_id}-{slug}-{outcome}.{ext}"
            bin_path = SAMPLES_ROOT / group / bin_name
            bin_path.write_bytes(response.content)
            sample = write_sample(
                group=group,
                spec_id=spec_id,
                slug=slug,
                outcome=outcome,
                method=method,
                path=path,
                request_headers=req_headers,
                request_query=params,
                request_body=request_body,
                status=response.status_code,
                response_headers=pick_headers(response),
                response_body=base64.b64encode(response.content).decode("ascii"),
                body_encoding="base64",
                body_file=bin_name,
                notes=notes,
                recording_mode=recording_mode,
                baseline=self.baseline,
                recorded_at=self.recorded_at,
                spec_section=spec_section,
            )
            self.written.append(sample)
            return response

        body = maybe_json(response.content)
        # HTML 预览等非 JSON
        if isinstance(body, str) and len(body) > 4000:
            body = body[:4000] + "\n… <truncated for fixture>"
        sample = write_sample(
            group=group,
            spec_id=spec_id,
            slug=slug,
            outcome=outcome,
            method=method,
            path=path,
            request_headers=req_headers,
            request_query=params,
            request_body=request_body,
            status=response.status_code,
            response_headers=pick_headers(response),
            response_body=body,
            body_encoding="json" if not isinstance(body, str) else "text",
            notes=notes,
            recording_mode=recording_mode,
            baseline=self.baseline,
            recorded_at=self.recorded_at,
            spec_section=spec_section,
        )
        self.written.append(sample)
        return response


def make_design_client(settings: Settings, handler) -> TestClient:
    app = create_app(settings)

    def override():
        transport = httpx.MockTransport(handler)
        return httpx.AsyncClient(transport=transport, base_url="http://design.test")

    app.dependency_overrides[designs_api.design_client] = override
    return TestClient(app)


TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf"
    b"\xc0\x00\x00\x00\x03\x00\x01\x00\x05\xfe\xd4\x14\x00\x00\x00\x00IEND\xaeB`\x82"
)

SAMPLE_DESIGN = {
    "id": "sample-home",
    "name": "示例设计稿",
    "version": 3,
    "project_id": "p-demo",
    "screens": [
        {
            "id": "screen-1",
            "name": "首页",
            "w": 390,
            "h": 844,
            "nodes": [],
        }
    ],
}


def design_handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    method = request.method
    if method == "GET" and path.endswith("/api/designs/sample-home"):
        return httpx.Response(200, json={"ok": True, "design": SAMPLE_DESIGN})
    if method == "GET" and path.endswith("/api/designs"):
        return httpx.Response(
            200,
            json={"ok": True, "designs": [{"id": "sample-home", "name": "示例设计稿", "project_id": "p-demo"}]},
        )
    if method == "PUT" and path.endswith("/api/designs/sample-home"):
        return httpx.Response(200, json={"ok": True, "design": {**SAMPLE_DESIGN, "version": 4}})
    if method == "GET" and path.endswith("/preview"):
        return httpx.Response(200, json={"ok": True, "design": SAMPLE_DESIGN})
    if method == "GET" and "missing" in path:
        return httpx.Response(404, json={"ok": False, "error": "设计稿不存在"})
    if method == "PUT" and "conflict" in path:
        return httpx.Response(
            409,
            json={"ok": False, "error": "设计稿已在别处更新，请刷新后再改", "version": 7},
        )
    return httpx.Response(404, json={"ok": False, "error": "设计稿不存在"})



ACTIVE_TASK_STATUSES = {"running", "waiting_for_user_decision"}
DSH_RECORDING_MODE = "fastapi-testclient+fake-dsh-harness"
DSH_NOTES = (
    "测试库开启 DSH（FLUX_DSH_ENABLED=true），并用与 tests/test_solo_lifecycle_api "
    "相同的 FakeDshHarness 替身；不启动真实 runtime、不调用真实模型。"
)


def wait_task_idle(client: TestClient, task_id: str, *, timeout: float = 5.0) -> bool:
    """等到任务离开 running / waiting_for_user_decision。"""
    deadline = time.monotonic() + timeout
    last = ""
    while time.monotonic() < deadline:
        resp = client.get(f"{PREFIX}/tasks/{task_id}")
        if resp.status_code != 200:
            return False
        last = (resp.json().get("data") or {}).get("status") or ""
        if last not in ACTIVE_TASK_STATUSES:
            return True
        time.sleep(0.05)
    return last not in ACTIVE_TASK_STATUSES


def write_sse_success_from_events(rec: "Recorder", client: TestClient, task_id: str) -> None:
    """无限 SSE 无法用 TestClient 自然结束，按 /events 缓冲写成成功夹具。"""
    from flux.api.v1.tasks import _format_task_sse

    events = client.get(f"{PREFIX}/tasks/{task_id}/events", params={"after_seq": 0})
    if events.status_code != 200:
        raise RuntimeError(f"无法从 /events 重建 SSE 成功样例：{events.status_code} {events.text}")
    items = events.json().get("data") or []
    frames = [": keep-alive\n\n"]
    for item in items:
        if isinstance(item, dict) and "seq" in item:
            frames.append(_format_task_sse(item))
    sse_text = "".join(frames)
    sample = write_sample(
        group="flux",
        spec_id="027",
        slug="task-stream-get",
        outcome="success",
        method="GET",
        path=f"{PREFIX}/tasks/{task_id}/stream",
        request_headers={"Accept": "application/json", "X-Request-Id": str(uuid4())},
        request_query={"after_seq": 0},
        request_body=None,
        status=200,
        response_headers={
            "content-type": "text/event-stream; charset=utf-8",
            "cache-control": "no-cache",
            "connection": "keep-alive",
            "x-accel-buffering": "no",
        },
        response_body=sse_text,
        body_encoding="sse",
        notes=(
            "TestClient / httpx.ASGITransport 无法完整录下无限 SSE 长连接。"
            "本样例用同一任务 GET /events 已录到的缓冲事件，按 backend/flux/api/v1/tasks.py "
            "的 _format_task_sse 写成 SSE 帧，并在开头加上服务端 15 秒静默时会发的 "
            "`: keep-alive` 心跳行。路径、任务 id 与 028-task-events-get-success 一致。"
        ),
        recording_mode="sse-formatted-from-events-poll",
        baseline=rec.baseline,
        recorded_at=rec.recorded_at,
        spec_section="6.10",
    )
    rec.written.append(sample)


def _hold_dsh_behavior(
    harness: Any,
    instruction: str,
    session_id: str | None,
    on_notification: Callable[..., Any] | None,
) -> Any:
    """替身行为：Run 一直不结束，直到 cancel_event 被设置（与官方测试 _hold_behavior 相同）。"""
    from deepseek_harness import RunResult

    harness.cancel_event.wait(timeout=30)
    return RunResult(
        session_id=session_id or "session",
        final_response="",
        finish_reason="cancelled",
        events=[],
        notifications=[],
    )


def record_dsh_runtime(rec: "Recorder") -> dict[str, str]:
    """在测试库开启 DSH + FakeDshHarness，重录 start / continue / 运行中 409。"""
    from flux.core.agent_runtime.dsh_client import FluxDshClient
    from tests.fakes import FakeDshHarnessFactory

    tmp = Path(tempfile.mkdtemp(prefix="qa01-dsh-"))
    settings = test_settings(tmp)
    root = tmp / "project"
    root.mkdir(exist_ok=True)
    enabled = settings.model_copy(
        update={
            "dsh_enabled": True,
            "dsh_home": str(tmp / "dsh-home"),
            "dsh_workspace": str(tmp / "dsh-ws"),
            "workspace_root": str(root),
        }
    )
    create_schema(enabled)
    app = create_app(enabled)
    factory = FakeDshHarnessFactory(_hold_dsh_behavior)
    ids: dict[str, str] = {}
    with TestClient(app) as client:
        container = app.state.container
        container.dsh = FluxDshClient(
            enabled,
            bus=container.bus,
            harness_factory=factory,
            token_service=container.agent_tokens,
        )
        try:
            idle = client.post(
                f"{PREFIX}/tasks",
                json={"description": "空闲任务，稍后开始", "start": False},
            )
            if idle.status_code != 200:
                raise RuntimeError(f"DSH 样例创建任务失败：{idle.status_code} {idle.text}")
            idle_id = idle.json()["data"]["id"]
            rec.capture(
                client,
                group="flux",
                spec_id="022",
                slug="task-start-post",
                outcome="success",
                method="POST",
                path=f"{PREFIX}/tasks/{idle_id}/start",
                json_body={"confirmation": None},
                spec_section="6.5",
                recording_mode=DSH_RECORDING_MODE,
                notes=DSH_NOTES,
            )
            rec.capture(
                client,
                group="flux",
                spec_id="022",
                slug="task-start-post",
                outcome="error-conflict",
                method="POST",
                path=f"{PREFIX}/tasks/{idle_id}/start",
                json_body={"confirmation": None},
                spec_section="6.5",
                recording_mode=DSH_RECORDING_MODE,
                notes="任务仍在执行时再次 start，预期 409。",
            )
            rec.capture(
                client,
                group="flux",
                spec_id="021",
                slug="task-continue-post",
                outcome="error-conflict",
                method="POST",
                path=f"{PREFIX}/tasks/{idle_id}/continue",
                json_body={"content": "再补充一条"},
                spec_section="6.5",
                recording_mode=DSH_RECORDING_MODE,
                notes="运行中续写预期 409。",
            )
            rec.capture(
                client,
                group="flux",
                spec_id="023",
                slug="task-cancel-post",
                outcome="success",
                method="POST",
                path=f"{PREFIX}/tasks/{idle_id}/cancel",
                json_body={},
                spec_section="6.7",
                recording_mode=DSH_RECORDING_MODE,
                notes=DSH_NOTES,
            )
            if not wait_task_idle(client, idle_id):
                raise RuntimeError("取消后任务未进入终态，无法录制再次取消 409 与 continue 成功")
            rec.capture(
                client,
                group="flux",
                spec_id="023",
                slug="task-cancel-post",
                outcome="error-conflict",
                method="POST",
                path=f"{PREFIX}/tasks/{idle_id}/cancel",
                json_body={},
                spec_section="6.7",
                recording_mode=DSH_RECORDING_MODE,
                notes="终态任务再次取消，预期 409。",
            )
            rec.capture(
                client,
                group="flux",
                spec_id="021",
                slug="task-continue-post",
                outcome="success",
                method="POST",
                path=f"{PREFIX}/tasks/{idle_id}/continue",
                json_body={"content": "取消之后接着补充一点上下文。"},
                spec_section="6.5",
                recording_mode=DSH_RECORDING_MODE,
                notes=DSH_NOTES + " 取消进入终态后再续写，应返回成功并开始新的 Run。",
            )

            running = client.post(
                f"{PREFIX}/tasks",
                json={"description": "执行中的对话，用于删除冲突", "start": False},
            )
            running_id = running.json()["data"]["id"]
            started = client.post(f"{PREFIX}/tasks/{running_id}/start", json={"confirmation": None})
            if started.status_code != 200:
                raise RuntimeError(f"DSH 启动运行中删除样例失败：{started.status_code} {started.text}")
            ids["running_task_id"] = running_id
            rec.capture(
                client,
                group="flux",
                spec_id="018",
                slug="task-delete",
                outcome="error-conflict",
                method="DELETE",
                path=f"{PREFIX}/tasks/{running_id}",
                spec_section="6.4",
                recording_mode=DSH_RECORDING_MODE,
                notes="运行中删除预期 409。" + DSH_NOTES,
            )
            client.post(f"{PREFIX}/tasks/{running_id}/cancel", json={})
        finally:
            for harness in factory.created:
                harness.cancel_event.set()
    return ids


def record_flux(rec: Recorder) -> dict[str, str]:
    """录制 Flux 后端已存在接口。返回种子 id 供 README 引用。"""
    tmp = Path(tempfile.mkdtemp(prefix="qa01-samples-"))
    settings = test_settings(tmp)
    create_schema(settings)
    app = create_app(settings)
    ids: dict[str, str] = {}

    with TestClient(app) as client:
        container = client.app.state.container  # type: ignore[attr-defined]

        # --- 健康检查 ---
        rec.capture(client, group="flux", spec_id="012", slug="health-get", outcome="success",
                    method="GET", path=f"{PREFIX}/health", spec_section="4.1")

        # --- 执行 Agent ---
        rec.capture(client, group="flux", spec_id="013", slug="agents-get-empty", outcome="success",
                    method="GET", path=f"{PREFIX}/agents", spec_section="5.1",
                    notes="全新测试库默认没有已登记的执行 Agent。下面再录一份创建后的列表。")

        created_agents = {}
        for name, runtime in (
            ("Claude Code", "claude-code"),
            ("Codex", "codex"),
            ("OpenCode", "opencode"),
            ("DSH", "dsh"),
        ):
            resp = client.post(
                f"{PREFIX}/agents",
                json={"name": name, "role": "developer", "runtime": runtime, "permissions": []},
            )
            if resp.status_code == 200:
                created_agents[runtime] = resp.json()["data"]
        rec.capture(client, group="flux", spec_id="013", slug="agents-get", outcome="success",
                    method="GET", path=f"{PREFIX}/agents", spec_section="5.1",
                    notes="测试库中手工登记了 claude-code / codex / opencode / dsh 四个档案，便于对照 5.1 字段。")

        # --- 思考档位（main 已有，审阅 C6） ---
        rec.capture(client, group="flux", spec_id="thinking", slug="capability-get-claude", outcome="success",
                    method="GET", path=f"{PREFIX}/agent-runtime/thinking",
                    params={"runtime": "claude-code", "model": ""},
                    spec_section="main C6", notes="main 已有接口，BE-03 应复用，不重造。")
        rec.capture(client, group="flux", spec_id="thinking", slug="capability-get-dsh", outcome="success",
                    method="GET", path=f"{PREFIX}/agent-runtime/thinking",
                    params={"runtime": "dsh", "model": ""},
                    spec_section="main C6", notes="DSH 当前不支持思考档位，返回 supported=false 与中文 reason。")
        rec.capture(client, group="flux", spec_id="thinking", slug="capability-get", outcome="success-unsupported-runtime",
                    method="GET", path=f"{PREFIX}/agent-runtime/thinking",
                    params={"runtime": "not-a-runtime", "model": ""},
                    spec_section="main C6",
                    notes="未知 runtime 仍返回 200，supported=false（与 DSH 不支持思考档位同一信封）。")

        # --- 对话 ---
        rec.capture(client, group="flux", spec_id="015", slug="tasks-get-empty", outcome="success",
                    method="GET", path=f"{PREFIX}/tasks", spec_section="6.2")
        rec.capture(client, group="flux", spec_id="016", slug="tasks-post", outcome="error-validation",
                    method="POST", path=f"{PREFIX}/tasks", json_body={"description": ""},
                    spec_section="6.3")
        rec.capture(client, group="flux", spec_id="016", slug="tasks-post", outcome="error-bad-agent",
                    method="POST", path=f"{PREFIX}/tasks",
                    json_body={"description": "x", "agent_id": "not-a-uuid", "start": False},
                    spec_section="6.3")

        created = rec.capture(
            client, group="flux", spec_id="016", slug="tasks-post", outcome="success",
            method="POST", path=f"{PREFIX}/tasks",
            json_body={"description": "示例对话：整理一周待办", "start": False, "thinking_level": "none"},
            spec_section="6.3",
            notes="显式 start=false，避免录制时拉起真实 Agent 运行时。",
        )
        task_id = created.json()["data"]["id"]
        ids["task_id"] = task_id

        # 再建一条用于删除（运行中删除的 409 在 record_dsh_runtime 里用 FakeDshHarness 录）
        other = client.post(f"{PREFIX}/tasks", json={"description": "待删除的对话", "start": False})
        other_id = other.json()["data"]["id"]

        rec.capture(client, group="flux", spec_id="015", slug="tasks-get", outcome="success",
                    method="GET", path=f"{PREFIX}/tasks", spec_section="6.2")
        rec.capture(client, group="flux", spec_id="017", slug="task-get", outcome="success",
                    method="GET", path=f"{PREFIX}/tasks/{task_id}", spec_section="6.1")
        rec.capture(client, group="flux", spec_id="017", slug="task-get", outcome="error-not-found",
                    method="GET", path=f"{PREFIX}/tasks/00000000-0000-4000-8000-000000000000",
                    spec_section="6.1")
        rec.capture(client, group="flux", spec_id="017", slug="task-get", outcome="error-bad-id",
                    method="GET", path=f"{PREFIX}/tasks/不是-uuid", spec_section="6.1")

        rec.capture(client, group="flux", spec_id="019", slug="messages-get-empty", outcome="success",
                    method="GET", path=f"{PREFIX}/tasks/{task_id}/messages",
                    params={"limit": 50}, spec_section="6.6")
        rec.capture(client, group="flux", spec_id="020", slug="messages-post", outcome="error-validation",
                    method="POST", path=f"{PREFIX}/tasks/{task_id}/messages",
                    json_body={"content": "  "}, spec_section="6.5")
        rec.capture(client, group="flux", spec_id="020", slug="messages-post", outcome="success",
                    method="POST", path=f"{PREFIX}/tasks/{task_id}/messages",
                    json_body={"content": "请列出这周还没完成的三件事。"},
                    spec_section="6.5")
        rec.capture(client, group="flux", spec_id="019", slug="messages-get", outcome="success",
                    method="GET", path=f"{PREFIX}/tasks/{task_id}/messages",
                    params={"limit": 50}, spec_section="6.6")
        rec.capture(client, group="flux", spec_id="019", slug="messages-get", outcome="error-not-found",
                    method="GET", path=f"{PREFIX}/tasks/00000000-0000-4000-8000-000000000000/messages",
                    spec_section="6.6")

        # 思考档位：必须在创建任务时就绑上支持 high 的 runtime（claude-code）。
        # DSH 只支持 on/off，给默认任务打 high 会 422，不能把这种响应标成 success。
        if "claude-code" not in created_agents:
            raise RuntimeError("测试库未能登记 claude-code Agent，无法录制思考档位成功样例")
        think_created = client.post(
            f"{PREFIX}/tasks",
            json={
                "description": "思考档位样例：创建时绑定 claude-code",
                "start": False,
                "agent_id": created_agents["claude-code"]["id"],
                "thinking_level": "none",
            },
        )
        if think_created.status_code != 200:
            raise RuntimeError(f"创建思考档位样例任务失败：{think_created.status_code} {think_created.text}")
        think_id = think_created.json()["data"]["id"]
        ids["thinking_task_id"] = think_id
        rec.capture(client, group="flux", spec_id="thinking", slug="task-thinking-level-post", outcome="success",
                    method="POST", path=f"{PREFIX}/tasks/{think_id}/thinking-level",
                    json_body={"level": "high"}, spec_section="main C6",
                    notes="创建任务时即指定 claude-code Agent，再设置 high；不依赖事后切 Agent。")
        rec.capture(client, group="flux", spec_id="thinking", slug="task-thinking-level-post", outcome="error-validation",
                    method="POST", path=f"{PREFIX}/tasks/{think_id}/thinking-level",
                    json_body={"level": "extreme"}, spec_section="main C6")

        # 切 Agent / 模型必须打在空闲任务上；切到未接入的 claude-code 会 409，这里切到已登记的 dsh。
        switch_created = client.post(
            f"{PREFIX}/tasks",
            json={"description": "用于切换 Agent 与模型的空闲对话", "start": False},
        )
        switch_id = switch_created.json()["data"]["id"]
        if "dsh" not in created_agents:
            raise RuntimeError("测试库未能登记 dsh Agent，无法录制切 Agent 成功样例")
        rec.capture(client, group="flux", spec_id="024", slug="task-agent-post", outcome="success",
                    method="POST", path=f"{PREFIX}/tasks/{switch_id}/agent",
                    json_body={"agent_id": created_agents["dsh"]["id"]},
                    spec_section="6.8")
        model_key = client.post(
            f"{PREFIX}/keys",
            json={
                "name": "切模型用钥",
                "provider": "deepseek",
                "base_url": "https://api.deepseek.com",
                "api_key": "sk-test-model-switch",
                "models": ["deepseek-v4-pro"],
            },
        )
        if model_key.status_code != 200:
            raise RuntimeError(f"创建切模型用钥失败：{model_key.status_code} {model_key.text}")
        rec.capture(client, group="flux", spec_id="025", slug="task-model-post", outcome="success",
                    method="POST", path=f"{PREFIX}/tasks/{switch_id}/model",
                    json_body={"model": "deepseek-v4-pro", "key_id": model_key.json()["data"]["id"]},
                    spec_section="6.8",
                    notes="空闲任务上绑定测试钥并切换模型；密钥明文已脱敏。")
        rec.capture(client, group="flux", spec_id="024", slug="task-agent-post", outcome="error-not-found",
                    method="POST", path=f"{PREFIX}/tasks/{switch_id}/agent",
                    json_body={"agent_id": "00000000-0000-4000-8000-000000000000"},
                    spec_section="6.8")
        rec.capture(client, group="flux", spec_id="025", slug="task-model-post", outcome="error-validation",
                    method="POST", path=f"{PREFIX}/tasks/{switch_id}/model",
                    json_body={"model": ""}, spec_section="6.8")

        # 交接：与官方测试相同，用仓储写入消息，避免 POST /messages 拉起执行使任务卡在 running。
        from flux.core.task_engine.repository import MessageDraft

        handoff_created = client.post(
            f"{PREFIX}/tasks",
            json={"description": "用于前情摘要的空闲对话", "start": False},
        )
        handoff_id = handoff_created.json()["data"]["id"]
        asyncio.run(
            container.task_repo.add_messages(
                UUID(handoff_id),
                [
                    MessageDraft(role="user", kind="text", content="请总结到目前为止的进度。"),
                    MessageDraft(role="assistant", kind="text", content="已整理出当前进度摘要草稿。"),
                ],
            )
        )
        rec.capture(client, group="flux", spec_id="026", slug="task-handoff-post", outcome="success",
                    method="POST", path=f"{PREFIX}/tasks/{handoff_id}/handoff",
                    json_body={}, spec_section="6.9",
                    notes="空闲任务经仓储写入消息后请求前情摘要；不走 POST /messages，以免拉起执行。")
        rec.capture(client, group="flux", spec_id="026", slug="task-handoff-post", outcome="error-not-found",
                    method="POST", path=f"{PREFIX}/tasks/00000000-0000-4000-8000-000000000000/handoff",
                    json_body={}, spec_section="6.9")

        # start / continue / 运行中取消与删除：见 record_dsh_runtime（开启 DSH + FakeDshHarness）。
        # 这里只录不依赖执行运行时的 404。
        rec.capture(client, group="flux", spec_id="023", slug="task-cancel-post", outcome="error-not-found",
                    method="POST", path=f"{PREFIX}/tasks/00000000-0000-4000-8000-000000000000/cancel",
                    json_body={}, spec_section="6.7")

        # 事件
        try:
            asyncio.run(container.task_stream.publish(task_id, "assistant_delta", {"text": "你好，这是一条测试增量。"}))
        except Exception as exc:  # noqa: BLE001
            rec.capture(client, group="flux", spec_id="028", slug="task-events-get", outcome="success",
                        method="GET", path=f"{PREFIX}/tasks/{task_id}/events",
                        params={"after_seq": 0}, spec_section="6.10",
                        notes=f"未能注入测试事件（{type(exc).__name__}），仍录当前缓冲。")
        else:
            rec.capture(client, group="flux", spec_id="028", slug="task-events-get", outcome="success",
                        method="GET", path=f"{PREFIX}/tasks/{task_id}/events",
                        params={"after_seq": 0}, spec_section="6.10")
        rec.capture(client, group="flux", spec_id="028", slug="task-events-get", outcome="error-bad-request",
                    method="GET", path=f"{PREFIX}/tasks/{task_id}/events",
                    params={"after_seq": -1}, spec_section="6.10")
        write_sse_success_from_events(rec, client, task_id)
        rec.capture(client, group="flux", spec_id="027", slug="task-stream-get", outcome="error-not-found",
                    method="GET", path=f"{PREFIX}/tasks/00000000-0000-4000-8000-000000000000/stream",
                    spec_section="6.10")

        # 删除：运行中 409 见 record_dsh_runtime。
        rec.capture(client, group="flux", spec_id="018", slug="task-delete", outcome="success",
                    method="DELETE", path=f"{PREFIX}/tasks/{other_id}", spec_section="6.4")
        rec.capture(client, group="flux", spec_id="018", slug="task-delete", outcome="error-not-found",
                    method="DELETE", path=f"{PREFIX}/tasks/00000000-0000-4000-8000-000000000000",
                    spec_section="6.4")

        # --- 上传 / 下发 ---
        rec.capture(client, group="flux", spec_id="032", slug="uploads-post", outcome="success",
                    method="POST", path=f"{PREFIX}/uploads",
                    params={"name": "notes.txt"},
                    content="这是一份测试附件。\n".encode("utf-8"),
                    headers={"Content-Type": "application/octet-stream", "Accept": "application/json"},
                    spec_section="7.1")
        rec.capture(client, group="flux", spec_id="032", slug="uploads-post", outcome="error-empty",
                    method="POST", path=f"{PREFIX}/uploads",
                    params={"name": "empty.txt"}, content=b"",
                    headers={"Content-Type": "application/octet-stream", "Accept": "application/json"},
                    spec_section="7.1")

        source = tmp / "delivery-note.txt"
        source.write_text("下发文件示例内容\n", encoding="utf-8")
        delivery = create_delivery(container.settings, sources=[("说明.txt", source)], note="测试下发")
        ids["delivery_id"] = delivery.id
        rec.capture(client, group="flux", spec_id="033", slug="delivery-get", outcome="success",
                    method="GET", path=f"{PREFIX}/deliveries/{delivery.id}", spec_section="7.3")
        rec.capture(client, group="flux", spec_id="033", slug="delivery-get", outcome="error-not-found",
                    method="GET", path=f"{PREFIX}/deliveries/does-not-exist", spec_section="7.3")
        rec.capture(client, group="flux", spec_id="034", slug="delivery-file-get", outcome="success",
                    method="GET", path=f"{PREFIX}/deliveries/{delivery.id}/files/0", spec_section="7.3")
        rec.capture(client, group="flux", spec_id="034", slug="delivery-file-get", outcome="error-not-found",
                    method="GET", path=f"{PREFIX}/deliveries/{delivery.id}/files/9", spec_section="7.3")

        # --- 创作 ---
        rec.capture(client, group="flux", spec_id="035", slug="artifacts-get-empty", outcome="success",
                    method="GET", path=f"{PREFIX}/artifacts", spec_section="8.1",
                    notes="设计工作室不可用时列表仍返回文档类，并在日志里跳过 design。")
        rec.capture(client, group="flux", spec_id="036", slug="artifacts-post", outcome="error-bad-type",
                    method="POST", path=f"{PREFIX}/artifacts",
                    json_body={"type": "design", "title": "设计稿"}, spec_section="8.2")
        rec.capture(client, group="flux", spec_id="036", slug="artifacts-post", outcome="error-validation",
                    method="POST", path=f"{PREFIX}/artifacts",
                    json_body={"type": "doc", "title": 123}, spec_section="8.2",
                    notes="title 必须是字符串，预期 400。")
        created_art = rec.capture(
            client, group="flux", spec_id="036", slug="artifacts-post", outcome="success",
            method="POST", path=f"{PREFIX}/artifacts",
            json_body={"type": "page", "title": "落地页", "content": "<h1>你好</h1><p>这是交互页面示例。</p>"},
            spec_section="8.2",
        )
        artifact_id = created_art.json()["data"]["id"]
        ids["artifact_id"] = artifact_id
        rec.capture(client, group="flux", spec_id="035", slug="artifacts-get", outcome="success",
                    method="GET", path=f"{PREFIX}/artifacts", params={"type": "page"},
                    spec_section="8.1")
        rec.capture(client, group="flux", spec_id="037", slug="artifact-get", outcome="success",
                    method="GET", path=f"{PREFIX}/artifacts/{artifact_id}", spec_section="8.3")
        rec.capture(client, group="flux", spec_id="037", slug="artifact-get", outcome="error-not-found",
                    method="GET", path=f"{PREFIX}/artifacts/00000000-0000-4000-8000-000000000000",
                    spec_section="8.3")
        rec.capture(client, group="flux", spec_id="038", slug="artifact-put", outcome="success",
                    method="PUT", path=f"{PREFIX}/artifacts/{artifact_id}",
                    json_body={"title": "落地页 v2", "base_version": 1}, spec_section="8.4")
        rec.capture(client, group="flux", spec_id="038", slug="artifact-put", outcome="error-conflict",
                    method="PUT", path=f"{PREFIX}/artifacts/{artifact_id}",
                    json_body={"base_version": 1}, spec_section="8.4")
        rec.capture(client, group="flux", spec_id="046", slug="artifact-version-get", outcome="success",
                    method="GET", path=f"{PREFIX}/artifacts/{artifact_id}/versions/1",
                    spec_section="8.10")
        rec.capture(client, group="flux", spec_id="046", slug="artifact-version-get", outcome="error-not-found",
                    method="GET", path=f"{PREFIX}/artifacts/{artifact_id}/versions/99",
                    spec_section="8.10")

        doomed = client.post(f"{PREFIX}/artifacts", json={"type": "doc", "title": "将被删除的文档", "content": "临时"})
        doomed_id = doomed.json()["data"]["id"]
        rec.capture(client, group="flux", spec_id="039", slug="artifact-delete", outcome="success",
                    method="DELETE", path=f"{PREFIX}/artifacts/{doomed_id}", spec_section="8.5")
        rec.capture(client, group="flux", spec_id="039", slug="artifact-delete", outcome="error-not-found",
                    method="DELETE", path=f"{PREFIX}/artifacts/{doomed_id}", spec_section="8.5")

        # 设计稿：未配置工作室时的典型错误
        rec.capture(client, group="flux", spec_id="042", slug="design-get", outcome="error-unavailable",
                    method="GET", path=f"{PREFIX}/designs/sample-home", spec_section="8.7",
                    notes="测试环境未连接设计工作室，预期 503 design_studio_unavailable。成功样例见下方桩录制。")
        rec.capture(client, group="flux", spec_id="044", slug="design-preview-get", outcome="error-unavailable",
                    method="GET", path=f"{PREFIX}/designs/sample-home/preview", spec_section="8.9")
        rec.capture(client, group="flux", spec_id="045", slug="design-preview-png-get", outcome="error-unavailable",
                    method="GET", path=f"{PREFIX}/designs/sample-home/preview.png", spec_section="8.9")

        # --- 密钥 ---
        rec.capture(client, group="flux", spec_id="068", slug="keys-get-empty", outcome="success",
                    method="GET", path=f"{PREFIX}/keys", spec_section="12.1")
        rec.capture(client, group="flux", spec_id="069", slug="keys-post", outcome="error-validation",
                    method="POST", path=f"{PREFIX}/keys",
                    json_body={"name": "缺密钥", "provider": "deepseek"}, spec_section="12.2")
        created_key = rec.capture(
            client, group="flux", spec_id="069", slug="keys-post", outcome="success",
            method="POST", path=f"{PREFIX}/keys",
            json_body={
                "name": "DeepSeek 测试钥",
                "provider": "deepseek",
                "base_url": "https://api.deepseek.com",
                "api_key": "sk-test-12345678",
                "models": ["deepseek-v4-pro"],
            },
            spec_section="12.2",
            notes="请求里的 api_key 已脱敏；响应只含 key_hint，不含明文。",
        )
        key_id = created_key.json()["data"]["id"]
        ids["key_id"] = key_id
        rec.capture(client, group="flux", spec_id="068", slug="keys-get", outcome="success",
                    method="GET", path=f"{PREFIX}/keys", spec_section="12.1")
        rec.capture(client, group="flux", spec_id="070", slug="key-patch", outcome="success",
                    method="PATCH", path=f"{PREFIX}/keys/{key_id}",
                    json_body={"enabled": False}, spec_section="12.3")
        rec.capture(client, group="flux", spec_id="070", slug="key-patch", outcome="error-not-found",
                    method="PATCH", path=f"{PREFIX}/keys/00000000-0000-4000-8000-000000000000",
                    json_body={"enabled": True}, spec_section="12.3")
        from flux.core.key_vault import probe as key_probe_mod
        async def _fake_probe_channel(*_a, **_k):
            return {
                "ok": True,
                "status": "ok",
                "message": "测试桩：连通性校验通过",
                "latency_ms": 12,
            }
        # 返回形状以实际函数为准；若签名不同，下面仍会走真实函数但由 TestClient 超时兜底
        original_probe = getattr(key_probe_mod, "probe_channel", None)
        try:
            if original_probe is not None:
                key_probe_mod.probe_channel = _fake_probe_channel  # type: ignore[assignment]
            # key_id 在上面已被停用，停用钥探测不走 probe_channel，返回 200 + key_disabled。
            rec.capture(client, group="flux", spec_id="072", slug="key-probe-post", outcome="success-key-disabled",
                        method="POST", path=f"{PREFIX}/keys/{key_id}/probe", json_body={},
                        spec_section="12.5",
                        notes="停用密钥直接 skipped=true / error_code=key_disabled，HTTP 仍为 200，不发起外网请求。")
            enabled_probe = client.post(
                f"{PREFIX}/keys",
                json={
                    "name": "探测用钥",
                    "provider": "deepseek",
                    "base_url": "https://api.deepseek.com",
                    "api_key": "sk-test-probe-key",
                    "models": ["deepseek-v4-pro"],
                },
            )
            rec.capture(client, group="flux", spec_id="072", slug="key-probe-post", outcome="success",
                        method="POST", path=f"{PREFIX}/keys/{enabled_probe.json()['data']['id']}/probe",
                        json_body={},
                        spec_section="12.5",
                        recording_mode="fastapi-testclient+probe-stub",
                        notes="未访问真实供应商；probe_channel 使用本地成功桩。")
        finally:
            if original_probe is not None:
                key_probe_mod.probe_channel = original_probe  # type: ignore[assignment]
        rec.capture(client, group="flux", spec_id="071", slug="key-delete", outcome="error-not-found",
                    method="DELETE", path=f"{PREFIX}/keys/00000000-0000-4000-8000-000000000000",
                    spec_section="12.4")
        # 另建一把再删，保留列表里的 enabled=false 那把也可以删
        extra_key = client.post(
            f"{PREFIX}/keys",
            json={
                "name": "临时钥",
                "provider": "openai",
                "base_url": "https://api.openai.com/v1",
                "api_key": "sk-test-abcdefgh",
                "models": ["gpt-4.1"],
            },
        )
        extra_id = extra_key.json()["data"]["id"]
        rec.capture(client, group="flux", spec_id="071", slug="key-delete", outcome="success",
                    method="DELETE", path=f"{PREFIX}/keys/{extra_id}", spec_section="12.4")

        # --- 连接器 ---
        rec.capture(client, group="flux", spec_id="073", slug="mcp-connectors-get", outcome="success",
                    method="GET", path=f"{PREFIX}/mcp-connectors", spec_section="13.1")
        container.mcp_connectors._prober = FakeProber(ok=False, error="拒绝连接")  # type: ignore[attr-defined]
        rec.capture(client, group="flux", spec_id="074", slug="mcp-connectors-post", outcome="error-probe",
                    method="POST", path=f"{PREFIX}/mcp-connectors",
                    json_body={"name": "坏连接", "url": "https://example.com/mcp"},
                    spec_section="13.2",
                    recording_mode="fastapi-testclient+fake-mcp-prober",
                    notes="用 FakeProber 模拟探活失败，不访问外部 MCP；预期 422 且不保存。")
        container.mcp_connectors._prober = FakeProber(ok=True)  # type: ignore[attr-defined]
        created_mcp = rec.capture(
            client, group="flux", spec_id="074", slug="mcp-connectors-post", outcome="success",
            method="POST", path=f"{PREFIX}/mcp-connectors",
            json_body={"name": "我的 MCP", "url": "https://example.com/mcp"},
            spec_section="13.2",
            recording_mode="fastapi-testclient+fake-mcp-prober",
            notes="探活用仓库测试同款 FakeProber，不访问外部 MCP。",
        )
        connector_id = created_mcp.json()["data"]["id"]
        ids["connector_id"] = connector_id
        rec.capture(client, group="flux", spec_id="075", slug="mcp-connector-probe-post", outcome="success",
                    method="POST", path=f"{PREFIX}/mcp-connectors/{connector_id}/probe",
                    json_body={}, spec_section="13.3",
                    recording_mode="fastapi-testclient+fake-mcp-prober")
        container.mcp_connectors._prober = FakeProber(ok=False, error="tools/list 不支持")  # type: ignore[attr-defined]
        rec.capture(client, group="flux", spec_id="075", slug="mcp-connector-probe-post", outcome="success-status-error",
                    method="POST", path=f"{PREFIX}/mcp-connectors/{connector_id}/probe",
                    json_body={}, spec_section="13.3",
                    recording_mode="fastapi-testclient+fake-mcp-prober",
                    notes="探活失败仍返回 HTTP 200，响应体 data.status=error（与现有测试一致），故文件名用 success-status-error。")
        rec.capture(client, group="flux", spec_id="076", slug="mcp-connector-delete", outcome="error-not-found",
                    method="DELETE", path=f"{PREFIX}/mcp-connectors/does-not-exist",
                    spec_section="13.3")
        rec.capture(client, group="flux", spec_id="076", slug="mcp-connector-delete", outcome="success",
                    method="DELETE", path=f"{PREFIX}/mcp-connectors/{connector_id}",
                    spec_section="13.3")

        # --- 订阅账号 / GitHub：只录不打外部 OAuth 的路径；登录成功用方法桩 ---
        rec.capture(client, group="flux", spec_id="059", slug="codex-account-get", outcome="success",
                    method="GET", path=f"{PREFIX}/codex-account", spec_section="11.1",
                    notes="未登录状态。home/binary 路径已脱敏。")
        rec.capture(client, group="flux", spec_id="061", slug="codex-login-get", outcome="error-not-found",
                    method="GET", path=f"{PREFIX}/codex-account/login/does-not-exist",
                    spec_section="11.1")
        rec.capture(client, group="flux", spec_id="062", slug="codex-logout-post", outcome="success",
                    method="POST", path=f"{PREFIX}/codex-account/logout", json_body={},
                    spec_section="11.1", notes="未登录时断开，记录当前服务端行为。")

        rec.capture(client, group="flux", spec_id="063", slug="claude-account-get", outcome="success",
                    method="GET", path=f"{PREFIX}/claude-account", spec_section="11.2")
        rec.capture(client, group="flux", spec_id="065", slug="claude-login-get", outcome="error-not-found",
                    method="GET", path=f"{PREFIX}/claude-account/login/does-not-exist",
                    spec_section="11.2")
        rec.capture(client, group="flux", spec_id="066", slug="claude-login-code-post", outcome="error-not-found",
                    method="POST", path=f"{PREFIX}/claude-account/login/does-not-exist/code",
                    json_body={"code": "example-code"}, spec_section="11.2")
        rec.capture(client, group="flux", spec_id="067", slug="claude-logout-post", outcome="success",
                    method="POST", path=f"{PREFIX}/claude-account/logout", json_body={},
                    spec_section="11.2")

        rec.capture(client, group="flux", spec_id="078", slug="github-status-get", outcome="success",
                    method="GET", path=f"{PREFIX}/github/status", spec_section="13.5")
        rec.capture(client, group="flux", spec_id="079", slug="github-oauth-start-post", outcome="success",
                    method="POST", path=f"{PREFIX}/github/oauth/start", json_body={},
                    spec_section="13.5",
                    notes="本地生成 state + PKCE 与授权 URL，不打开浏览器。")
        rec.capture(client, group="flux", spec_id="080", slug="github-oauth-callback-post", outcome="error",
                    method="POST", path=f"{PREFIX}/github/oauth/callback",
                    json_body={"code": "bad-code", "state": "bad-state"},
                    spec_section="13.5", notes="无效 code/state，不向 GitHub 换票成功。")
        rec.capture(client, group="flux", spec_id="081", slug="github-logout-post", outcome="success",
                    method="POST", path=f"{PREFIX}/github/logout", json_body={},
                    spec_section="13.5")

        # 订阅登录开始：用与官方测试相同的方法桩，避免访问 OpenAI / Anthropic
        from flux.core.agent_runtime.codex_account import CodexAccountService
        from flux.core.agent_runtime.claude_account import ClaudeAccountService

        async def fake_codex_start(self: CodexAccountService) -> dict[str, object]:
            return {
                "login_id": "codex-login-example",
                "status": "pending",
                "url": "https://auth.openai.com/codex/device",
                "code": "ABCD-EFGH",
                "message": "",
                "expires_in": 900,
            }

        def fake_codex_state(self: CodexAccountService, login_id: str) -> dict[str, object] | None:
            if login_id != "codex-login-example":
                return None
            return {
                "login_id": login_id,
                "status": "pending",
                "url": "https://auth.openai.com/codex/device",
                "code": "ABCD-EFGH",
                "message": "",
                "expires_in": 800,
            }

        async def fake_claude_start(self: ClaudeAccountService) -> dict[str, object]:
            return {
                "login_id": "claude-login-example",
                "status": "pending",
                "url": "https://claude.ai/oauth/authorize",
                "message": "请在浏览器完成授权后把授权码贴回来",
                "expires_in": 900,
            }

        original_codex_start = CodexAccountService.start_login
        original_codex_state = CodexAccountService.login_state
        original_claude_start = ClaudeAccountService.start_login
        try:
            CodexAccountService.start_login = fake_codex_start  # type: ignore[method-assign]
            CodexAccountService.login_state = fake_codex_state  # type: ignore[method-assign]
            ClaudeAccountService.start_login = fake_claude_start  # type: ignore[method-assign]
            rec.capture(client, group="flux", spec_id="060", slug="codex-login-post", outcome="success",
                        method="POST", path=f"{PREFIX}/codex-account/login", json_body={},
                        spec_section="11.1",
                        recording_mode="fastapi-testclient+service-stub",
                        notes="未访问 OpenAI；start_login 使用与 backend/tests/test_codex_account.py 相同形状的桩。")
            rec.capture(client, group="flux", spec_id="061", slug="codex-login-get", outcome="success",
                        method="GET", path=f"{PREFIX}/codex-account/login/codex-login-example",
                        spec_section="11.1", recording_mode="fastapi-testclient+service-stub")
            rec.capture(client, group="flux", spec_id="064", slug="claude-login-post", outcome="success",
                        method="POST", path=f"{PREFIX}/claude-account/login", json_body={},
                        spec_section="11.2",
                        recording_mode="fastapi-testclient+service-stub",
                        notes="未访问 Anthropic；start_login 为本地桩。")
        finally:
            CodexAccountService.start_login = original_codex_start  # type: ignore[method-assign]
            CodexAccountService.login_state = original_codex_state  # type: ignore[method-assign]
            ClaudeAccountService.start_login = original_claude_start  # type: ignore[method-assign]

        # 401：需要 auth_token + 转发头，否则 TestClient 走回环放行
        auth_tmp = tmp / "auth"
        auth_tmp.mkdir()
        auth_settings = test_settings(auth_tmp, auth_token=AUTH_TOKEN_FOR_401)
        create_schema(auth_settings)
        auth_app = create_app(auth_settings)
        with TestClient(auth_app) as auth_client:
            rec.capture(
                auth_client, group="flux", spec_id="012", slug="health-get", outcome="error-unauthenticated",
                method="GET", path=f"{PREFIX}/health", spec_section="4.1",
                headers={"X-Forwarded-For": "198.51.100.10", "Accept": "application/json"},
                notes="配置了 FLUX_AUTH_TOKEN 且带转发头，模拟非回环未带令牌，预期 401 unauthenticated。",
            )
            rec.capture(
                auth_client, group="flux", spec_id="012", slug="health-get", outcome="error-bad-token",
                method="GET", path=f"{PREFIX}/health", spec_section="4.1",
                headers={
                    "X-Forwarded-For": "198.51.100.10",
                    "Authorization": "Bearer wrong-token",
                    "Accept": "application/json",
                },
                notes="错误令牌与缺失令牌都是 401 unauthenticated，不区分原因。",
            )

    # 设计稿成功路径：MockTransport 顶替上游工作室（与 test_designs_api 相同做法）
    design_tmp = Path(tempfile.mkdtemp(prefix="qa01-design-"))
    design_settings = test_settings(design_tmp)
    create_schema(design_settings)

    async def fake_render(design, *, screen, scale, refresh, cache_dir):
        return (
            TINY_PNG,
            {"id": "screen-1", "name": "首页", "w": 390, "h": 844, "scale": scale},
        )

    original_render = designs_api.render_preview_png
    designs_api.render_preview_png = fake_render  # type: ignore[assignment]
    try:
        with make_design_client(design_settings, design_handler) as dclient:
            rec.capture(dclient, group="flux", spec_id="042", slug="design-get", outcome="success",
                        method="GET", path=f"{PREFIX}/designs/sample-home", spec_section="8.7",
                        recording_mode="fastapi-testclient+mocked-design-studio",
                        notes="上游设计工作室用 httpx.MockTransport 模拟，App 看到的仍是 Flux 信封。")
            rec.capture(dclient, group="flux", spec_id="042", slug="design-get", outcome="error-not-found",
                        method="GET", path=f"{PREFIX}/designs/missing-one", spec_section="8.7",
                        recording_mode="fastapi-testclient+mocked-design-studio")
            rec.capture(dclient, group="flux", spec_id="043", slug="design-put", outcome="success",
                        method="PUT", path=f"{PREFIX}/designs/sample-home",
                        json_body={"base_version": 3, "design": {"name": "示例设计稿", "screens": SAMPLE_DESIGN["screens"]}},
                        spec_section="8.8",
                        recording_mode="fastapi-testclient+mocked-design-studio")
            rec.capture(dclient, group="flux", spec_id="043", slug="design-put", outcome="error-conflict",
                        method="PUT", path=f"{PREFIX}/designs/conflict-one",
                        json_body={"base_version": 3, "design": {"screens": []}},
                        spec_section="8.8",
                        recording_mode="fastapi-testclient+mocked-design-studio")
            rec.capture(dclient, group="flux", spec_id="044", slug="design-preview-get", outcome="success",
                        method="GET", path=f"{PREFIX}/designs/sample-home/preview",
                        spec_section="8.9",
                        recording_mode="fastapi-testclient+mocked-design-studio",
                        notes="响应 data.html 为预览 HTML；过长时可能截断。")
            rec.capture(dclient, group="flux", spec_id="045", slug="design-preview-png-get", outcome="success",
                        method="GET", path=f"{PREFIX}/designs/sample-home/preview.png",
                        params={"screen": "screen-1"},
                        spec_section="8.9",
                        recording_mode="fastapi-testclient+mocked-design-studio",
                        notes="像素为测试用 1×1 PNG；render_preview_png 被替换，避免依赖本机 Chromium。")
    finally:
        designs_api.render_preview_png = original_render  # type: ignore[assignment]

    return ids


def write_cloud_shapes(rec: Recorder) -> None:
    """账号云不打生产。夹具来自 main App 客户端 DTO 与错误解析测试，仅作形状参考。"""
    recorded_at = rec.recorded_at
    baseline = rec.baseline
    section_notes = (
        "未对线上账号云做任何读写。形状来自 apps/mobile-controller/.../data/Account.kt "
        "与 CloudApiErrorTest；待有本地/测试账号云后再按同一脚本补录真实响应。"
    )
    cases = [
        {
            "spec_id": "001",
            "slug": "login-token-post",
            "outcome": "success-shape",
            "section": "3.1",
            "method": "POST",
            "path": "{cloud}/api/auth/login/token",
            "request": {"identifier": "user@example.com", "password": "<redacted>"},
            "status": 200,
            "body": {
                "access_token": "<redacted>",
                "refresh_token": "<redacted>",
                "expires_in": 1800,
                "user": {
                    "id": 1,
                    "email": "user@example.com",
                    "username": "example-user",
                    "display_name": "示例用户",
                },
            },
        },
        {
            "spec_id": "001",
            "slug": "login-token-post",
            "outcome": "error-shape",
            "section": "3.1",
            "method": "POST",
            "path": "{cloud}/api/auth/login/token",
            "request": {"identifier": "user@example.com", "password": "<redacted>"},
            "status": 401,
            "body": {"detail": "邮箱或密码不正确"},
        },
        {
            "spec_id": "002",
            "slug": "exchange-post",
            "outcome": "success-shape",
            "section": "3.2",
            "method": "POST",
            "path": "{cloud}/api/auth/exchange",
            "request": {"code": "<redacted>", "code_verifier": "<redacted>"},
            "status": 200,
            "body": {
                "access_token": "<redacted>",
                "refresh_token": "<redacted>",
                "expires_in": 1800,
                "user": {"id": 1, "email": "user@example.com", "username": "example-user", "display_name": "示例用户"},
            },
        },
        {
            "spec_id": "003",
            "slug": "token-refresh-post",
            "outcome": "success-shape",
            "section": "3.3",
            "method": "POST",
            "path": "{cloud}/api/auth/token",
            "request": {"refresh_token": "<redacted>"},
            "status": 200,
            "body": {
                "access_token": "<redacted>",
                "refresh_token": "<redacted>",
                "expires_in": 1800,
                "user": {"id": 1, "email": "user@example.com", "username": "example-user", "display_name": "示例用户"},
            },
        },
        {
            "spec_id": "003",
            "slug": "token-refresh-post",
            "outcome": "error-shape",
            "section": "3.3",
            "method": "POST",
            "path": "{cloud}/api/auth/token",
            "request": {"refresh_token": "<redacted>"},
            "status": 401,
            "body": {"detail": "刷新令牌无效或已过期"},
        },
        {
            "spec_id": "004",
            "slug": "devices-get",
            "outcome": "success-shape",
            "section": "3.4",
            "method": "GET",
            "path": "{cloud}/api/devices",
            "request": None,
            "status": 200,
            "body": [
                {
                    "device_id": "dev-example-001",
                    "name": "示例设备",
                    "platform": "linux",
                    "version": "0.9.19",
                    "status": "online",
                    "last_seen_at": "2026-12-01T17:00:00+00:00",
                }
            ],
            "notes": "客户端按 JSON 数组解码 DeviceInfo，不是 Flux 五段信封。",
        },
        {
            "spec_id": "004",
            "slug": "devices-get",
            "outcome": "error-shape",
            "section": "3.4",
            "method": "GET",
            "path": "{cloud}/api/devices",
            "request": None,
            "status": 401,
            "body": {"detail": "未登录或令牌已过期"},
        },
        # main 已有的注册 / 找回（审阅 C3），不是规格里另起的那套
        {
            "spec_id": "mail-status",
            "slug": "mail-status-get",
            "outcome": "success-shape",
            "section": "main C3",
            "method": "GET",
            "path": "{cloud}/api/auth/mail-status",
            "request": None,
            "status": 200,
            "body": {"enabled": True},
        },
        {
            "spec_id": "register-send-code",
            "slug": "register-send-code-post",
            "outcome": "success-shape",
            "section": "main C3",
            "method": "POST",
            "path": "{cloud}/api/auth/register/send-code",
            "request": {"email": "user@example.com"},
            "status": 200,
            "body": {"ok": True},
            "notes": "成功体以客户端不解析字段为准，这里只保留常见形状；以补录为准。",
        },
        {
            "spec_id": "register-send-code",
            "slug": "register-send-code-post",
            "outcome": "error-shape",
            "section": "main C3",
            "method": "POST",
            "path": "{cloud}/api/auth/register/send-code",
            "request": {"email": "user@example.com"},
            "status": 400,
            "body": {"detail": "验证码发送过于频繁，请稍后再试"},
        },
        {
            "spec_id": "register-token",
            "slug": "register-token-post",
            "outcome": "success-shape",
            "section": "main C3",
            "method": "POST",
            "path": "{cloud}/api/auth/register/token",
            "request": {
                "email": "user@example.com",
                "username": "example-user",
                "password": "<redacted>",
                "code": "<redacted>",
            },
            "status": 200,
            "body": {
                "access_token": "<redacted>",
                "refresh_token": "<redacted>",
                "expires_in": 1800,
                "user": {"id": 2, "email": "user@example.com", "username": "example-user", "display_name": "example-user"},
            },
        },
        {
            "spec_id": "register-token",
            "slug": "register-token-post",
            "outcome": "error-conflict-shape",
            "section": "main C3",
            "method": "POST",
            "path": "{cloud}/api/auth/register/token",
            "request": {
                "email": "user@example.com",
                "username": "example-user",
                "password": "<redacted>",
                "code": "<redacted>",
            },
            "status": 409,
            "body": {"detail": "该邮箱已被注册"},
            "notes": "错误文案来自 CloudApiErrorTest，不是线上录制。",
        },
        {
            "spec_id": "password-forgot",
            "slug": "password-forgot-post",
            "outcome": "success-shape",
            "section": "main C3",
            "method": "POST",
            "path": "{cloud}/api/auth/password/forgot",
            "request": {"email": "user@example.com"},
            "status": 200,
            "body": {"ok": True},
        },
        {
            "spec_id": "password-reset",
            "slug": "password-reset-post",
            "outcome": "success-shape",
            "section": "main C3",
            "method": "POST",
            "path": "{cloud}/api/auth/password/reset",
            "request": {"email": "user@example.com", "code": "<redacted>", "new_password": "<redacted>"},
            "status": 200,
            "body": {"message": "密码已重置"},
            "notes": "客户端只取响应原文作为提示，字段名以补录为准。",
        },
        {
            "spec_id": "password-reset",
            "slug": "password-reset-post",
            "outcome": "error-shape",
            "section": "main C3",
            "method": "POST",
            "path": "{cloud}/api/auth/password/reset",
            "request": {"email": "user@example.com", "code": "<redacted>", "new_password": "<redacted>"},
            "status": 400,
            "body": {"detail": "验证码无效或已过期"},
            "notes": "错误文案来自 CloudApiErrorTest。",
        },
        {
            "spec_id": "web-session",
            "slug": "web-session-post",
            "outcome": "success-shape",
            "section": "main C3",
            "method": "POST",
            "path": "{cloud}/api/auth/web-session",
            "request": {},
            "status": 200,
            "body": {"url": "https://flux.example.com/session?token=<redacted>", "expires_in": 300},
        },
    ]
    for case in cases:
        path = write_sample(
            group="cloud",
            spec_id=case["spec_id"],
            slug=case["slug"],
            outcome=case["outcome"],
            method=case["method"],
            path=case["path"],
            request_headers={"Accept": "application/json", "Content-Type": "application/json"},
            request_query={},
            request_body=case["request"],
            status=case["status"],
            response_headers={"content-type": "application/json"},
            response_body=case["body"],
            notes=case.get("notes") or section_notes,
            recording_mode="shape-from-client-dto",
            baseline=baseline,
            recorded_at=recorded_at,
            spec_section=case["section"],
        )
        rec.written.append(path)


def scan_for_leaks(root: Path) -> list[str]:
    forbidden = [
        AUTH_TOKEN_FOR_401,
        "sk-test-12345678",
        "sk-test-abcdefgh",
        "/home/box",
        "DEEPSEEK_API_KEY",
    ]
    leaks: list[str] = []
    for file in root.rglob("*"):
        if not file.is_file():
            continue
        if file.suffix not in {".json", ".md", ".txt", ".html"}:
            # 二进制跳过
            if file.suffix in {".png", ".bin"}:
                continue
        try:
            text = file.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for token in forbidden:
            if token in text:
                leaks.append(f"{file.relative_to(root)} contains {token}")
    return leaks


def main() -> int:
    SAMPLES_ROOT.mkdir(parents=True, exist_ok=True)
    # 只清空 Flux 样例，保留 samples/cloud（由 record_cloud_samples.py 单独重录）
    flux_dir = SAMPLES_ROOT / "flux"
    if flux_dir.exists():
        for old in flux_dir.rglob("*"):
            if old.is_file():
                old.unlink()
    baseline = git_baseline()
    recorded_at = now_iso()
    rec = Recorder(baseline, recorded_at)
    ids = record_flux(rec)
    ids.update(record_dsh_runtime(rec))
    # 账号云样例由 record_cloud_samples.py 在 /tmp 临时拷贝上录制；
    # 不在这里编造 /api/app/* 新接口的响应。
    leaks = scan_for_leaks(SAMPLES_ROOT)
    if leaks:
        print("LEAKS DETECTED:", file=sys.stderr)
        for item in leaks:
            print(" -", item, file=sys.stderr)
        return 1
    qa_root = SAMPLES_ROOT.parent
    files = [str(path.relative_to(qa_root)) for path in rec.written]
    # 二进制旁路（如预览 PNG）与 samples/cloud（由云脚本单独录制）一并编入清单，避免重录 Flux 时丢掉。
    for extra in sorted(SAMPLES_ROOT.rglob("*")):
        if not extra.is_file() or extra.suffix == ".json":
            continue
        rel = str(extra.relative_to(qa_root))
        if rel not in files:
            files.append(rel)
    for extra in sorted((SAMPLES_ROOT / "cloud").rglob("*") if (SAMPLES_ROOT / "cloud").exists() else []):
        if extra.is_file():
            rel = str(extra.relative_to(qa_root))
            if rel not in files:
                files.append(rel)
    manifest = {
        "package": "QA-01",
        "title": "接口样例录制（前半段）",
        "baseline": baseline,
        "recorded_at": recorded_at,
        "timezone": "Asia/Shanghai (UTC+8)",
        "sample_count": len(files),
        "seed_ids": ids,
        "files": files,
    }
    (SAMPLES_ROOT.parent / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"wrote {len(rec.written)} samples at {SAMPLES_ROOT}")
    import importlib.util

    checker = Path(__file__).resolve().parent / "check_sample_names.py"
    spec = importlib.util.spec_from_file_location("qa01_check_sample_names", checker)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"无法加载机械检查脚本：{checker}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    name_errors = module.check(SAMPLES_ROOT)
    if name_errors:
        print("FILENAME/STATUS MISMATCH:", file=sys.stderr)
        for item in name_errors:
            print(" -", item, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    # TestClient 在回环上调用时 Starlette 需要 request.client
    sys.exit(main())
