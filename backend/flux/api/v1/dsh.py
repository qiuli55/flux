"""DSH Agent Runtime API（集成方案 §18 Phase 1）。

只暴露 Run 生命周期与配置快照；真实模型往返由 SDK 子进程完成，响应统一走 ok() 包装，
预期异常（未启用 / Run 不存在）由 flux.api.errors 的处理器映射成统一错误码。
"""

from __future__ import annotations

import hashlib
import uuid
from types import SimpleNamespace

from fastapi import APIRouter, Depends, Request

from flux.api.auth import require_assistant_owner
from flux.api.deps import get_container
from flux.api.response import ok
from flux.api.v1.tasks import _seal_grant
from flux.container import Container
from flux.core.agent_runtime.model_catalog import (
    default_model_for_runtime,
    models_for_runtime,
    vault_models_for_runtime,
)
from flux.core.attachment_store import resolve_uploads
from flux.core.commerce.turns import TurnRequest, TurnService

if __import__("os").name == "nt":
    import asyncio

    # 本机流式模型适配器使用 Proactor 收发；Windows Selector 可避免监听循环退出。
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
from flux.core.agent_runtime.runtimes.base import RUNTIME_DSH
from flux.core.agent_runtime.thinking import ensure_thinking_level_supported
from flux.core.permissions.capabilities import ensure_permission_mode_supported
from flux.enums import ModelSource, TurnState
from flux.models.task import Task, TaskTurn
from flux.schemas.dsh import DshRunCreateRequest

if __import__("os").name == "nt":
    import asyncio

    # 本机流式模型适配器使用 Proactor 收发；Windows Selector 可避免监听循环退出。
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

router = APIRouter(prefix="/dsh", tags=["dsh"])


@router.get("/models")
async def list_models(container: Container = Depends(get_container)) -> dict[str, object]:
    """dsh 当前可选的模型：原生模型 + 密钥库中 DeepSeek 协议的模型（Web Solo 用）。"""
    entries = tuple(await container.key_vault.catalog_entries())
    return ok(
        {
            "models": models_for_runtime(container.settings, RUNTIME_DSH),
            "model": default_model_for_runtime(container.settings, RUNTIME_DSH),
            "key_models": [
                option.to_dict() for option in vault_models_for_runtime(entries, RUNTIME_DSH)
            ],
        }
    )


@router.post("/runs")
async def start_run(
    payload: DshRunCreateRequest, request: Request, container: Container = Depends(get_container)
) -> dict[str, object]:
    mode = ensure_permission_mode_supported(
        RUNTIME_DSH, payload.permission_mode.value, action="running"
    )
    run_id = None
    instruction = payload.instruction
    if payload.task_id is not None:
        require_assistant_owner(request, container.settings)
        task = await container.task_repo.get(payload.task_id)
        package, instruction = await container.task_run_service.context_instruction(
            task,
            followup=instruction,
            mode=mode,
        )
        run_id = uuid.uuid4().hex
        await container.context_assembler.persist(run_id, task.id, package, instruction)
    model, key_id = await container.key_vault.resolve_selection(
        runtime=RUNTIME_DSH,
        model=payload.model or "",
        key_id=payload.key_id,
        native_catalog=payload.model_source != "flux",
    )

    # 思考档位：内置 DSH 的 DeepSeek 通道只有开 / 关，非 none 档位中文拒绝。
    thinking_level = ensure_thinking_level_supported(
        RUNTIME_DSH, model or (payload.model or ""), payload.thinking_level, action="设置"
    )
    channel = (
        await container.key_vault.channel_for_key(str(key_id), model or "")
        if key_id is not None and model
        else None
    )
    paid = None
    paid_run_id = run_id or uuid.uuid4().hex
    paid_turn = None
    if payload.model_source == "flux":
        commerce = getattr(container, "commerce", None)
        if commerce is None:
            raise ValueError("内置模型暂不可用")
        offer = await commerce.ensure_offer(
            offer_id=str(payload.offer_id or ""),
            price_version=str(payload.price_version or ""),
            model=str(payload.model or ""),
            runtime="dsh",
            mode=mode,
        )
        client_message_id = payload.client_message_id or uuid.uuid4().hex
        agent_id = None
        if payload.task_id is not None:
            agent_id = payload.task_id
        else:
            standalone = Task(
                id=uuid.uuid5(uuid.NAMESPACE_OID, f"dsh-paid:{client_message_id}"),
                description=payload.instruction,
                status="pending",
                origin="chat",
                model_source="flux",
                model=model,
                offer_id=payload.offer_id,
                price_version=payload.price_version,
                selection_revision=payload.selection_revision,
                permission_mode=mode,
            )
            accepted = await TurnService(container.session_factory).accept(
                TurnRequest(
                    client_request_id=f"dsh-paid:{client_message_id}",
                    client_message_id=client_message_id,
                    description=standalone.description,
                    content=standalone.description,
                    permission_mode=mode,
                    model_source=ModelSource.FLUX,
                    model=str(model or ""),
                    offer_id=payload.offer_id,
                    price_version=payload.price_version,
                    selection_revision=payload.selection_revision,
                    grant_ref=_seal_grant(container, payload.grant_id),
                    runtime="dsh",
                    wire_api=str(offer.get("wire_api") or "chat"),
                    start=False,
                )
            )
            async with container.session_factory() as session:
                turn = await session.get(TaskTurn, accepted.turn.id)
                if turn is not None:
                    turn.state = TurnState.ACCEPTED.value
                    turn.selection_snapshot = {
                        **(turn.selection_snapshot or {}),
                        "content_commitment": "sha256:"
                        + hashlib.sha256(payload.instruction.encode()).hexdigest(),
                    }
                await session.commit()
            agent_id = accepted.task.id
            paid_turn = accepted.turn
        paid = await commerce.open_paid_run(
            run_id=paid_run_id,
            task=SimpleNamespace(id=str(agent_id or "")),
            turn_id=paid_turn.id if paid_turn is not None else uuid.uuid4(),
            client_message_id=client_message_id,
            model=str(payload.model or ""),
            wire_api=str(offer.get("wire_api") or "messages"),
            permission_mode=mode,
            offer_id=str(payload.offer_id or ""),
            price_version=str(payload.price_version or ""),
            selection_revision=payload.selection_revision,
            grant_id=str(payload.grant_id or ""),
            runtime_id="dsh",
            content_commitment="sha256:" + hashlib.sha256(payload.instruction.encode()).hexdigest(),
        )
        channel = paid.channel
    if payload.attachment_ids:
        files = resolve_uploads(container.settings, payload.attachment_ids)
        instruction += "\n\n## 附件\n" + "\n".join(
            f"- {item.path}（{item.name}）" for item in files
        )
    try:
        if paid_turn is not None:
            started = await container.task_run_service.start(
                await container.task_repo.get(agent_id)
            )
            run = container.dsh.get_run(started.task.run_id)
            return ok(run.to_dict())
        run = await container.dsh.start_run(
            instruction,
            run_id=paid_run_id if paid is not None else run_id,
            session_id=payload.session_id,
            task_id=agent_id if paid is not None else payload.task_id,
            agent_id=payload.agent_id,
            model=model,
            channel=channel,
            permission_mode=mode,
            thinking_level=thinking_level,
        )
        if paid is not None:
            registry = getattr(container, "commerce_runs", None)
            if registry is not None:
                registry.add(run.run_id, paid)
        return ok(run.to_dict())
    except Exception:
        if paid is not None:
            await paid.close()
        raise


@router.get("/runs")
async def list_runs(container: Container = Depends(get_container)) -> dict[str, object]:
    runs = container.dsh.list_runs()
    return ok([r.to_dict() for r in runs], metadata={"count": len(runs)})


@router.get("/runs/{run_id}")
async def get_run(run_id: str, container: Container = Depends(get_container)) -> dict[str, object]:
    return ok((await container.dsh.get_run_async(run_id)).to_dict())


@router.post("/runs/{run_id}/interrupt")
async def interrupt_run(
    run_id: str, container: Container = Depends(get_container)
) -> dict[str, object]:
    """请求取消一次 Run：进程树确认清理干净才返回 CANCELLED（P2-15 §2.5）。"""
    return ok((await container.dsh.cancel(run_id)).to_dict())


@router.get("/status")
async def status(container: Container = Depends(get_container)) -> dict[str, object]:
    return ok(container.dsh.status())


__all__ = ["router"]
