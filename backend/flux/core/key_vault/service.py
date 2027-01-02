"""密钥库服务（api_keys 表的唯一读写入口）。

职责：
- 加密落库：API Key 用 `SecretBox` 信封加密，明文只存在于内存与运行中的子进程环境；
- CRUD：对外只返回掩码与元数据；
- 模型通道解析：把任务级 `model + api_key_id` 解析成 `ModelChannel`，供各 runtime 启动 Run；
- 持久化最近一次连通性探测结果（`last_probe`），并在影响连通性的字段变更后作废；
- 删除 key 时把引用任务标记为「来源已移除」，保留模型 id，不静默回落默认模型。

主密钥来源：`FLUX_KEY_VAULT_SECRET` 优先；未配置时首次启动自动生成
`~/.flux/key-vault.key`（0600）。主密钥丢失后已存 key 无法解密，只能重新录入。
"""

from __future__ import annotations

import hashlib
import secrets
import threading
import uuid
from collections.abc import Iterable
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from flux.config import Settings
from flux.core.agent_runtime.claude_account import ClaudeAccountService, claude_account_home
from flux.core.agent_runtime.codex_account import CodexAccountService, codex_account_home
from flux.core.agent_runtime.model_catalog import (
    KEY_PROVIDERS,
    PROVIDER_CLAUDE_SUBSCRIPTION,
    PROVIDER_CODEX_SUBSCRIPTION,
    PROVIDER_TITLES,
    SUBSCRIPTION_RUNTIMES,
    KeyEntry,
    default_base_url,
    models_for_runtime,
    supports_key,
)
from flux.core.agent_runtime.platforms import secure_file
from flux.core.agent_runtime.runtimes.base import ModelChannel
from flux.core.context.secretbox import SecretBox
from flux.core.key_vault.profiles import discover, validate_profiles
from flux.core.task_engine.source_guard import ensure_task_source_usable
from flux.errors import BadRequestError, ConfigurationError, ConflictError, NotFoundError
from flux.logging import get_logger
from flux.models.api_key import ApiKey
from flux.models.task import Task

logger = get_logger(__name__)

#: 一次最多登记多少个模型，避免把整份模型目录塞进一条 key
_MAX_MODELS = 64
_MAX_MODEL_LENGTH = 128

_UNSET: object = object()


class KeyVaultService:
    """api_keys 表的读写与模型通道解析。"""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._box: SecretBox | None = None
        self._box_lock = threading.Lock()
        self._accounts: dict[uuid.UUID, CodexAccountService | ClaudeAccountService] = {}

    # --- 查询 ---

    async def list_entries(
        self,
        *,
        enabled_only: bool = False,
        subscriptions: bool = False,
    ) -> list[ApiKey]:
        async with self._session_factory() as session:
            stmt = select(ApiKey).order_by(ApiKey.created_at.asc(), ApiKey.name.asc())
            if not subscriptions:
                stmt = stmt.where(ApiKey.provider.not_in(SUBSCRIPTION_RUNTIMES))
            if enabled_only:
                stmt = stmt.where(ApiKey.enabled.is_(True))
            rows = (await session.scalars(stmt)).all()
            return list(rows)

    async def list_public(self, *, enabled_only: bool = False) -> list[dict[str, object]]:
        rows = await self.list_entries(enabled_only=enabled_only)
        return [row.to_dict() for row in rows]

    async def catalog_entries(self, *, enabled_only: bool = True) -> list[KeyEntry]:
        """给模型目录用的安全投影（id 为字符串，含 models / provider / enabled）。"""
        rows = await self.list_entries(enabled_only=enabled_only, subscriptions=True)
        return [
            _entry_of(row)
            for row in rows
            if row.provider not in SUBSCRIPTION_RUNTIMES or self._account_ready(row)
        ]

    def _account(self, row: ApiKey) -> CodexAccountService | ClaudeAccountService:
        if row.provider not in SUBSCRIPTION_RUNTIMES:
            raise NotFoundError("订阅账号不存在")
        account = self._accounts.get(row.id)
        if account is None:
            if row.provider == PROVIDER_CODEX_SUBSCRIPTION:
                home = codex_account_home(self._settings) / "profiles" / row.id.hex
                account = CodexAccountService(self._settings, home=home)
            else:
                home = claude_account_home(self._settings) / "profiles" / row.id.hex
                account = ClaudeAccountService(self._settings, home=home)
            self._accounts[row.id] = account
        return account

    def _account_ready(self, row: ApiKey) -> bool:
        account = self._account(row)
        if isinstance(account, ClaudeAccountService):
            return account.has_token()
        return account.status()["auth_mode"] == "chatgpt"

    async def subscription_account(
        self,
        profile_id: uuid.UUID,
        provider: str,
    ) -> CodexAccountService | ClaudeAccountService:
        row = await self.get(profile_id)
        if row.provider != provider:
            raise NotFoundError("订阅账号不存在")
        return self._account(row)

    async def list_subscriptions(self, provider: str) -> list[dict[str, object]]:
        async with self._session_factory() as session:
            rows = await session.scalars(
                select(ApiKey).where(ApiKey.provider == provider).order_by(ApiKey.created_at)
            )
            return [
                {
                    "id": str(row.id),
                    "name": row.name,
                    "models": row.models,
                    "logged_in": self._account_ready(row),
                }
                for row in rows
            ]

    async def create_subscription(
        self,
        provider: str,
        name: str,
        models: Iterable[str] = (),
    ) -> ApiKey:
        runtime = SUBSCRIPTION_RUNTIMES[provider]
        configured = models_for_runtime(self._settings, runtime)
        if provider == PROVIDER_CLAUDE_SUBSCRIPTION and not models:
            # CLI 原生订阅别名与服务器全局 API 网关的默认模型无关。
            configured = ["sonnet", "opus", "haiku"]
        selected = _normalize_models(models or configured) if models or configured else []
        row = ApiKey(
            name=_require_name(name),
            provider=provider,
            models=selected,
            key_ciphertext=b"",
            wire_api="auto" if not models and provider == PROVIDER_CODEX_SUBSCRIPTION else "",
        )
        async with self._session_factory() as session:
            session.add(row)
            try:
                await session.commit()
            except IntegrityError as exc:
                await session.rollback()
                raise ConflictError(f"来源名称 {name!r} 已存在") from exc
            await session.refresh(row)
        return row

    async def refresh_codex_subscription_models(self, profile_id: uuid.UUID) -> None:
        row = await self.get(profile_id)
        if row.provider != PROVIDER_CODEX_SUBSCRIPTION or row.wire_api != "auto":
            return
        account = self._account(row)
        if not isinstance(account, CodexAccountService):
            return
        try:
            models = await account.available_models()
            if not models:
                return
            selected = _normalize_models(models)
        except (OSError, ValueError, RuntimeError, TimeoutError, BadRequestError):
            logger.info("Codex 订阅模型目录暂未同步 profile=%s", profile_id)
            return
        async with self._session_factory() as session:
            await session.execute(
                update(ApiKey).where(ApiKey.id == profile_id).values(models=selected)
            )
            await session.commit()

    async def resolve_selection(
        self,
        *,
        runtime: str | None,
        model: str,
        key_id: str | None,
        native_catalog: bool = True,
    ) -> tuple[str | None, uuid.UUID | None]:
        """校验任务级模型选择，返回 (模型 id, key 库 UUID)。

        - 无 model 且无 key_id：返回 (None, None)，表示用 runtime 默认模型；
        - 有 key_id：key 必须启用、模型必须在 key 的列表里、runtime 协议必须兼容；
          只给 key 不给 model 时取该 key 的第一个模型；
        - 无 key_id：按 runtime 原生模型目录校验（目录为空时沿用旧口径放行）。
        """
        wanted = (model or "").strip()
        if not wanted and not key_id:
            return None, None
        if not key_id and not native_catalog:
            # 内置国模由 Commerce 的商品目录与启动授权校验，不受 DSH 原生模型白名单限制。
            return wanted, None
        if not key_id:
            allowed = models_for_runtime(self._settings, runtime)
            if allowed and wanted not in allowed:
                raise BadRequestError(
                    f"该 Agent 不支持模型 {wanted}",
                    details={"model": wanted, "allowed": allowed},
                )
            return wanted, None
        row = await self.get(key_id)
        if not row.enabled:
            raise BadRequestError(f"密钥 {row.name!r} 已停用", details={"key_id": str(row.id)})
        if not supports_key(
            runtime,
            row.provider,
            base_url=row.base_url,
            anthropic_base_url=row.anthropic_base_url,
        ):
            provider_title = PROVIDER_TITLES.get(row.provider, row.provider)
            raise BadRequestError(
                f"当前 Agent 的 runtime（{runtime or 'dsh'}）不能使用 {provider_title} 协议的密钥"
                "（请检查是否配置了对应的 OpenAI 或 AC 格式端点）",
                details={"key_id": str(row.id), "provider": row.provider, "runtime": runtime},
            )
        if row.provider in SUBSCRIPTION_RUNTIMES and not self._account_ready(row):
            raise BadRequestError(f"订阅账号 {row.name!r} 需要登录")
        models = [str(item).strip() for item in (row.models or []) if str(item).strip()]
        if not wanted:
            if not models:
                raise BadRequestError(
                    f"密钥 {row.name!r} 没有登记任何模型", details={"key_id": str(row.id)}
                )
            wanted = models[0]
        if wanted not in models:
            raise BadRequestError(
                f"密钥 {row.name!r} 没有登记模型 {wanted}",
                details={"key_id": str(row.id), "model": wanted, "allowed": models},
            )
        return wanted, row.id

    async def get(self, key_id: str | uuid.UUID) -> ApiKey:
        key_uuid = _parse_uuid(key_id)
        async with self._session_factory() as session:
            row = await session.get(ApiKey, key_uuid)
            if row is None:
                raise NotFoundError(f"密钥 {key_id} 不存在", details={"key_id": str(key_id)})
            return row

    # --- 写入 ---

    async def refresh_catalog(self, key_id):
        row = await self.get(key_id)
        if row.provider in SUBSCRIPTION_RUNTIMES or not row.enabled:
            raise BadRequestError("只能读取已启用的 API 密钥目录")
        channel = await self._channel(row, row.models[0] if row.models else "")
        catalog = await discover(channel)
        if not catalog:
            raise BadRequestError("目录未返回可用模型，保留已有配置")
        async with self._session_factory() as session:
            current = await session.get(ApiKey, row.id, with_for_update=True)
            fields = ("provider", "key_ciphertext", "base_url", "anthropic_base_url", "enabled")
            if not current or any(getattr(current, k) != getattr(row, k) for k in fields):
                raise BadRequestError("连接配置已变更，请重新读取")
            current.model_catalog = catalog
            await session.commit()
        return catalog

    async def create(
        self,
        *,
        name: str,
        provider: str,
        base_url: str = "",
        anthropic_base_url: str = "",
        api_key: str = "",
        models: Iterable[str] = (),
        profiles: dict | None = None,
        wire_api: str = "",
        enabled: bool = True,
    ) -> ApiKey:
        clean_name = _require_name(name)
        clean_provider = _require_provider(provider)
        clean_base_url, clean_ac_url = _normalize_endpoints(
            clean_provider, base_url, anthropic_base_url
        )
        clean_wire_api = _normalize_wire_api(wire_api)
        clean_models = _normalize_models(models)
        validate_profiles(clean_models, profiles or {}, {})
        secret = _require_api_key(api_key)
        row = ApiKey(
            name=clean_name,
            provider=clean_provider,
            base_url=clean_base_url,
            anthropic_base_url=clean_ac_url,
            wire_api=clean_wire_api,
            models=clean_models,
            model_configurations=profiles or {},
            key_ciphertext=self._seal(secret),
            key_hint=_hint(secret),
            enabled=bool(enabled),
        )
        async with self._session_factory() as session:
            session.add(row)
            try:
                await session.commit()
            except IntegrityError as exc:
                await session.rollback()
                raise ConflictError(
                    f"密钥名称 {clean_name!r} 已存在", details={"name": clean_name}
                ) from exc
            await session.refresh(row)
            logger.info(
                "key_vault.create id=%s name=%s provider=%s models=%s",
                row.id,
                row.name,
                row.provider,
                len(row.models or []),
            )
            return row

    async def update(
        self,
        key_id: str | uuid.UUID,
        *,
        name: object = _UNSET,
        provider: object = _UNSET,
        base_url: object = _UNSET,
        anthropic_base_url: object = _UNSET,
        api_key: object = _UNSET,
        models: object = _UNSET,
        profiles: object = _UNSET,
        wire_api: object = _UNSET,
        enabled: object = _UNSET,
    ) -> ApiKey:
        key_uuid = _parse_uuid(key_id)
        async with self._session_factory() as session:
            row = await session.get(ApiKey, key_uuid)
            if row is None:
                raise NotFoundError(f"密钥 {key_id} 不存在", details={"key_id": str(key_id)})
            if row.provider in SUBSCRIPTION_RUNTIMES:
                raise BadRequestError("请在「订阅与账号」管理该登录态")
            original = (row.provider, row.base_url, row.anthropic_base_url, row.key_ciphertext)
            if name is not _UNSET:
                row.name = _require_name(str(name))
            if provider is not _UNSET:
                row.provider = _require_provider(str(provider))
            if base_url is not _UNSET:
                row.base_url = str(base_url or "").strip()
            if anthropic_base_url is not _UNSET:
                row.anthropic_base_url = str(anthropic_base_url or "").strip()
            if wire_api is not _UNSET:
                row.wire_api = _normalize_wire_api(str(wire_api or ""))
            if models is not _UNSET:
                row.models = _normalize_models(models)  # type: ignore[arg-type]
            if api_key is not _UNSET and str(api_key or "").strip():
                secret = _require_api_key(str(api_key))
                row.key_ciphertext = self._seal(secret)
                row.key_hint = _hint(secret)
            if enabled is not _UNSET:
                row.enabled = bool(enabled)
            # 影响连通性的字段变了 → 旧的探测结论不再可信：作废并递增配置版本，
            # 让探测进行中的旧请求写回时被丢弃。只改 name / enabled 不作废也不递增。
            if any(
                value is not _UNSET
                for value in (
                    provider,
                    base_url,
                    anthropic_base_url,
                    wire_api,
                    models,
                    profiles,
                    api_key,
                )
            ):
                row.last_probe = None
                row.probe_generation = int(row.probe_generation or 0) + 1
            # 兼容端点必须至少填写一个（OpenAI 格式或 AC 格式）；改完 provider 后统一校验
            if original != (row.provider, row.base_url, row.anthropic_base_url, row.key_ciphertext):
                row.model_catalog = {}
            if profiles is not _UNSET:
                row.model_configurations = profiles or {}
            elif models is not _UNSET:
                row.model_configurations = {
                    k: v for k, v in (row.model_configurations or {}).items() if k in row.models
                }
            if models is not _UNSET or profiles is not _UNSET:
                validate_profiles(
                    row.models, row.model_configurations or {}, row.model_catalog or {}
                )
            row.base_url, row.anthropic_base_url = _normalize_endpoints(
                row.provider, row.base_url, row.anthropic_base_url
            )
            try:
                await session.commit()
            except IntegrityError as exc:
                await session.rollback()
                raise ConflictError(
                    f"密钥名称 {row.name!r} 已存在", details={"name": row.name}
                ) from exc
            await session.refresh(row)
            logger.info(
                "key_vault.update id=%s name=%s provider=%s enabled=%s",
                row.id,
                row.name,
                row.provider,
                row.enabled,
            )
            return row

    async def record_probe(
        self,
        key_id: str | uuid.UUID,
        result: dict[str, object],
        *,
        expected_generation: int | None = None,
    ) -> bool | None:
        """持久化一次探测结论。

        - `skipped` 的探测不写入（返回 None），避免把「未检查」写成通过/失败；
        - 密钥已被删除：不写、不报错（返回 False）；
        - `expected_generation` 与当前 `probe_generation` 不一致（探测期间配置被改）：
          丢弃结果（返回 False），由调用方在响应里标记 `discarded`。
        """
        if result.get("skipped"):
            return None
        ok = bool(result.get("ok"))
        latency = result.get("latency_ms")
        payload = {
            "ok": ok,
            "error_code": None if ok else (str(result.get("error_code") or "") or None),
            "latency_ms": int(latency) if latency is not None else None,
            "model": (str(result.get("model") or "").strip() or None),
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }
        key_uuid = _parse_uuid(key_id)
        async with self._session_factory() as session:
            row = await session.get(ApiKey, key_uuid)
            if row is None:
                logger.info("key_vault.probe_discarded reason=deleted id=%s", key_uuid)
                return False
            if expected_generation is not None and int(row.probe_generation or 0) != int(
                expected_generation
            ):
                logger.info(
                    "key_vault.probe_discarded reason=generation_changed "
                    "id=%s expected=%s current=%s",
                    key_uuid,
                    expected_generation,
                    row.probe_generation,
                )
                return False
            row.last_probe = payload
            await session.commit()
            logger.info(
                "key_vault.probe_recorded id=%s ok=%s model=%s latency_ms=%s",
                key_uuid,
                ok,
                payload["model"],
                payload["latency_ms"],
            )
            return True

    async def delete(self, key_id: str | uuid.UUID) -> None:
        key_uuid = _parse_uuid(key_id)
        async with self._session_factory() as session:
            row = await session.get(ApiKey, key_uuid)
            if row is None:
                raise NotFoundError(f"密钥 {key_id} 不存在", details={"key_id": str(key_id)})
            # 来源已移除：保留任务上的 model（界面显示「来源已移除」而不是误以为回到默认模型），
            # 只清掉外键；下次启动 Run 会中文拒绝，直到用户重新选择来源。
            if row.provider in SUBSCRIPTION_RUNTIMES:
                raise BadRequestError("请在「订阅与账号」管理该登录态")
            # 来源保留 byok 且标为需重选：付费任务绝不能因为 Key 被删就自动变成别的来源。
            await session.execute(
                update(Task)
                .where(Task.api_key_id == key_uuid)
                .values(
                    api_key_id=None,
                    source_removed=True,
                    removed_source_id=f"key:{key_uuid}",
                    model_source="byok",
                    selection_state="needs_reselection",
                )
            )
            await session.delete(row)
            await session.commit()
            logger.info("key_vault.delete id=%s name=%s", key_uuid, row.name)

    # --- 模型通道 ---

    async def channel_for_task(self, task: Task) -> ModelChannel | None:
        """解析任务的模型通道；任务没有 key 覆盖时返回 None（runtime 用原生配置）。"""
        # 来源已移除时与 Run 启动 / 续聊 / 助手回复统一同一个 422 错误。
        ensure_task_source_usable(task)
        if task.api_key_id is None:
            return None
        row = await self.get(task.api_key_id)
        if not row.enabled:
            raise ConfigurationError(
                f"密钥 {row.name!r} 已停用，无法启动 Run",
                details={"key_id": str(row.id), "hint": "在密钥库中启用它，或切换到其他模型"},
            )
        model = (task.model or "").strip()
        if not model:
            models = [str(item) for item in (row.models or []) if str(item).strip()]
            if not models:
                raise ConfigurationError(
                    f"密钥 {row.name!r} 没有登记任何模型",
                    details={"key_id": str(row.id)},
                )
            model = models[0]
        return await self._channel(row, model)

    async def channel_for_key(self, key_id: str, model: str) -> ModelChannel:
        """按 key + 模型解析通道（/dsh/runs 的显式选择用）。"""
        row = await self.get(key_id)
        if not row.enabled:
            raise BadRequestError(f"密钥 {row.name!r} 已停用", details={"key_id": str(row.id)})
        return await self._channel(row, model)

    async def _channel(self, row: ApiKey, model: str) -> ModelChannel:
        if row.provider in SUBSCRIPTION_RUNTIMES:
            return self._subscription_channel(row, model)
        base_url, ac_url = _normalize_endpoints(
            row.provider, row.base_url, row.anthropic_base_url, require=False
        )
        if not base_url and not ac_url:
            base_url = default_base_url(self._settings, row.provider)
        elif row.provider == "anthropic" and not ac_url and base_url:
            # 历史 anthropic 密钥可能把地址填在 base_url 里，自动视为 AC 端点
            ac_url = base_url
        if not base_url and not ac_url:
            raise ConfigurationError(
                f"密钥 {row.name!r} 没有可用的端点地址（请至少填写 OpenAI 或 AC 格式端点）",
                details={"key_id": str(row.id), "provider": row.provider},
            )
        return ModelChannel(
            provider=row.provider,
            base_url=base_url,
            anthropic_base_url=ac_url,
            api_key=self._open(row.key_ciphertext),
            wire_api=row.wire_api,
            label=row.name,
            key_id=str(row.id),
        )

    def _subscription_channel(self, row: ApiKey, model: str) -> ModelChannel:
        if model not in (row.models or []):
            raise ConfigurationError(f"订阅账号 {row.name!r} 没有登记模型 {model}")
        account = self._account(row)
        token = ""
        if isinstance(account, ClaudeAccountService):
            token = account.token() or ""
            if not token:
                raise ConfigurationError(f"订阅账号 {row.name!r} 需要登录")
            identity = hashlib.sha256(token.encode()).hexdigest()
            path = account.token_path
        else:
            status = account.status()
            if status["auth_mode"] != "chatgpt":
                raise ConfigurationError(f"订阅账号 {row.name!r} 需要登录")
            path = account.auth_path
            identity = f"{status['account_id']}:{status['email']}"
        try:
            revision = path.stat().st_mtime_ns
        except OSError as exc:
            raise ConfigurationError(f"订阅账号 {row.name!r} 需要重新登录") from exc
        return ModelChannel(
            provider=row.provider,
            base_url="",
            api_key=token,
            key_id=str(row.id),
            label=row.name,
            account_home=account.home,
            account_identity=hashlib.sha256(identity.encode()).hexdigest(),
            account_revision=revision,
        )

    # --- 加密 ---

    def _box_or_create(self) -> SecretBox:
        with self._box_lock:
            if self._box is None:
                self._box = SecretBox(self._master_key())
            return self._box

    def master_key_material(self) -> str:
        """密钥库主密钥原文（供同进程内的其它本地加密用途派生信封，不对外暴露）。"""
        return self._master_key()

    def _master_key(self) -> str:
        configured = (self._settings.key_vault_secret or "").strip()
        if configured:
            return configured
        path = self._settings.key_vault_key_path
        try:
            existing = path.read_text(encoding="utf-8").strip()
            if existing:
                return existing
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise ConfigurationError(
                f"无法读取密钥库主密钥文件：{path}",
                details={"path": str(path), "error": str(exc)},
            ) from exc
        secret = secrets.token_hex(32)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(secret, encoding="utf-8")
        except OSError as exc:
            raise ConfigurationError(
                f"无法创建密钥库主密钥文件：{path}",
                details={"path": str(path), "error": str(exc)},
            ) from exc
        if not secure_file(path):
            logger.warning("密钥库主密钥文件权限弱化（未能收紧到仅属主可访问）path=%s", path)
        logger.info("key_vault.master_key_created path=%s", path)
        return secret

    def _seal(self, secret: str) -> bytes:
        return self._box_or_create().seal(secret.encode("utf-8"))

    def _open(self, ciphertext: bytes) -> str:
        try:
            return self._box_or_create().open(bytes(ciphertext)).decode("utf-8")
        except (ValueError, UnicodeDecodeError) as exc:
            raise ConfigurationError(
                "密钥库主密钥不匹配，已存 key 无法解密；请重新录入该 key",
                details={"policy": "key_vault decrypt failed"},
            ) from exc

    # 供其他模块复用同一把主密钥加密自己的凭据（如 GitHub 令牌落盘），
    # 不复制主密钥读取/生成逻辑，避免出现第二套加密实现。

    def seal_text(self, text: str) -> bytes:
        """用密钥库主密钥加密一段文本。"""
        return self._seal(text)

    def open_text(self, ciphertext: bytes) -> str:
        """解密 `seal_text` 的产物；密钥不符时抛 `ConfigurationError`。"""
        return self._open(ciphertext)


def _entry_of(row: ApiKey) -> KeyEntry:
    return KeyEntry(
        id=str(row.id),
        name=row.name,
        provider=row.provider,
        base_url=row.base_url,
        anthropic_base_url=row.anthropic_base_url or "",
        wire_api=row.wire_api,
        models=tuple(str(item) for item in (row.models or [])),
        key_hint=row.key_hint,
        enabled=bool(row.enabled),
        last_probe=dict(row.last_probe) if row.last_probe else None,
    )


def _parse_uuid(value: str | uuid.UUID) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except ValueError as exc:
        raise BadRequestError(f"非法的密钥 id：{value!r}", details={"key_id": str(value)}) from exc


def _require_name(raw: str) -> str:
    name = (raw or "").strip()
    if not name:
        raise BadRequestError("密钥名称不能为空", details={"field": "name"})
    if len(name) > 128:
        raise BadRequestError("密钥名称过长（最多 128 字符）", details={"field": "name"})
    return name


def _require_provider(raw: str) -> str:
    provider = (raw or "").strip().lower()
    if provider not in KEY_PROVIDERS:
        raise BadRequestError(
            f"不支持的供应商类型：{raw!r}",
            details={"provider": provider, "allowed": list(KEY_PROVIDERS)},
        )
    return provider


def _require_api_key(raw: str) -> str:
    secret = (raw or "").strip()
    if not secret:
        raise BadRequestError("API Key 不能为空", details={"field": "api_key"})
    if len(secret) > 4096:
        raise BadRequestError("API Key 过长", details={"field": "api_key"})
    return secret


def _normalize_url(raw: str, *, field: str, label: str) -> str:
    url = (raw or "").strip().rstrip("/")
    if url and not url.startswith(("http://", "https://")):
        raise BadRequestError(f"{label}必须是 http(s) 地址", details={"field": field})
    return url


def _normalize_endpoints(
    provider: str,
    raw_openai: str,
    raw_ac: str,
    *,
    require: bool = True,
) -> tuple[str, str]:
    openai_url = _normalize_url(raw_openai, field="base_url", label="OpenAI 格式端点")
    ac_url = _normalize_url(raw_ac, field="anthropic_base_url", label="AC 格式端点")
    if require and provider == "openai_compatible" and not openai_url and not ac_url:
        raise BadRequestError(
            "OpenAI 格式端点和 AC 格式端点至少填写一个",
            details={"field": "base_url"},
        )
    return openai_url, ac_url


def _normalize_wire_api(raw: str) -> str:
    value = (raw or "").strip().lower()
    if value not in ("", "chat", "responses"):
        raise BadRequestError(
            "wire_api 只能是 chat / responses（或留空自动推导）",
            details={"field": "wire_api", "value": value},
        )
    return value


def _normalize_models(models: Iterable[str]) -> list[str]:
    cleaned: list[str] = []
    for item in models:
        value = str(item or "").strip()
        if not value:
            continue
        if len(value) > _MAX_MODEL_LENGTH:
            raise BadRequestError(
                f"模型 id 过长（最多 {_MAX_MODEL_LENGTH} 字符）：{value[:32]}…",
                details={"field": "models"},
            )
        if value not in cleaned:
            cleaned.append(value)
    if not cleaned:
        raise BadRequestError("至少登记一个模型 id", details={"field": "models"})
    if len(cleaned) > _MAX_MODELS:
        raise BadRequestError(
            f"一条 key 最多登记 {_MAX_MODELS} 个模型", details={"field": "models"}
        )
    return cleaned


def _hint(secret: str) -> str:
    tail = secret[-4:] if len(secret) >= 8 else ""
    return f"••••{tail}" if tail else "••••"


__all__ = ["KeyVaultService", "PROVIDER_TITLES"]
