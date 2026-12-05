"""手机排队任务的本机拉取执行器（账号云 `/api/app/device/{id}/queue/*`）。

手机在电脑离线时把整理 / 创作任务和素材暂存到账号服务；本模块用**设备令牌**
（`/etc/flux-device-credentials`，不是账号云登录态）领取任务、下载素材、在本机
用平台模型通道执行，再回传结果。

只支持本机真正有能力执行的两类任务：

- ``create_doc``：生成 Markdown 文档，落 ``artifacts`` 表的 ``doc``。
- ``create_page``：生成单文件 HTML 页面，落 ``artifacts`` 表的 ``page``。

``organize``（对应 BE-08）在 main 上不存在，``create_design`` 需要 Luma 的智能体
循环（本地只有建空白稿的接口），所以本机不声明、也不假装能处理这两类；万一
旧租约把任务送过来，直接 ``fail(error_code=unsupported_kind, retryable=false)``。

安全约束：设备令牌与 ``lease_token`` 只放在内存对象里，绝不写日志、异常文本、
状态接口或前端。日志最多带 ``device_id`` 与 ``task_id``。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import tempfile
import time
from collections.abc import Awaitable, Callable, Mapping
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

import httpx

from flux.cloud.memory_sync import DeviceCredentials, load_device_credentials
from flux.core.model_gateway.base import ChatMessage
from flux.errors import ProviderError, ValidationError
from flux.logging import get_logger

if TYPE_CHECKING:
    from flux.config import Settings
    from flux.core.artifacts.repository import ArtifactRepository
    from flux.core.model_gateway.router import ModelRouter

logger = get_logger(__name__)

#: 本机真正能执行、会在 claim 里声明的任务类型（顺序即声明顺序）。
SUPPORTED_KINDS: tuple[str, ...] = ("create_doc", "create_page")
#: 账号服务白名单里存在、但本机没有能力执行的任务类型。
UNSUPPORTED_KINDS: tuple[str, ...] = ("organize", "create_design")

#: 空闲轮询间隔（秒）。
IDLE_INTERVAL = 60.0
#: 领取时遇到 ``lease_busy``：等旧租约自然过期后重试（租期 120 秒）。
LEASE_BUSY_RETRY = 130.0
#: 网络失败退避：60 → 120 → 240 → 300（封顶）。
BACKOFF_START = 60.0
BACKOFF_MAX = 300.0
#: 执行期间心跳间隔（秒）。
HEARTBEAT_INTERVAL = 30.0
#: 关闭 / 退登时等待 release 的上限（秒）。
SHUTDOWN_RELEASE_TIMEOUT = 3.0
#: 单次 HTTP 超时（秒）。
HTTP_TIMEOUT = 20.0
#: fail 的错误文案上限（字符）。
MAX_ERROR_MESSAGE = 200
#: 单个文本素材注入提示词的最大字符数。
MAX_MATERIAL_CHARS = 20_000
#: 全部素材注入提示词的总字符上限（一个任务最多 5 份素材）。
MAX_MATERIAL_TOTAL_CHARS = 60_000
#: 本地结果缓存的保留条数（超出按插入顺序淘汰）。
MAX_CACHED_RESULTS = 500

_TEXT_MIMES = {
    "application/json",
    "application/xml",
    "application/yaml",
    "application/x-yaml",
    "application/x-ndjson",
}
_TEXT_SUFFIXES = {
    ".md",
    ".markdown",
    ".txt",
    ".json",
    ".jsonl",
    ".csv",
    ".tsv",
    ".yaml",
    ".yml",
    ".xml",
    ".html",
    ".htm",
    ".log",
}

_PARAM_KEYS = ("prompt", "instructions", "instruction", "text", "description", "content", "query")

_ERROR_MESSAGES = {
    "unsupported_kind": "本机不支持这类任务",
    "model_unavailable": "本机模型未配置或不可用",
    "provider_unavailable": "模型服务暂时不可用",
    "internal_error": "处理任务时出现内部错误",
    "attachment_expired": "任务素材已过期",
    "blob_sha256_mismatch": "素材校验失败",
    "network_error": "网络连接失败",
}


# ---------------------------------------------------------------------------
# 数据对象
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class QueueResult:
    """要回传给账号服务的结果路由。"""

    artifact_id: str
    title: str
    route: str

    def payload(self) -> dict[str, str]:
        return {
            "artifact_id": self.artifact_id,
            "title": self.title,
            "route": self.route,
        }


@dataclass(frozen=True)
class Material:
    """已下载到临时目录的一份素材。"""

    blob_id: str
    file_name: str
    mime: str
    size_bytes: int
    path: Path

    def read_text(self) -> str | None:
        mime = (self.mime or "").lower()
        suffix = self.path.suffix.lower()
        is_text = mime.startswith("text/") or mime in _TEXT_MIMES or suffix in _TEXT_SUFFIXES
        if not is_text:
            return None
        try:
            value = self.path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None
        return value[:MAX_MATERIAL_CHARS]


@dataclass
class ExecutionContext:
    """执行器与 worker 之间的进度 / 取消 / 回滚通道。"""

    task_id: str
    stage: str = "read"
    progress: int = 5
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    lease_invalid_event: asyncio.Event = field(default_factory=asyncio.Event)
    #: 执行器创建、但尚未 complete 的产物；取消 / 失败 / release 时删除。
    created_artifacts: list[str] = field(default_factory=list)

    def report(self, stage: str, progress: int) -> None:
        self.stage = str(stage or self.stage)
        self.progress = max(0, min(100, int(progress)))

    def track_artifact(self, artifact_id: str) -> None:
        value = str(artifact_id or "")
        if value and value not in self.created_artifacts:
            self.created_artifacts.append(value)


#: 执行器签名：任务对象、已下载素材、执行上下文 → 结果。
Executor = Callable[
    [Mapping[str, Any], list[Material], ExecutionContext],
    Awaitable[QueueResult],
]


@dataclass
class _Lease:
    task_id: str
    token: str = field(repr=False)
    kind: str = ""
    title: str = ""


# ---------------------------------------------------------------------------
# 本地状态文件（开关 + task_id → result）
# ---------------------------------------------------------------------------


class PhoneQueueStateStore:
    """一个 JSON 小文件：``{"enabled": bool, "results": {task_id: result}}``。

    不引入数据库迁移；写入用临时文件 + 原子替换，损坏时退回默认值。
    """

    def __init__(self, path: Path, *, default_enabled: bool = True) -> None:
        self._path = Path(path)
        self._default_enabled = bool(default_enabled)
        self._enabled = self._default_enabled
        self._results: dict[str, dict[str, str]] = {}
        self._load()

    @property
    def path(self) -> Path:
        return self._path

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        self._save()

    def get_result(self, task_id: str) -> QueueResult | None:
        raw = self._results.get(str(task_id))
        if not isinstance(raw, dict):
            return None
        artifact_id = str(raw.get("artifact_id") or "")
        if not artifact_id:
            return None
        return QueueResult(
            artifact_id=artifact_id,
            title=str(raw.get("title") or ""),
            route=str(raw.get("route") or f"artifact/{artifact_id}"),
        )

    def put_result(self, task_id: str, result: QueueResult) -> None:
        key = str(task_id)
        self._results[key] = result.payload()
        while len(self._results) > MAX_CACHED_RESULTS:
            self._results.pop(next(iter(self._results)))
        self._save()

    def remove_result(self, task_id: str) -> None:
        if self._results.pop(str(task_id), None) is not None:
            self._save()

    def _load(self) -> None:
        try:
            raw = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return
        except OSError as exc:
            logger.warning("读取手机排队状态失败 %s: %s", self._path, exc)
            return
        try:
            payload = json.loads(raw)
        except (TypeError, ValueError):
            logger.warning("手机排队状态文件不是合法 JSON，按默认值处理")
            return
        if not isinstance(payload, dict):
            return
        enabled = payload.get("enabled")
        if isinstance(enabled, bool):
            self._enabled = enabled
        results = payload.get("results")
        if isinstance(results, dict):
            self._results = {
                str(key): value for key, value in results.items() if isinstance(value, dict)
            }

    def _save(self) -> None:
        payload = {"enabled": self._enabled, "results": self._results}
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_name(self._path.name + ".tmp")
            tmp.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            os.replace(tmp, self._path)
        except OSError as exc:  # 状态落盘失败不能影响任务执行
            logger.warning("保存手机排队状态失败 %s: %s", self._path, exc)


class QueueApiError(Exception):
    """账号服务返回的业务错误。"""

    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message or code)
        self.status_code = status_code
        self.code = code or ""
        self.message = message or ""

    @property
    def is_lease_invalid(self) -> bool:
        return self.status_code == 409 and self.code == "lease_invalid"

    @property
    def is_lease_busy(self) -> bool:
        return self.status_code == 409 and self.code == "lease_busy"

    @property
    def is_invalid_state(self) -> bool:
        return self.status_code == 409 and self.code == "invalid_state_transition"


class QueueNetworkError(QueueApiError):
    """连接错误、超时或 5xx：按网络失败做指数退避。"""

    def __init__(self, message: str = "网络连接失败") -> None:
        super().__init__(0, "network_error", message)


# ---------------------------------------------------------------------------
# Worker
# ---------------------------------------------------------------------------


class PhoneQueueWorker:
    """后台领取并执行手机排队任务；由 Container 持有、lifespan 启停。"""

    def __init__(
        self,
        settings: Settings,
        artifacts: ArtifactRepository,
        router: ModelRouter,
        *,
        credentials_path: Path | None = None,
        state_path: Path | None = None,
        executors: Mapping[str, Executor] | None = None,
        client_factory: Callable[[], httpx.AsyncClient] | None = None,
        sleep: Callable[[float], Awaitable[None]] | None = None,
        time_fn: Callable[[], float] | None = None,
        heartbeat_interval: float = HEARTBEAT_INTERVAL,
        idle_interval: float = IDLE_INTERVAL,
        lease_busy_retry: float = LEASE_BUSY_RETRY,
        backoff_start: float = BACKOFF_START,
        backoff_max: float = BACKOFF_MAX,
        shutdown_timeout: float = SHUTDOWN_RELEASE_TIMEOUT,
    ) -> None:
        self._settings = settings
        self._artifacts = artifacts
        self._router = router
        self._credentials_path = credentials_path or settings.device_credentials_path
        self._store = PhoneQueueStateStore(
            state_path or settings.phone_queue_state_path,
            default_enabled=settings.phone_queue_enabled,
        )
        self._executors: dict[str, Executor] = (
            dict(executors) if executors is not None else self._build_default_executors()
        )
        self._client_factory = client_factory
        self._http_client: httpx.AsyncClient | None = None
        self._sleep = sleep
        self._time_fn = time_fn or time.time
        self._heartbeat_interval = heartbeat_interval
        self._idle_interval = idle_interval
        self._lease_busy_retry = lease_busy_retry
        self._backoff_start = backoff_start
        self._backoff_max = backoff_max
        self._shutdown_timeout = shutdown_timeout

        self._enabled = self._store.enabled
        self._logged_out = False
        self._phase = "idle" if self._enabled else "disabled"
        self._has_credentials = False
        self._device_id = ""
        self._current: dict[str, Any] | None = None
        self._last_error = ""
        self._last_poll_at: str | None = None
        self._next_poll_at: str | None = None
        self._last_delay = self._idle_interval
        self._backoff_step = 0
        self._backoff_delay = 0.0

        self._lease: _Lease | None = None
        self._poll_lock = asyncio.Lock()
        self._wake = asyncio.Event()
        self._abort_event = asyncio.Event()
        self._release_requested = False
        self._stopping = False
        self._loop_task: asyncio.Task[None] | None = None

    # ------------------------------------------------------------- 生命周期

    @property
    def supported_kinds(self) -> tuple[str, ...]:
        return tuple(kind for kind in SUPPORTED_KINDS if kind in self._executors)

    @property
    def enabled(self) -> bool:
        return self._enabled

    def start(self) -> asyncio.Task[None]:
        """启动后台循环（幂等）。"""
        if self._loop_task is None or self._loop_task.done():
            self._stopping = False
            self._loop_task = asyncio.create_task(self._run_loop(), name="phone-queue")
        return self._loop_task

    async def shutdown(self) -> None:
        """先 release 当前租约（最多 3 秒），再取消后台循环并释放连接。"""
        self._stopping = True
        self._release_requested = True
        self._abort_event.set()
        self._wake.set()
        await self._drain_poll(self._shutdown_timeout)
        if self._lease is not None:
            await self._release_lease_with_timeout(self._lease, self._shutdown_timeout)
            self._lease = None
        task = self._loop_task
        self._loop_task = None
        if task is not None and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        await self.aclose()

    async def aclose(self) -> None:
        client = self._http_client
        self._http_client = None
        if client is not None:
            with suppress(Exception):
                await client.aclose()

    # ------------------------------------------------------------- 开关 / 登录

    async def set_enabled(self, enabled: bool) -> dict[str, Any]:
        """打开 / 关闭「接受手机排队任务」；关闭时先取消执行并 release。"""
        enabled = bool(enabled)
        self._enabled = enabled
        self._store.set_enabled(enabled)
        if enabled:
            self._release_requested = False
            self._abort_event.clear()
            if not self._logged_out:
                self._phase = "idle"
            self._wake.set()
            return self.status()
        self._release_requested = True
        self._abort_event.set()
        self._wake.set()
        await self._drain_poll(self._shutdown_timeout)
        if self._lease is not None:
            await self._release_lease_with_timeout(self._lease, self._shutdown_timeout)
            self._lease = None
        self._phase = "disabled"
        return self.status()

    async def on_logout(self) -> None:
        """用户退出账号云：暂停拉取，并让执行中的任务走 release。"""
        self._logged_out = True
        self._release_requested = True
        self._abort_event.set()
        self._wake.set()
        await self._drain_poll(self._shutdown_timeout)
        if self._lease is not None:
            await self._release_lease_with_timeout(self._lease, self._shutdown_timeout)
            self._lease = None
        self._phase = "logged_out"

    def on_login(self) -> None:
        """重新登录账号云：恢复拉取。"""
        self._logged_out = False
        self._release_requested = False
        self._abort_event.clear()
        if self._enabled:
            self._phase = "idle"
        self._wake.set()

    async def poll_now(self) -> float:
        """「立即处理」：后台循环在跑就唤醒它，否则同步跑一轮。

        返回本轮之后建议的等待秒数（测试与状态展示用）。
        """
        loop_running = self._loop_task is not None and not self._loop_task.done()
        if loop_running:
            self._wake.set()
            return self._last_delay
        return await self.poll_once()

    # ------------------------------------------------------------- 状态

    def status(self) -> dict[str, Any]:
        running = (
            self._loop_task is not None
            and not self._loop_task.done()
            and self._enabled
            and not self._logged_out
        )
        return {
            "enabled": self._enabled,
            "running": running,
            "has_credentials": self._has_credentials,
            "device_id": self._device_id,
            "phase": self._phase,
            "current": dict(self._current) if self._current else None,
            "last_error": self._last_error,
            "last_poll_at": self._last_poll_at,
            "next_poll_at": self._next_poll_at,
            "supported_kinds": list(self.supported_kinds),
            "unsupported_kinds": [
                kind for kind in UNSUPPORTED_KINDS if kind not in self._executors
            ],
        }

    # ------------------------------------------------------------- 主循环

    async def _run_loop(self) -> None:
        while not self._stopping:
            try:
                delay = await self.poll_once()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - 后台循环不能因单轮异常退出
                logger.warning("手机排队任务轮询异常", exc_info=True)
                delay = self._next_backoff()
                self._phase = "backoff"
            if self._stopping:
                break
            await self._wait(delay)

    async def poll_once(self) -> float:
        """跑一轮：pending → 必要时 claim → 执行；返回下一轮等待秒数。"""
        async with self._poll_lock:
            try:
                delay = await self._poll_once()
            except asyncio.CancelledError:
                raise
            except QueueNetworkError as exc:
                self._phase = "backoff"
                self._last_error = self._safe_text(exc.message or "网络连接失败")
                delay = self._next_backoff()
            except Exception as exc:  # noqa: BLE001 - 单轮失败不能拖垮循环
                logger.warning("手机排队任务处理失败", exc_info=True)
                self._last_error = self._safe_text(str(exc) or "处理任务时出现内部错误")
                self._phase = "backoff"
                delay = self._next_backoff()
            self._last_delay = delay
            self._next_poll_at = self._iso(self._time_fn() + delay)
            return delay

    async def _poll_once(self) -> float:
        if not self._enabled:
            self._phase = "disabled"
            return self._idle_interval
        if self._logged_out:
            self._phase = "logged_out"
            return self._idle_interval
        creds = self._load_credentials()
        if creds is None:
            self._has_credentials = False
            self._device_id = ""
            self._phase = "no_credentials"
            return self._idle_interval
        self._has_credentials = True
        self._device_id = creds.device_id
        if not self.supported_kinds:
            # B 端 kinds 为空 = 全部类型，所以本地没有可执行类型时绝不能调 claim。
            self._phase = "idle"
            self._last_error = "本机没有可处理的手机任务类型"
            return self._idle_interval

        self._phase = "polling"
        try:
            summary = await self._request(creds, "GET", "/pending")
        except QueueApiError as exc:
            return self._handle_poll_error(exc)
        self._reset_backoff()
        self._last_poll_at = self._iso(self._time_fn())
        count = 0
        if isinstance(summary, dict):
            try:
                count = int(summary.get("count") or 0)
            except (TypeError, ValueError):
                count = 0
        if count <= 0:
            self._phase = "idle"
            self._last_error = ""
            return self._idle_interval

        try:
            claim = await self._request(
                creds,
                "POST",
                "/claim",
                body={"kinds": list(self.supported_kinds), "max": 1},
            )
        except QueueApiError as exc:
            return self._handle_poll_error(exc)

        task = claim.get("task") if isinstance(claim, dict) else None
        if not isinstance(task, dict) or not task.get("task_id"):
            self._phase = "idle"
            self._last_error = ""
            return self._idle_interval
        lease_token = str(claim.get("lease_token") or "")
        if not lease_token:
            logger.warning("账号服务 claim 未返回租约令牌，丢弃本轮")
            self._phase = "idle"
            self._last_error = "账号服务返回的租约无效"
            return self._idle_interval
        blobs = claim.get("blobs")
        return await self._run_task(
            creds,
            task,
            lease_token,
            [item for item in blobs if isinstance(item, dict)] if isinstance(blobs, list) else [],
        )

    def _handle_poll_error(self, exc: QueueApiError) -> float:
        if isinstance(exc, QueueNetworkError):
            raise exc
        if exc.status_code == 401:
            self._phase = "unauthorized"
            self._last_error = "设备令牌无效"
            return self._idle_interval
        if exc.is_lease_busy:
            self._phase = "idle"
            self._last_error = "本机已有未结束的排队任务，等待租约超时"
            return self._lease_busy_retry
        if exc.status_code == 404:
            self._phase = "idle"
            self._last_error = "设备未注册或已被移除"
            return self._idle_interval
        self._phase = "idle"
        self._last_error = self._safe_text(exc.message or "账号服务返回错误")
        return self._idle_interval

    # ------------------------------------------------------------- 任务执行

    async def _run_task(
        self,
        creds: DeviceCredentials,
        task: Mapping[str, Any],
        lease_token: str,
        blobs: list[dict[str, Any]],
    ) -> float:
        task_id = str(task.get("task_id") or "")
        kind = str(task.get("kind") or "")
        title = str(task.get("title") or "")
        params = task.get("params") if isinstance(task.get("params"), dict) else {}
        lease = _Lease(task_id=task_id, token=lease_token, kind=kind, title=title)
        self._lease = lease
        self._phase = "downloading"
        self._set_current(task_id, kind, title, "read", 0)
        logger.info(
            "领取手机排队任务 task_id=%s kind=%s device_id=%s",
            task_id,
            kind,
            creds.device_id,
        )

        ctx = ExecutionContext(task_id=task_id)
        tmpdir = Path(tempfile.mkdtemp(prefix="flux-phone-queue-"))
        heartbeat = asyncio.create_task(self._heartbeat_loop(creds, lease, ctx))
        try:
            if self._abort_event.is_set():
                await self._finalize_release(creds, lease, ctx)
                return 0.0
            if kind not in self._executors:
                await self._finalize_fail(creds, lease, ctx, "unsupported_kind", False)
                return 0.0

            existing = await self._lookup_existing_result(task_id)
            if existing is not None:
                logger.info("手机任务已有本地结果，直接 complete task_id=%s", task_id)
                await self._finalize_complete(creds, lease, existing)
                return 0.0

            downloaded = await self._download_materials(creds, lease, blobs, tmpdir, ctx)
            if downloaded is None:
                if self._abort_event.is_set():
                    await self._finalize_release(creds, lease, ctx)
                elif ctx.cancel_event.is_set():
                    await self._finalize_cancel(creds, lease, ctx)
                elif ctx.lease_invalid_event.is_set():
                    await self._finalize_lease_lost(lease, ctx)
                return 0.0
            if self._abort_event.is_set():
                await self._finalize_release(creds, lease, ctx)
                return 0.0
            if ctx.cancel_event.is_set():
                await self._finalize_cancel(creds, lease, ctx)
                return 0.0
            if ctx.lease_invalid_event.is_set():
                await self._finalize_lease_lost(lease, ctx)
                return 0.0

            self._phase = "running"
            try:
                await self._request(creds, "POST", f"/tasks/{task_id}/start", lease=lease_token)
            except QueueApiError as exc:
                return await self._handle_task_error(exc, creds, lease, ctx)
            ctx.report("read", 25)
            self._update_current(ctx)
            if await self._heartbeat_once(creds, lease, ctx):
                ctx.cancel_event.set()
            if self._abort_event.is_set():
                await self._finalize_release(creds, lease, ctx)
                return 0.0
            if ctx.cancel_event.is_set():
                await self._finalize_cancel(creds, lease, ctx)
                return 0.0
            if ctx.lease_invalid_event.is_set():
                await self._finalize_lease_lost(lease, ctx)
                return 0.0

            result = await self._run_executor(kind, task, params, downloaded, ctx)
            if result is None:
                if self._abort_event.is_set():
                    await self._finalize_release(creds, lease, ctx)
                elif ctx.cancel_event.is_set():
                    await self._finalize_cancel(creds, lease, ctx)
                else:
                    await self._finalize_lease_lost(lease, ctx)
                return 0.0
            # 执行刚结束时才到达的取消 / 租约失效也以服务端为准：先回滚，不再 complete。
            if ctx.cancel_event.is_set():
                await self._finalize_cancel(creds, lease, ctx)
                return 0.0
            if ctx.lease_invalid_event.is_set():
                await self._finalize_lease_lost(lease, ctx)
                return 0.0
            self._store.put_result(task_id, result)
            await self._finalize_complete(creds, lease, result)
            return 0.0
        except QueueNetworkError:
            self._drop_lease()
            raise
        except QueueApiError as exc:
            return await self._handle_task_error(exc, creds, lease, ctx)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - 执行器异常统一转 fail
            # 只记异常类型：模型 / 网络异常的正文可能混入供应商密钥样式的内容。
            logger.warning(
                "手机排队任务执行失败 task_id=%s error=%s",
                task_id,
                type(exc).__name__,
            )
            code, retryable = self._map_executor_error(exc)
            await self._finalize_fail(creds, lease, ctx, code, retryable)
            return 0.0
        finally:
            heartbeat.cancel()
            with suppress(asyncio.CancelledError):
                await heartbeat
            shutil.rmtree(tmpdir, ignore_errors=True)
            self._lease = None
            self._current = None

    async def _download_materials(
        self,
        creds: DeviceCredentials,
        lease: _Lease,
        blobs: list[dict[str, Any]],
        tmpdir: Path,
        ctx: ExecutionContext,
    ) -> list[Material] | None:
        """下载全部素材并逐个核对 sha256；失败时已按协议上报，返回 None。"""
        materials: list[Material] = []
        for index, blob in enumerate(blobs):
            if ctx.cancel_event.is_set() or ctx.lease_invalid_event.is_set():
                return None
            blob_id = str(blob.get("blob_id") or "")
            if not blob_id:
                continue
            expected = str(blob.get("sha256") or "").strip().lower()
            try:
                data, header_sha = await self._download_blob(creds, lease, blob_id)
            except QueueApiError as exc:
                if exc.code == "attachment_expired" or exc.status_code == 410:
                    await self._finalize_fail(creds, lease, ctx, "attachment_expired", False)
                    return None
                raise
            actual = hashlib.sha256(data).hexdigest()
            if not expected or not header_sha or actual != expected or actual != header_sha:
                logger.warning("手机任务素材校验失败 task_id=%s blob_id=%s", lease.task_id, blob_id)
                await self._finalize_fail(creds, lease, ctx, "blob_sha256_mismatch", True)
                return None
            file_name = _safe_name(str(blob.get("file_name") or "attachment"))
            path = tmpdir / f"{index}-{blob_id[:8]}-{file_name}"
            try:
                path.write_bytes(data)
            except OSError:
                await self._finalize_fail(creds, lease, ctx, "internal_error", True)
                return None
            materials.append(
                Material(
                    blob_id=blob_id,
                    file_name=file_name,
                    mime=str(blob.get("mime") or ""),
                    size_bytes=len(data),
                    path=path,
                )
            )
        ctx.report("read", 20)
        self._update_current(ctx)
        return materials

    async def _run_executor(
        self,
        kind: str,
        task: Mapping[str, Any],
        params: Mapping[str, Any],
        materials: list[Material],
        ctx: ExecutionContext,
    ) -> QueueResult | None:
        executor = self._executors.get(kind)
        if executor is None:
            return None
        enriched: dict[str, Any] = dict(task)
        enriched["params"] = dict(params)
        exec_task = asyncio.create_task(executor(enriched, materials, ctx))
        watchers = [
            asyncio.create_task(ctx.cancel_event.wait()),
            asyncio.create_task(ctx.lease_invalid_event.wait()),
            asyncio.create_task(self._abort_event.wait()),
        ]
        try:
            await asyncio.wait({exec_task, *watchers}, return_when=asyncio.FIRST_COMPLETED)
            if exec_task.done():
                return exec_task.result()
            exec_task.cancel()
            with suppress(asyncio.CancelledError):
                await exec_task
            return None
        finally:
            for watcher in watchers:
                watcher.cancel()
            await asyncio.gather(*watchers, return_exceptions=True)

    # ------------------------------------------------------------- 心跳

    async def _heartbeat_loop(
        self, creds: DeviceCredentials, lease: _Lease, ctx: ExecutionContext
    ) -> None:
        while True:
            await asyncio.sleep(self._heartbeat_interval)
            try:
                cancel = await self._heartbeat_once(creds, lease, ctx)
            except QueueNetworkError as exc:
                self._last_error = self._safe_text(exc.message or "网络连接失败")
                continue
            except QueueApiError as exc:
                if exc.status_code == 401:
                    self._phase = "unauthorized"
                if exc.is_lease_invalid or exc.is_invalid_state or exc.status_code in {401, 404}:
                    ctx.lease_invalid_event.set()
                return
            except Exception:  # noqa: BLE001 - 心跳异常不能反过来打断执行
                logger.warning("手机任务心跳异常 task_id=%s", lease.task_id, exc_info=True)
                return
            if cancel:
                ctx.cancel_event.set()

    async def _heartbeat_once(
        self, creds: DeviceCredentials, lease: _Lease, ctx: ExecutionContext
    ) -> bool:
        data = await self._request(
            creds,
            "POST",
            f"/tasks/{lease.task_id}/heartbeat",
            body={"stage": ctx.stage, "progress": ctx.progress},
            lease=lease.token,
        )
        self._update_current(ctx)
        return bool(isinstance(data, dict) and data.get("cancel_requested"))

    # ------------------------------------------------------------- 终态处理

    async def _finalize_complete(
        self, creds: DeviceCredentials, lease: _Lease, result: QueueResult
    ) -> None:
        try:
            await self._request(
                creds,
                "POST",
                f"/tasks/{lease.task_id}/complete",
                body={"result": result.payload()},
                lease=lease.token,
            )
        except QueueNetworkError:
            # 结果已落本地状态；服务端若没收到，下次重新领取会直接 complete。
            self._drop_lease()
            raise
        except QueueApiError as exc:
            if exc.is_invalid_state:
                # 任务已被完成（可能由另一台电脑），视为结束。
                logger.info("手机任务已被完成 task_id=%s", lease.task_id)
                self._phase = "idle"
            elif exc.is_lease_invalid or exc.status_code == 404:
                await self._rollback_artifacts([result.artifact_id])
                self._store.remove_result(lease.task_id)
                self._phase = "idle"
                self._last_error = "任务租约已失效，已放弃本机结果"
            elif exc.status_code == 401:
                self._phase = "unauthorized"
                self._last_error = "设备令牌无效"
            else:
                await self._rollback_artifacts([result.artifact_id])
                self._store.remove_result(lease.task_id)
                self._phase = "idle"
                self._last_error = self._safe_text(exc.message or "提交任务结果失败")
            self._drop_lease()
            return
        self._last_error = ""
        self._phase = "idle"
        self._drop_lease()

    async def _finalize_fail(
        self,
        creds: DeviceCredentials,
        lease: _Lease,
        ctx: ExecutionContext,
        error_code: str,
        retryable: bool,
    ) -> None:
        await self._rollback(ctx)
        self._store.remove_result(lease.task_id)
        message = _ERROR_MESSAGES.get(error_code, "处理任务时出现内部错误")
        try:
            await self._request(
                creds,
                "POST",
                f"/tasks/{lease.task_id}/fail",
                body={
                    "error_code": error_code,
                    "error_message": self._safe_text(message)[:MAX_ERROR_MESSAGE],
                    "retryable": bool(retryable),
                },
                lease=lease.token,
            )
        except QueueNetworkError:
            self._drop_lease()
            raise
        except QueueApiError as exc:
            self._last_error = self._safe_text(exc.message or "上报任务失败时出错")
        else:
            self._last_error = message
        self._phase = "idle"
        self._drop_lease()

    async def _finalize_cancel(
        self, creds: DeviceCredentials, lease: _Lease, ctx: ExecutionContext
    ) -> None:
        self._phase = "cancelling"
        await self._rollback(ctx)
        self._store.remove_result(lease.task_id)
        try:
            await self._request(
                creds,
                "POST",
                f"/tasks/{lease.task_id}/cancel-ack",
                body={"note": "本机已停止执行"},
                lease=lease.token,
            )
        except QueueNetworkError:
            self._drop_lease()
            raise
        except QueueApiError as exc:
            self._last_error = self._safe_text(exc.message or "确认取消时出错")
        self._phase = "idle"
        self._drop_lease()

    async def _finalize_lease_lost(self, lease: _Lease, ctx: ExecutionContext) -> None:
        """租约失效：回滚未完成写入、丢弃租约，不再调 complete / fail。"""
        await self._rollback(ctx)
        self._store.remove_result(lease.task_id)
        self._phase = "idle"
        self._last_error = "任务租约已失效"
        self._drop_lease()

    async def _finalize_release(
        self, creds: DeviceCredentials, lease: _Lease, ctx: ExecutionContext
    ) -> None:
        await self._rollback(ctx)
        self._store.remove_result(lease.task_id)
        self._phase = "paused"
        try:
            await self._request(creds, "POST", f"/tasks/{lease.task_id}/release", lease=lease.token)
        except QueueNetworkError:
            self._drop_lease()
            raise
        except QueueApiError as exc:
            self._last_error = self._safe_text(exc.message or "交还任务时出错")
        self._drop_lease()

    async def _handle_task_error(
        self,
        exc: QueueApiError,
        creds: DeviceCredentials,
        lease: _Lease,
        ctx: ExecutionContext,
    ) -> float:
        if isinstance(exc, QueueNetworkError):
            self._drop_lease()
            raise exc
        if exc.status_code == 401:
            self._phase = "unauthorized"
            self._last_error = "设备令牌无效"
            self._drop_lease()
            return self._idle_interval
        if exc.is_lease_invalid or exc.is_invalid_state or exc.status_code == 404:
            # 租约失效 / 状态已变 / 任务不存在：立即停止本地执行、回滚、丢弃租约，
            # 不再调 complete / fail。
            await self._rollback(ctx)
            self._store.remove_result(lease.task_id)
            self._phase = "idle"
            self._last_error = "任务租约已失效" if exc.is_lease_invalid else "任务状态已变化"
            self._drop_lease()
            return 0.0
        if exc.code == "attachment_expired" or exc.status_code == 410:
            await self._finalize_fail(creds, lease, ctx, "attachment_expired", False)
            return 0.0
        self._last_error = self._safe_text(exc.message or "账号服务返回错误")
        await self._finalize_fail(creds, lease, ctx, "internal_error", True)
        return 0.0

    def _map_executor_error(self, exc: Exception) -> tuple[str, bool]:
        if isinstance(exc, ProviderError):
            return "provider_unavailable", True
        if isinstance(exc, ValidationError):
            return "internal_error", False
        name = type(exc).__name__
        if name in {"ProviderNotConfiguredError", "ConfigurationError"}:
            return "model_unavailable", True
        return "internal_error", True

    # ------------------------------------------------------------- 幂等

    async def _lookup_existing_result(self, task_id: str) -> QueueResult | None:
        cached = self._store.get_result(task_id)
        if cached is not None:
            return cached
        try:
            artifacts = await self._artifacts.list()
        except Exception:  # noqa: BLE001 - 查旧产物失败时退回重新生成
            return None
        for artifact in artifacts:
            meta = getattr(artifact, "meta", None) or {}
            if not isinstance(meta, dict) or meta.get("queue_task_id") != task_id:
                continue
            artifact_id = str(getattr(artifact, "id", "") or "")
            if not artifact_id:
                continue
            title = str(getattr(artifact, "title", "") or "")
            result = QueueResult(
                artifact_id=artifact_id, title=title, route=f"artifact/{artifact_id}"
            )
            self._store.put_result(task_id, result)
            return result
        return None

    # ------------------------------------------------------------- 回滚

    async def _rollback(self, ctx: ExecutionContext) -> None:
        await self._rollback_artifacts(list(ctx.created_artifacts))
        ctx.created_artifacts.clear()

    async def _rollback_artifacts(self, artifact_ids: list[str]) -> None:
        for artifact_id in artifact_ids:
            try:
                await self._artifacts.delete(artifact_id)
            except Exception:  # noqa: BLE001 - 回滚失败只记日志，不能阻断后续
                logger.warning("回滚未完成的手机任务产物失败 artifact_id=%s", artifact_id)

    # ------------------------------------------------------------- HTTP

    def _load_credentials(self) -> DeviceCredentials | None:
        return load_device_credentials(self._credentials_path)

    def _client(self) -> httpx.AsyncClient:
        if self._http_client is None:
            if self._client_factory is not None:
                self._http_client = self._client_factory()
            else:
                self._http_client = httpx.AsyncClient(timeout=HTTP_TIMEOUT)
        return self._http_client

    def _url(self, device_id: str, suffix: str) -> str:
        base = (self._settings.cloud_base_url or "").rstrip("/")
        device = quote(str(device_id), safe="")
        return f"{base}/api/app/device/{device}/queue{suffix}"

    def _headers(self, creds: DeviceCredentials, lease: str | None) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {creds.token}", "Accept": "application/json"}
        if lease:
            headers["X-Flux-Lease"] = lease
        return headers

    async def _request(
        self,
        creds: DeviceCredentials,
        method: str,
        suffix: str,
        *,
        body: dict[str, Any] | None = None,
        lease: str | None = None,
    ) -> Any:
        kwargs: dict[str, Any] = {"headers": self._headers(creds, lease)}
        if body is not None:
            kwargs["json"] = body
        try:
            response = await self._client().request(
                method, self._url(creds.device_id, suffix), **kwargs
            )
        except (httpx.HTTPError, OSError) as exc:
            raise QueueNetworkError("网络连接失败") from exc
        if response.status_code >= 500:
            raise QueueNetworkError(f"账号服务暂时不可用（HTTP {response.status_code}）")
        if response.status_code >= 400:
            raise self._api_error(response)
        try:
            payload = response.json()
        except ValueError as exc:
            raise QueueApiError(0, "bad_response", "账号服务返回了无法解析的响应") from exc
        if not isinstance(payload, dict) or payload.get("success") is False:
            code = str(payload.get("code") or "") if isinstance(payload, dict) else ""
            message = str(payload.get("message") or "") if isinstance(payload, dict) else ""
            raise QueueApiError(response.status_code, code, message)
        return payload.get("data")

    async def _download_blob(
        self, creds: DeviceCredentials, lease: _Lease, blob_id: str
    ) -> tuple[bytes, str]:
        url = self._url(
            creds.device_id,
            f"/tasks/{quote(lease.task_id, safe='')}/blobs/{quote(blob_id, safe='')}",
        )
        try:
            response = await self._client().get(url, headers=self._headers(creds, lease.token))
        except (httpx.HTTPError, OSError) as exc:
            raise QueueNetworkError("下载任务素材失败") from exc
        if response.status_code >= 500:
            raise QueueNetworkError(f"账号服务暂时不可用（HTTP {response.status_code}）")
        if response.status_code >= 400:
            raise self._api_error(response)
        header_sha = (response.headers.get("X-Blob-Sha256") or "").strip().lower()
        return response.content, header_sha

    @staticmethod
    def _api_error(response: httpx.Response) -> QueueApiError:
        code = ""
        message = ""
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if isinstance(payload, dict):
            code = str(payload.get("code") or "")
            message = str(payload.get("message") or "")
        if response.status_code == 409 and code == "lease_busy":
            return QueueApiError(409, "lease_busy", message or "本机已有未结束的租约")
        return QueueApiError(response.status_code, code, message)

    # ------------------------------------------------------------- 工具

    async def _wait(self, delay: float) -> None:
        if self._sleep is not None:
            await self._sleep(delay)
            return
        if delay <= 0:
            return
        try:
            await asyncio.wait_for(self._wake.wait(), timeout=delay)
        except asyncio.TimeoutError:
            pass
        finally:
            self._wake.clear()

    async def _drain_poll(self, timeout: float) -> None:
        """等当前这一轮 poll（含 claim / 执行 / release）收尾，最多等 timeout 秒。"""

        async def drain() -> None:
            async with self._poll_lock:
                return None

        with suppress(asyncio.TimeoutError):
            await asyncio.wait_for(drain(), timeout=timeout)

    async def _release_lease_with_timeout(self, lease: _Lease, timeout: float) -> None:
        creds = self._load_credentials()
        if creds is None:
            return
        with suppress(asyncio.TimeoutError):
            await asyncio.wait_for(self._release_lease(creds, lease), timeout=timeout)

    async def _release_lease(self, creds: DeviceCredentials, lease: _Lease) -> None:
        with suppress(QueueNetworkError, QueueApiError):
            await self._request(creds, "POST", f"/tasks/{lease.task_id}/release", lease=lease.token)

    def _drop_lease(self) -> None:
        self._lease = None

    def _next_backoff(self) -> float:
        exponent = min(self._backoff_step, 8)
        delay = min(self._backoff_start * (2**exponent), self._backoff_max)
        self._backoff_step += 1
        self._backoff_delay = delay
        return delay

    def _reset_backoff(self) -> None:
        self._backoff_step = 0
        self._backoff_delay = 0.0

    def _set_current(self, task_id: str, kind: str, title: str, stage: str, progress: int) -> None:
        self._current = {
            "task_id": task_id,
            "kind": kind,
            "title": title,
            "stage": stage,
            "progress": max(0, min(100, int(progress))),
            "started_at": self._iso(self._time_fn()),
        }

    def _update_current(self, ctx: ExecutionContext) -> None:
        if self._current is None:
            return
        self._current["stage"] = ctx.stage
        self._current["progress"] = ctx.progress

    def _safe_text(self, text: str) -> str:
        """去掉令牌样式字符串并压成单行，供日志 / 状态 / fail 文案使用。"""
        value = str(text or "")
        for secret in self._secret_values():
            if secret:
                value = value.replace(secret, "***")
        value = re.sub(r"(?i)bearer\s+[A-Za-z0-9._\-]+", "Bearer ***", value)
        value = re.sub(r"\bsk-[A-Za-z0-9_\-]{8,}", "***", value)
        value = re.sub(r"\bxox[abpsr]-[A-Za-z0-9\-]{8,}", "***", value)
        value = " ".join(value.split())
        return value[:MAX_ERROR_MESSAGE]

    def _secret_values(self) -> list[str]:
        values: list[str] = []
        creds = None
        with suppress(Exception):
            creds = load_device_credentials(self._credentials_path)
        if creds is not None:
            values.append(creds.token)
        if self._lease is not None:
            values.append(self._lease.token)
        return [value for value in values if value]

    def _iso(self, epoch: float) -> str:
        return (
            datetime.fromtimestamp(epoch, tz=timezone.utc)
            .replace(microsecond=0)
            .isoformat()
            .replace("+00:00", "Z")
        )

    # ------------------------------------------------------------- 默认执行器

    def _build_default_executors(self) -> dict[str, Executor]:
        return {
            "create_doc": self._execute_create_doc,
            "create_page": self._execute_create_page,
        }

    async def execute(
        self, kind: str, task: Mapping[str, Any], materials: list[Material], ctx: ExecutionContext
    ) -> QueueResult:
        """按 kind 分发到执行器（供测试直接调用）。"""
        executor = self._executors.get(kind)
        if executor is None:
            raise KeyError(kind)
        return await executor(task, materials, ctx)

    async def _execute_create_doc(
        self, task: Mapping[str, Any], materials: list[Material], ctx: ExecutionContext
    ) -> QueueResult:
        title = str(task.get("title") or "").strip() or "手机任务文档"
        instruction = _instruction_text(task)
        source = _materials_text(materials)
        ctx.report("generate", 40)
        prompt = (
            f"请根据下面的任务写一份 Markdown 文档。\n\n任务标题：{title}\n\n"
            f"任务要求：\n{instruction or title}\n"
        )
        if source:
            prompt += f"\n参考素材：\n{source}\n"
        prompt += "\n直接输出 Markdown 正文，不要用代码块包裹整篇文档。"
        content = await self._chat(
            "你是 Flux 的文档写作助手，输出结构清晰、可直接阅读的中文 Markdown 文档。",
            prompt,
        )
        ctx.report("save", 85)
        artifact = await self._artifacts.create(
            type="doc",
            title=title,
            content=content,
            meta=_queue_meta(ctx.task_id),
        )
        artifact_id = str(artifact.id)
        ctx.track_artifact(artifact_id)
        return QueueResult(
            artifact_id=artifact_id,
            title=str(getattr(artifact, "title", "") or title),
            route=f"artifact/{artifact_id}",
        )

    async def _execute_create_page(
        self, task: Mapping[str, Any], materials: list[Material], ctx: ExecutionContext
    ) -> QueueResult:
        title = str(task.get("title") or "").strip() or "手机任务页面"
        instruction = _instruction_text(task)
        source = _materials_text(materials)
        ctx.report("generate", 40)
        prompt = (
            f"请根据下面的任务生成一个完整的单文件 HTML 页面。\n\n任务标题：{title}\n\n"
            f"任务要求：\n{instruction or title}\n"
        )
        if source:
            prompt += f"\n参考素材：\n{source}\n"
        prompt += (
            "\n要求：只输出 HTML（包含 <!doctype html>、<html>、<head>、<body>），"
            "样式写在 <style> 里，不要引用外部资源，不要用 Markdown 代码块包裹。"
        )
        content = _strip_code_fence(
            await self._chat(
                "你是 Flux 的网页设计助手，输出可直接在浏览器打开的单文件中文 HTML 页面。",
                prompt,
            )
        )
        ctx.report("save", 85)
        artifact = await self._artifacts.create(
            type="page",
            title=title,
            content=content,
            meta=_queue_meta(ctx.task_id),
        )
        artifact_id = str(artifact.id)
        ctx.track_artifact(artifact_id)
        return QueueResult(
            artifact_id=artifact_id,
            title=str(getattr(artifact, "title", "") or title),
            route=f"artifact/{artifact_id}",
        )

    async def _chat(self, system: str, user: str) -> str:
        result = await self._router.chat(
            [ChatMessage(role="system", content=system), ChatMessage(role="user", content=user)]
        )
        content = str(getattr(result, "content", "") or "")
        if not content.strip():
            raise ValidationError("模型没有返回内容")
        return content


# ---------------------------------------------------------------------------
# 纯函数
# ---------------------------------------------------------------------------


def _queue_meta(task_id: str) -> dict[str, str]:
    return {"source": "phone_queue", "queue_task_id": task_id}


def _instruction_text(task: Mapping[str, Any]) -> str:
    """从 params 里宽松地取任务要求：已知键合并，找不到时退回 JSON 摘要。"""
    params = task.get("params")
    if not isinstance(params, Mapping):
        return ""
    parts: list[str] = []
    for key in _PARAM_KEYS:
        value = params.get(key)
        if isinstance(value, str) and value.strip() and value.strip() not in parts:
            parts.append(value.strip())
    if parts:
        return "\n\n".join(parts)
    try:
        rendered = json.dumps(dict(params), ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        return ""
    return rendered[:MAX_MATERIAL_CHARS] if rendered != "{}" else ""


def _materials_text(materials: list[Material]) -> str:
    parts: list[str] = []
    used = 0
    for material in materials:
        if used >= MAX_MATERIAL_TOTAL_CHARS:
            break
        text = material.read_text()
        if not text:
            continue
        text = text[: MAX_MATERIAL_TOTAL_CHARS - used]
        used += len(text)
        parts.append(f"### {material.file_name}\n{text}")
    return "\n\n".join(parts)


def _safe_name(name: str) -> str:
    value = (name or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    cleaned = re.sub(r"[^A-Za-z0-9._\-一-鿿]+", "_", value)
    return cleaned[:120] or "attachment"


def _strip_code_fence(content: str) -> str:
    value = content.strip()
    if not value.startswith("```"):
        return content
    lines = value.splitlines()
    if len(lines) < 2:
        return content
    lines = lines[1:]
    if lines and lines[-1].strip() == "```":
        lines = lines[:-1]
    return "\n".join(lines).strip()


__all__ = [
    "BACKOFF_MAX",
    "BACKOFF_START",
    "ExecutionContext",
    "IDLE_INTERVAL",
    "Material",
    "PhoneQueueStateStore",
    "PhoneQueueWorker",
    "QueueApiError",
    "QueueNetworkError",
    "QueueResult",
    "SUPPORTED_KINDS",
    "UNSUPPORTED_KINDS",
]
