from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from flux.core.agent_runtime.runtimes import sdk
from flux.core.agent_runtime.runtimes.base import DEFAULT_RUNTIME
from flux.core.agent_runtime.runtimes.routing import execution_backend_for
from flux.enums import AgentInstallStatus


def _field(value: Any, name: str) -> Any:
    if isinstance(value, dict):
        return value.get(name)
    return getattr(value, name, None)


def _iso(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        current = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        return current.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return str(value)


def _last_execution_version(last_execution: Any) -> str | None:
    snapshot = _field(last_execution, "execution_snapshot") or {}
    for source in (
        last_execution,
        _field(last_execution, "runtime_binding"),
        snapshot,
        snapshot.get("runtime_binding") if isinstance(snapshot, dict) else None,
    ):
        version = _field(source, "sdk_version") or _field(source, "cli_version")
        if version:
            return str(version)
    return None


def resolve_runtime(
    settings: Any,
    runtime_id: str,
    *,
    installation: Any = None,
    last_execution: Any = None,
    checked_at: datetime | None = None,
) -> dict[str, Any]:
    """Resolve current execution facts without network access or system changes."""
    name = runtime_id.strip().lower()
    backend = execution_backend_for(settings, name)
    auth_state = str(_field(installation, "auth_status") or "unknown")
    reasons = ["catalog_unconfigured"]
    sdk_version = None
    runtime_state = "unknown"

    if name == DEFAULT_RUNTIME:
        runtime_state = "ready"
        management = "bundled"
    elif backend == "sdk":
        inspection = sdk.inspect_sdk(name)
        sdk_version = inspection.sdk_version
        runtime_state = inspection.state
        management = "external"
        reasons.append(inspection.reason_code)
    elif backend == "legacy_cli":
        management = "external"
        ready = str(_field(installation, "status") or "") == AgentInstallStatus.READY.value
        runtime_state = "ready" if ready else "missing"
        reasons.append("legacy_cli_diagnostic")
    else:
        management = "unavailable"
        runtime_state = "unsupported"
        reasons.append("runtime_not_registered")

    return {
        "runtime_id": name,
        "management": management,
        "execution_backend": backend,
        "runtime_state": runtime_state,
        "auth_state": auth_state,
        "active_release_id": None,
        "sdk_version": sdk_version,
        "adapter_version": None,
        "generation": 0,
        "catalog_state": "unconfigured",
        "update_state": "unknown",
        "checked_at": _iso(checked_at or datetime.now(timezone.utc)),
        "last_execution_at": _iso(_field(last_execution, "created_at")),
        "last_execution_version": _last_execution_version(last_execution),
        "allowed_actions": [],
        "reason_codes": list(dict.fromkeys(reasons)),
        "cli_version": _field(installation, "version"),
        "cli_path": _field(installation, "path"),
        "recommended_release_id": None,
        "active_runs": 0,
        "job_id": None,
    }


__all__ = ["resolve_runtime"]
