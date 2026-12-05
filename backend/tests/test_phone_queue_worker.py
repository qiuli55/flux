"""手机排队任务拉取器：用 httpx.MockTransport 顶替账号服务，不发起真实网络请求。

覆盖：空队列、完整流程、sha 校验、取消、租约失效、lease_busy、404 / 401 / 410、
网络退避、开关 / 退登 / 关机 release、幂等、日志与状态脱敏、执行器与本地 API。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from flux.api.v1.phone_queue import router as phone_queue_router
from flux.cloud.queue_worker import (
    SUPPORTED_KINDS,
    ExecutionContext,
    Material,
    PhoneQueueWorker,
    QueueResult,
)
from flux.errors import ProviderNotConfiguredError

DEVICE_ID = "device-0001"
DEVICE_TOKEN = "device-token-super-secret"
LEASE_TOKEN = "lease-token-super-secret"

DOC_SHA = hashlib.sha256(b"hello phone queue").hexdigest()


# ---------------------------------------------------------------------------
# 替身：账号服务 / 产物库 / 模型
# ---------------------------------------------------------------------------


def _task(**overrides: Any) -> dict[str, Any]:
    task = {
        "task_id": "task-0001",
        "kind": "create_doc",
        "title": "写一份周报",
        "params": {"prompt": "总结本周进展"},
        "status": "queued",
        "attempt": 0,
        "max_attempts": 3,
        "cancel_requested": False,
    }
    task.update(overrides)
    return task


def _blob(blob_id: str = "blob-0001", *, data: bytes = b"hello phone queue") -> dict[str, Any]:
    return {
        "blob_id": blob_id,
        "file_name": "notes.txt",
        "mime": "text/plain",
        "size_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
    }


class FakeAccountCloud:
    """最小 B 端：按路径后缀返回五段式信封，记录每个请求。"""

    def __init__(self) -> None:
        self.requests: list[SimpleNamespace] = []
        self.pending_count = 1
        self.pending_network_failures = 0
        self.task: dict[str, Any] | None = _task()
        self.blobs: list[dict[str, Any]] = [_blob()]
        self.blob_payloads: dict[str, bytes] = {"blob-0001": b"hello phone queue"}
        self.blob_header_shas: dict[str, str] = {}
        self.heartbeat_cancel_at: int | None = None
        self.heartbeat_lease_invalid_at: int | None = None
        self.overrides: dict[str, tuple[int, str]] = {}
        self.claim_override: tuple[int, str] | None = None
        self.release_calls = 0
        self.complete_calls = 0
        self.fail_calls = 0
        self.cancel_ack_calls = 0

    # -- 请求记录 ---------------------------------------------------------

    def _record(self, request: httpx.Request) -> None:
        body: Any = None
        if request.content:
            try:
                body = json.loads(request.content)
            except ValueError:
                body = request.content
        self.requests.append(
            SimpleNamespace(
                method=request.method,
                path=request.url.path,
                headers=dict(request.headers),
                body=body,
            )
        )

    def _matches(self, suffix: str) -> list[SimpleNamespace]:
        return [item for item in self.requests if item.path.endswith(suffix)]

    # -- 响应 -------------------------------------------------------------

    @staticmethod
    def _ok(data: Any, status_code: int = 200) -> httpx.Response:
        return httpx.Response(
            status_code,
            json={
                "success": True,
                "code": "ok",
                "message": "",
                "data": data,
                "metadata": {},
            },
        )

    @staticmethod
    def _error(status_code: int, code: str, message: str = "") -> httpx.Response:
        return httpx.Response(
            status_code,
            json={
                "success": False,
                "code": code,
                "message": message,
                "data": None,
                "metadata": {},
            },
        )

    def _override(self, name: str) -> httpx.Response | None:
        value = self.overrides.get(name)
        if value is None:
            return None
        status_code, code = value
        return self._error(status_code, code, "账号服务返回错误")

    def handle(self, request: httpx.Request) -> httpx.Response:
        self._record(request)
        path = request.url.path

        if path.endswith("/queue/pending"):
            override = self._override("pending")
            if override is not None:
                return override
            if self.pending_network_failures > 0:
                self.pending_network_failures -= 1
                raise httpx.ConnectError("boom", request=request)
            return self._ok(
                {
                    "count": self.pending_count,
                    "oldest_created_at": "2026-12-02T00:00:00Z",
                }
            )

        if path.endswith("/queue/claim"):
            if self.claim_override is not None:
                status_code, code = self.claim_override
                return self._error(status_code, code, "账号服务返回错误")
            if self.pending_count <= 0 or self.task is None:
                return self._ok(
                    {"task": None, "lease_token": None, "lease_expires_at": None, "blobs": []}
                )
            return self._ok(
                {
                    "task": self.task,
                    "lease_token": LEASE_TOKEN,
                    "lease_expires_at": "2026-12-02T00:02:00Z",
                    "blobs": self.blobs,
                }
            )

        if "/blobs/" in path:
            override = self._override("blobs")
            if override is not None:
                return override
            blob_id = path.rsplit("/", 1)[-1]
            payload = self.blob_payloads.get(blob_id, b"")
            sha = self.blob_header_shas.get(blob_id, hashlib.sha256(payload).hexdigest())
            return httpx.Response(200, content=payload, headers={"X-Blob-Sha256": sha})

        if path.endswith("/heartbeat"):
            override = self._override("heartbeat")
            if override is not None:
                return override
            call = len(self._matches("/heartbeat"))
            invalid_at = self.heartbeat_lease_invalid_at
            if invalid_at is not None and call >= invalid_at:
                return self._error(409, "lease_invalid", "租约已过期")
            cancel_at = self.heartbeat_cancel_at
            cancel = cancel_at is not None and call >= cancel_at
            return self._ok(
                {
                    "task": self.task,
                    "lease_expires_at": "2026-12-02T00:02:00Z",
                    "cancel_requested": cancel,
                }
            )

        if path.endswith("/start"):
            override = self._override("start")
            if override is not None:
                return override
            return self._ok({"task": self.task})

        if path.endswith("/complete"):
            self.complete_calls += 1
            override = self._override("complete")
            if override is not None:
                return override
            return self._ok({"task": self.task, "result": {}})

        if path.endswith("/fail"):
            self.fail_calls += 1
            override = self._override("fail")
            if override is not None:
                return override
            return self._ok({"task": self.task})

        if path.endswith("/release"):
            self.release_calls += 1
            override = self._override("release")
            if override is not None:
                return override
            return self._ok({"task": self.task})

        if path.endswith("/cancel-ack"):
            self.cancel_ack_calls += 1
            override = self._override("cancel-ack")
            if override is not None:
                return override
            return self._ok({"task": self.task})

        return self._error(404, "not_found", "未知路径")


class FakeArtifact:
    def __init__(self, type: str, title: str, content: str, meta: dict[str, Any]) -> None:
        self.id = uuid.uuid4()
        self.type = type
        self.title = title
        self.content = content
        self.meta = meta


class FakeArtifacts:
    """产物库替身：记录创建 / 删除，供回滚与幂等断言。"""

    def __init__(self) -> None:
        self.items: list[FakeArtifact] = []
        self.created: list[dict[str, Any]] = []
        self.deleted: list[str] = []

    async def create(self, **kwargs: Any) -> FakeArtifact:
        self.created.append(kwargs)
        artifact = FakeArtifact(
            type=str(kwargs.get("type") or ""),
            title=str(kwargs.get("title") or "未命名"),
            content=str(kwargs.get("content") or ""),
            meta=dict(kwargs.get("meta") or {}),
        )
        self.items.append(artifact)
        return artifact

    async def delete(self, artifact_id: Any) -> None:
        self.deleted.append(str(artifact_id))
        self.items = [item for item in self.items if str(item.id) != str(artifact_id)]

    async def list(self) -> list[FakeArtifact]:
        return list(self.items)


class FakeRouter:
    def __init__(self, content: str = "生成内容", *, exc: Exception | None = None) -> None:
        self.content = content
        self.exc = exc
        self.calls: list[list[Any]] = []

    async def chat(self, messages: list[Any], **kwargs: Any) -> SimpleNamespace:
        self.calls.append(messages)
        if self.exc is not None:
            raise self.exc
        return SimpleNamespace(content=self.content)


def _make_worker(
    settings,
    tmp_path: Path,
    cloud: FakeAccountCloud,
    *,
    executors: dict[str, Any] | None = None,
    artifacts: FakeArtifacts | None = None,
    router: FakeRouter | None = None,
    heartbeat_interval: float = 30.0,
) -> tuple[PhoneQueueWorker, FakeArtifacts, FakeRouter]:
    credentials = tmp_path / "device-credentials"
    credentials.write_text(
        f"FLUX_DEVICE_ID={DEVICE_ID}\nFLUX_DEVICE_TOKEN={DEVICE_TOKEN}\n",
        encoding="utf-8",
    )
    worker_settings = settings.model_copy(
        update={
            "cloud_base_url": "https://cloud.example.test",
            "device_credentials_file": str(credentials),
            "phone_queue_state_file": str(tmp_path / "phone-queue.json"),
            "phone_queue_enabled": True,
        }
    )
    artifacts = artifacts or FakeArtifacts()
    router = router or FakeRouter()
    worker = PhoneQueueWorker(
        worker_settings,
        artifacts,  # type: ignore[arg-type]
        router,  # type: ignore[arg-type]
        executors=executors,
        client_factory=lambda: httpx.AsyncClient(transport=httpx.MockTransport(cloud.handle)),
        heartbeat_interval=heartbeat_interval,
    )
    return worker, artifacts, router


def _quick_executor(record: list[Any]) -> Any:
    async def execute(task, materials, ctx):
        record.append((task.get("task_id"), [item.file_name for item in materials]))
        ctx.report("generate", 60)
        return QueueResult("artifact-result", "手机任务结果", "artifact/artifact-result")

    return execute


def _blocking_executor(started: asyncio.Event, artifacts: FakeArtifacts) -> Any:
    async def execute(task, materials, ctx):
        artifact = await artifacts.create(
            type="doc",
            title="进行中的产物",
            content="half done",
            meta={"source": "phone_queue", "queue_task_id": task.get("task_id")},
        )
        ctx.track_artifact(str(artifact.id))
        ctx.report("save", 80)
        started.set()
        await asyncio.sleep(10)
        return QueueResult(str(artifact.id), "进行中的产物", f"artifact/{artifact.id}")

    return execute


# ---------------------------------------------------------------------------
# 拉取与执行流程
# ---------------------------------------------------------------------------


async def test_empty_queue_does_not_claim(settings, tmp_path) -> None:
    cloud = FakeAccountCloud()
    cloud.pending_count = 0
    worker, _, _ = _make_worker(
        settings, tmp_path, cloud, executors={"create_doc": _quick_executor([])}
    )
    delay = await worker.poll_once()
    assert delay == 60.0
    assert [item.path.rsplit("/", 1)[-1] for item in cloud.requests] == ["pending"]
    assert worker.status()["phase"] == "idle"
    await worker.aclose()


async def test_full_flow_claims_downloads_starts_heartbeats_and_completes(
    settings, tmp_path
) -> None:
    cloud = FakeAccountCloud()
    executed: list[Any] = []
    worker, _, _ = _make_worker(
        settings, tmp_path, cloud, executors={"create_doc": _quick_executor(executed)}
    )
    delay = await worker.poll_once()

    assert delay == 0.0
    names = [item.path.rsplit("/", 1)[-1] for item in cloud.requests]
    assert names == ["pending", "claim", "blob-0001", "start", "heartbeat", "complete"]
    # claim 只声明本机真正支持的类型
    claim = cloud._matches("/claim")[0]
    assert claim.body == {"kinds": list(worker.supported_kinds), "max": 1}
    assert set(claim.body["kinds"]) <= set(SUPPORTED_KINDS)
    assert claim.body["kinds"] == ["create_doc"]
    assert claim.headers["authorization"] == f"Bearer {DEVICE_TOKEN}"
    for item in cloud.requests:
        if item.body and isinstance(item.body, dict) and "result" in item.body:
            assert item.headers["x-flux-lease"] == LEASE_TOKEN
    for item in (
        cloud._matches("/blobs/blob-0001")
        + cloud._matches("/start")
        + cloud._matches("/heartbeat")
        + cloud._matches("/complete")
    ):
        assert item.headers["x-flux-lease"] == LEASE_TOKEN
    assert executed == [("task-0001", ["notes.txt"])]
    complete = cloud._matches("/complete")[0]
    assert complete.body == {
        "result": {
            "artifact_id": "artifact-result",
            "title": "手机任务结果",
            "route": "artifact/artifact-result",
        }
    }
    assert worker.status()["phase"] == "idle"
    await worker.aclose()


async def test_sha256_mismatch_fails_without_start(settings, tmp_path) -> None:
    cloud = FakeAccountCloud()
    cloud.blob_payloads["blob-0001"] = b"tampered"
    executed: list[Any] = []
    worker, _, _ = _make_worker(
        settings, tmp_path, cloud, executors={"create_doc": _quick_executor(executed)}
    )
    await worker.poll_once()

    fail = cloud._matches("/fail")[0]
    assert fail.body["error_code"] == "blob_sha256_mismatch"
    assert fail.body["retryable"] is True
    assert not cloud._matches("/start")
    assert executed == []
    await worker.aclose()


async def test_blob_header_sha_must_also_match(settings, tmp_path) -> None:
    cloud = FakeAccountCloud()
    cloud.blob_header_shas["blob-0001"] = "0" * 64
    worker, _, _ = _make_worker(
        settings, tmp_path, cloud, executors={"create_doc": _quick_executor([])}
    )
    await worker.poll_once()

    assert cloud._matches("/fail")[0].body["error_code"] == "blob_sha256_mismatch"
    assert not cloud._matches("/start")
    await worker.aclose()


async def test_cancel_request_stops_execution_rolls_back_and_acks(settings, tmp_path) -> None:
    cloud = FakeAccountCloud()
    cloud.heartbeat_cancel_at = 3
    artifacts = FakeArtifacts()
    started = asyncio.Event()
    worker, _, _ = _make_worker(
        settings,
        tmp_path,
        cloud,
        executors={"create_doc": _blocking_executor(started, artifacts)},
        artifacts=artifacts,
        heartbeat_interval=0.01,
    )
    await asyncio.wait_for(worker.poll_once(), timeout=5)

    assert started.is_set()
    assert cloud.cancel_ack_calls == 1
    assert cloud.complete_calls == 0
    assert cloud.fail_calls == 0
    assert artifacts.deleted  # 已建但未 complete 的产物被回滚
    await worker.aclose()


async def test_lease_invalid_heartbeat_stops_without_complete_or_fail(settings, tmp_path) -> None:
    cloud = FakeAccountCloud()
    cloud.heartbeat_lease_invalid_at = 2
    artifacts = FakeArtifacts()
    started = asyncio.Event()
    worker, _, _ = _make_worker(
        settings,
        tmp_path,
        cloud,
        executors={"create_doc": _blocking_executor(started, artifacts)},
        artifacts=artifacts,
        heartbeat_interval=0.01,
    )
    await asyncio.wait_for(worker.poll_once(), timeout=5)

    assert cloud.complete_calls == 0
    assert cloud.fail_calls == 0
    assert cloud.cancel_ack_calls == 0
    assert artifacts.deleted
    await worker.aclose()


async def test_lease_invalid_on_complete_rolls_back_result(settings, tmp_path) -> None:
    cloud = FakeAccountCloud()
    cloud.overrides["complete"] = (409, "lease_invalid")
    artifacts = FakeArtifacts()

    async def execute(task, materials, ctx):
        artifact = await artifacts.create(
            type="doc",
            title="已生成但未提交",
            content="内容",
            meta={"source": "phone_queue", "queue_task_id": task.get("task_id")},
        )
        ctx.track_artifact(str(artifact.id))
        return QueueResult(str(artifact.id), "已生成但未提交", f"artifact/{artifact.id}")

    worker, _, _ = _make_worker(
        settings,
        tmp_path,
        cloud,
        executors={"create_doc": execute},
        artifacts=artifacts,
    )
    await worker.poll_once()

    assert cloud.fail_calls == 0
    # 产物已被回滚（列表里不再有它）
    assert len(artifacts.deleted) == 1
    assert artifacts.items == []
    assert worker.status()["phase"] == "idle"
    await worker.aclose()


async def test_invalid_state_transition_discards_lease(settings, tmp_path) -> None:
    cloud = FakeAccountCloud()
    cloud.overrides["start"] = (409, "invalid_state_transition")
    worker, _, _ = _make_worker(
        settings, tmp_path, cloud, executors={"create_doc": _quick_executor([])}
    )
    delay = await worker.poll_once()

    assert delay == 0.0
    assert not cloud._matches("/complete")
    assert not cloud._matches("/fail")
    assert worker.status()["phase"] == "idle"
    await worker.aclose()


async def test_task_not_found_is_discarded(settings, tmp_path) -> None:
    cloud = FakeAccountCloud()
    cloud.overrides["start"] = (404, "not_found")
    worker, _, _ = _make_worker(
        settings, tmp_path, cloud, executors={"create_doc": _quick_executor([])}
    )
    await worker.poll_once()
    assert not cloud._matches("/complete")
    assert not cloud._matches("/fail")
    await worker.aclose()


async def test_lease_busy_waits_for_lease_expiry(settings, tmp_path) -> None:
    cloud = FakeAccountCloud()
    cloud.claim_override = (409, "lease_busy")
    worker, _, _ = _make_worker(
        settings, tmp_path, cloud, executors={"create_doc": _quick_executor([])}
    )
    delay = await worker.poll_once()

    assert delay == 130.0
    assert len(cloud._matches("/claim")) == 1  # 不死循环
    assert "租约" in worker.status()["last_error"]
    await worker.aclose()


async def test_device_token_invalid_pauses_without_backoff(settings, tmp_path) -> None:
    cloud = FakeAccountCloud()
    cloud.overrides["pending"] = (401, "unauthenticated")
    worker, _, _ = _make_worker(
        settings, tmp_path, cloud, executors={"create_doc": _quick_executor([])}
    )

    first = await worker.poll_once()
    second = await worker.poll_once()
    assert first == second == 60.0  # 不按网络失败越退越久
    assert not cloud._matches("/claim")
    status = worker.status()
    assert status["phase"] == "unauthorized"
    assert status["last_error"] == "设备令牌无效" or "设备令牌无效" in status["last_error"]
    assert DEVICE_TOKEN not in json.dumps(status, ensure_ascii=False)
    await worker.aclose()


async def test_expired_material_fails_non_retryable(settings, tmp_path) -> None:
    cloud = FakeAccountCloud()
    cloud.overrides["blobs"] = (410, "attachment_expired")
    worker, _, _ = _make_worker(
        settings, tmp_path, cloud, executors={"create_doc": _quick_executor([])}
    )
    await worker.poll_once()

    fail = cloud._matches("/fail")[0]
    assert fail.body["error_code"] == "attachment_expired"
    assert fail.body["retryable"] is False
    assert not cloud._matches("/start")
    await worker.aclose()


async def test_network_failures_back_off_then_reset(settings, tmp_path) -> None:
    cloud = FakeAccountCloud()
    cloud.pending_network_failures = 99
    worker, _, _ = _make_worker(
        settings, tmp_path, cloud, executors={"create_doc": _quick_executor([])}
    )

    delays = [await worker.poll_once() for _ in range(5)]
    assert delays == [60.0, 120.0, 240.0, 300.0, 300.0]

    # 成功一次后复位
    cloud.pending_network_failures = 0
    cloud.pending_count = 0
    assert await worker.poll_once() == 60.0
    cloud.pending_network_failures = 1
    assert await worker.poll_once() == 60.0
    await worker.aclose()


async def test_no_supported_kinds_never_calls_claim(settings, tmp_path) -> None:
    cloud = FakeAccountCloud()
    cloud.pending_count = 5
    worker, _, _ = _make_worker(settings, tmp_path, cloud, executors={})
    delay = await worker.poll_once()

    assert delay == 60.0
    assert not cloud._matches("/claim")
    assert worker.status()["supported_kinds"] == []
    await worker.aclose()


async def test_unsupported_kind_is_failed_without_download(settings, tmp_path) -> None:
    cloud = FakeAccountCloud()
    cloud.task = _task(kind="organize")
    worker, _, _ = _make_worker(
        settings, tmp_path, cloud, executors={"create_doc": _quick_executor([])}
    )
    await worker.poll_once()

    fail = cloud._matches("/fail")[0]
    assert fail.body["error_code"] == "unsupported_kind"
    assert fail.body["retryable"] is False
    assert not cloud._matches("/blobs/blob-0001")
    assert not cloud._matches("/start")
    await worker.aclose()


async def test_repeat_claim_completes_cached_result_without_executor(settings, tmp_path) -> None:
    cloud = FakeAccountCloud()
    cloud.pending_count = 1
    executed: list[Any] = []
    worker, _, _ = _make_worker(
        settings, tmp_path, cloud, executors={"create_doc": _quick_executor(executed)}
    )

    await worker.poll_once()
    await worker.poll_once()

    assert executed == [("task-0001", ["notes.txt"])]
    assert cloud.complete_calls == 2
    assert len(cloud._matches("/blobs/blob-0001")) == 1
    await worker.aclose()


async def test_artifact_meta_finds_existing_result_when_state_is_lost(settings, tmp_path) -> None:
    cloud = FakeAccountCloud()
    artifacts = FakeArtifacts()
    existing = FakeArtifact(
        "doc", "旧结果", "内容", {"source": "phone_queue", "queue_task_id": "task-0001"}
    )
    artifacts.items.append(existing)
    executed: list[Any] = []
    worker, _, _ = _make_worker(
        settings,
        tmp_path,
        cloud,
        executors={"create_doc": _quick_executor(executed)},
        artifacts=artifacts,
    )
    await worker.poll_once()

    assert executed == []
    assert cloud._matches("/complete")[0].body["result"]["artifact_id"] == str(existing.id)
    await worker.aclose()


async def test_switch_off_releases_running_task_and_stops_polling(settings, tmp_path) -> None:
    cloud = FakeAccountCloud()
    artifacts = FakeArtifacts()
    started = asyncio.Event()
    worker, _, _ = _make_worker(
        settings,
        tmp_path,
        cloud,
        executors={"create_doc": _blocking_executor(started, artifacts)},
        artifacts=artifacts,
        heartbeat_interval=30,
    )
    poll = asyncio.create_task(worker.poll_once())
    await asyncio.wait_for(started.wait(), timeout=5)

    status = await worker.set_enabled(False)
    await asyncio.wait_for(poll, timeout=5)

    assert status["enabled"] is False
    assert status["phase"] == "disabled"
    assert cloud.release_calls == 1
    assert cloud.complete_calls == 0
    assert artifacts.deleted

    before = len(cloud.requests)
    assert await worker.poll_once() == 60.0
    assert len(cloud.requests) == before  # 关闭后不再拉取
    assert json.loads((tmp_path / "phone-queue.json").read_text())["enabled"] is False
    await worker.aclose()


async def test_logout_releases_and_login_resumes(settings, tmp_path) -> None:
    cloud = FakeAccountCloud()
    artifacts = FakeArtifacts()
    started = asyncio.Event()
    worker, _, _ = _make_worker(
        settings,
        tmp_path,
        cloud,
        executors={"create_doc": _blocking_executor(started, artifacts)},
        artifacts=artifacts,
    )
    poll = asyncio.create_task(worker.poll_once())
    await asyncio.wait_for(started.wait(), timeout=5)
    await worker.on_logout()
    await asyncio.wait_for(poll, timeout=5)

    assert cloud.release_calls == 1
    assert worker.status()["phase"] == "logged_out"
    before = len(cloud.requests)
    await worker.poll_once()
    assert len(cloud.requests) == before

    worker.on_login()
    cloud.task = None
    cloud.pending_count = 0
    assert await worker.poll_once() == 60.0
    assert len(cloud.requests) > before
    await worker.aclose()


async def test_shutdown_releases_running_task(settings, tmp_path) -> None:
    cloud = FakeAccountCloud()
    artifacts = FakeArtifacts()
    started = asyncio.Event()
    worker, _, _ = _make_worker(
        settings,
        tmp_path,
        cloud,
        executors={"create_doc": _blocking_executor(started, artifacts)},
        artifacts=artifacts,
    )
    poll = asyncio.create_task(worker.poll_once())
    await asyncio.wait_for(started.wait(), timeout=5)
    await worker.shutdown()
    await asyncio.wait_for(poll, timeout=5)

    assert cloud.release_calls == 1
    assert artifacts.deleted


async def test_logs_and_status_never_contain_tokens(settings, tmp_path, caplog) -> None:
    cloud = FakeAccountCloud()
    worker, _, _ = _make_worker(
        settings, tmp_path, cloud, executors={"create_doc": _quick_executor([])}
    )
    caplog.set_level("DEBUG")
    await worker.poll_once()

    status = json.dumps(worker.status(), ensure_ascii=False)
    for text in (caplog.text, status):
        assert DEVICE_TOKEN not in text
        assert LEASE_TOKEN not in text
    await worker.aclose()


# ---------------------------------------------------------------------------
# 默认执行器：create_doc / create_page
# ---------------------------------------------------------------------------


def _materials(tmp_path: Path) -> list[Material]:
    path = tmp_path / "notes.txt"
    path.write_text("素材正文：这是一段参考材料。", encoding="utf-8")
    return [
        Material(
            blob_id="blob-0001",
            file_name="notes.txt",
            mime="text/plain",
            size_bytes=path.stat().st_size,
            path=path,
        )
    ]


async def test_create_doc_executor_saves_artifact_with_queue_meta(settings, tmp_path) -> None:
    cloud = FakeAccountCloud()
    router = FakeRouter("# 周报\n\n本周完成了排队任务。")
    artifacts = FakeArtifacts()
    worker, _, _ = _make_worker(settings, tmp_path, cloud, artifacts=artifacts, router=router)
    ctx = ExecutionContext(task_id="task-0001")
    result = await worker.execute("create_doc", _task(), _materials(tmp_path), ctx)

    assert artifacts.created[0]["type"] == "doc"
    assert artifacts.created[0]["meta"] == {
        "source": "phone_queue",
        "queue_task_id": "task-0001",
    }
    assert result.route == f"artifact/{artifacts.items[0].id}"
    assert "素材正文" in router.calls[0][-1].content
    assert "总结本周进展" in router.calls[0][-1].content
    assert ctx.progress == 85
    await worker.aclose()


async def test_create_page_executor_strips_fence_and_saves_page(settings, tmp_path) -> None:
    cloud = FakeAccountCloud()
    router = FakeRouter(
        "```html\n<!doctype html><html><head><title>页面</title></head>"
        "<body>你好</body></html>\n```"
    )
    artifacts = FakeArtifacts()
    worker, _, _ = _make_worker(settings, tmp_path, cloud, artifacts=artifacts, router=router)
    ctx = ExecutionContext(task_id="task-0001")
    result = await worker.execute("create_page", _task(kind="create_page", title="做一页"), [], ctx)

    assert artifacts.created[0]["type"] == "page"
    content = artifacts.created[0]["content"]
    assert content.startswith("<!doctype html>")
    assert not content.startswith("```")
    assert artifacts.created[0]["meta"]["queue_task_id"] == "task-0001"
    assert result.route.startswith("artifact/")
    await worker.aclose()


async def test_model_not_configured_maps_to_model_unavailable(settings, tmp_path) -> None:
    cloud = FakeAccountCloud()
    router = FakeRouter(exc=ProviderNotConfiguredError("未配置模型供应商"))
    worker, _, _ = _make_worker(settings, tmp_path, cloud, router=router)
    await worker.poll_once()

    fail = cloud._matches("/fail")[0]
    assert fail.body["error_code"] == "model_unavailable"
    assert fail.body["retryable"] is True
    await worker.aclose()


# ---------------------------------------------------------------------------
# 本地 API
# ---------------------------------------------------------------------------


class _FakeContainer:
    def __init__(self, worker: PhoneQueueWorker) -> None:
        self.phone_queue = worker


def _api_client(worker: PhoneQueueWorker) -> TestClient:
    app = FastAPI()
    app.include_router(phone_queue_router, prefix="/api/v1")
    app.state.container = _FakeContainer(worker)
    return TestClient(app)


async def test_phone_queue_api_status_settings_and_poll(settings, tmp_path) -> None:
    cloud = FakeAccountCloud()
    cloud.pending_count = 0
    worker, _, _ = _make_worker(
        settings, tmp_path, cloud, executors={"create_doc": _quick_executor([])}
    )
    client = _api_client(worker)

    status = client.get("/api/v1/phone-queue/status")
    assert status.status_code == 200
    body = status.json()
    assert body["success"] is True
    assert body["data"]["enabled"] is True
    assert body["data"]["supported_kinds"] == ["create_doc"]
    assert DEVICE_TOKEN not in status.text

    disabled = client.put("/api/v1/phone-queue/settings", json={"enabled": False})
    assert disabled.json()["data"]["enabled"] is False
    assert json.loads((tmp_path / "phone-queue.json").read_text())["enabled"] is False

    enabled = client.put("/api/v1/phone-queue/settings", json={"enabled": True})
    assert enabled.json()["data"]["enabled"] is True

    poll = client.post("/api/v1/phone-queue/poll")
    assert poll.status_code == 200
    assert poll.json()["data"]["phase"] == "idle"
    assert cloud._matches("/pending")
    client.close()
    await worker.aclose()


async def test_phone_queue_api_hides_tokens(settings, tmp_path) -> None:
    cloud = FakeAccountCloud()
    cloud.overrides["pending"] = (401, "unauthenticated")
    worker, _, _ = _make_worker(
        settings, tmp_path, cloud, executors={"create_doc": _quick_executor([])}
    )
    await worker.poll_once()
    client = _api_client(worker)
    response = client.get("/api/v1/phone-queue/status")

    assert response.status_code == 200
    assert response.json()["data"]["phase"] == "unauthorized"
    for secret in (DEVICE_TOKEN, LEASE_TOKEN):
        assert secret not in response.text
    client.close()
    await worker.aclose()
