"""API v1 路由聚合（主规格 §12）。"""

from fastapi import APIRouter

from flux.api.v1 import (
    agent_capabilities,
    agent_lifecycle,
    agent_runtime,
    agents,
    artifacts,
    automations,
    billing,
    bot_links,
    capabilities,
    claude_account,
    codex_account,
    commerce,
    connectors,
    deliveries,
    designs,
    desktop,
    dsh,
    execution,
    file_library,
    git,
    github,
    health,
    ide,
    installations,
    keys,
    mcp_connectors,
    memory,
    models,
    projects,
    runtime_updates,
    supervisor,
    tasks,
    team,
    terminal,
    uploads,
    workspace,
)

api_v1_router = APIRouter()
api_v1_router.include_router(health.router)
api_v1_router.include_router(agents.router)
api_v1_router.include_router(agent_runtime.router)
api_v1_router.include_router(agent_capabilities.router)
api_v1_router.include_router(desktop.router)
api_v1_router.include_router(billing.router)
api_v1_router.include_router(keys.router)
api_v1_router.include_router(installations.router)
api_v1_router.include_router(runtime_updates.router)
api_v1_router.include_router(agent_lifecycle.router)
api_v1_router.include_router(tasks.router)
api_v1_router.include_router(bot_links.router)
# 群聊已从产品下线：`core/group` 暂时保留，但不再对外挂载 /api/v1/groups。
api_v1_router.include_router(workspace.router)
api_v1_router.include_router(terminal.router)
api_v1_router.include_router(ide.router)
api_v1_router.include_router(git.router)
api_v1_router.include_router(github.router)
api_v1_router.include_router(projects.router)
api_v1_router.include_router(memory.router)
api_v1_router.include_router(models.router)
api_v1_router.include_router(connectors.router)
api_v1_router.include_router(dsh.router)
api_v1_router.include_router(execution.router)
api_v1_router.include_router(capabilities.router)
api_v1_router.include_router(commerce.router)
api_v1_router.include_router(designs.router)
api_v1_router.include_router(artifacts.router)
api_v1_router.include_router(automations.router)
api_v1_router.include_router(file_library.router)
api_v1_router.include_router(deliveries.router)
api_v1_router.include_router(uploads.router)
api_v1_router.include_router(codex_account.router)
api_v1_router.include_router(codex_account.accounts_router)
api_v1_router.include_router(claude_account.router)
api_v1_router.include_router(claude_account.accounts_router)
api_v1_router.include_router(mcp_connectors.router)
api_v1_router.include_router(supervisor.router)
api_v1_router.include_router(team.router)

__all__ = ["api_v1_router"]
