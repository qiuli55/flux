from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends

from flux.api.deps import get_container
from flux.api.response import ok
from flux.container import Container
from flux.core.agent_runtime.runtimes.base import KNOWN_RUNTIMES
from flux.core.runtime_updates import resolve_runtime

router = APIRouter(prefix="/runtime-updates", tags=["runtime-updates"])


@router.get("/inventory")
async def runtime_inventory(container: Container = Depends(get_container)) -> dict[str, object]:
    """Read local execution facts without probing the network or running installers."""
    installations = {row.name: row for row in await container.installations.list()}
    checked_at = datetime.now(timezone.utc)
    items = []
    for runtime_id in KNOWN_RUNTIMES:
        last_execution = await container.run_repo.latest_for_runtime(runtime_id)
        items.append(
            resolve_runtime(
                container.settings,
                runtime_id,
                installation=installations.get(runtime_id),
                last_execution=last_execution,
                checked_at=checked_at,
            )
        )
    node_id = str(getattr(container.settings, "commerce_device_id", "") or "local")
    return ok(
        {
            "node_id": node_id,
            "manager_api": 1,
            "catalog_state": "unconfigured",
            "catalog_revision": 0,
            "checked_at": checked_at.isoformat().replace("+00:00", "Z"),
            "items": items,
        }
    )


__all__ = ["router"]
