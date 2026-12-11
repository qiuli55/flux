"""Resolve and update the authoritative send preference of a Flux account."""

from urllib.parse import quote, urlsplit

import httpx

from flux.cloud.memory_sync import load_device_credentials
from flux.config import Settings
from flux.errors import AIOSError, ConflictError


def device_preference_route(settings: Settings) -> tuple[str, str, str] | None:
    credentials = load_device_credentials(settings.device_credentials_path)
    if credentials is None:
        return None
    path = f"/api/devices/{quote(credentials.device_id, safe='')}/chat-preferences"
    return path, credentials.token, credentials.device_id


async def request_cloud_preference(
    settings: Settings,
    route: tuple[str, str],
    *,
    update: dict | None = None,
) -> dict:
    base_url = settings.cloud_base_url.rstrip("/")
    path, token = route
    if urlsplit(base_url).scheme != "https":
        raise AIOSError(
            "账号云发送设置要求 HTTPS", code="chat_preferences_unavailable", http_status=503
        )
    headers = {"Authorization": f"Bearer {token}"}
    owner = settings.assistant_cloud_owner_id.strip()
    if owner and path.startswith("/api/devices/"):
        headers["X-Flux-Account-Id"] = owner
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.request(
                "PATCH" if update is not None else "GET",
                base_url + path,
                json=update,
                headers=headers,
            )
        if response.status_code == 409 and update is not None:
            raise ConflictError("发送设置已更新，请同步后重试", code="chat_preferences_changed")
        response.raise_for_status()
        data = response.json()
        mode = data.get("send_while_running")
        revision = data.get("revision")
        if mode not in ("queue", "interrupt") or type(revision) is not int or revision < 0:
            raise ValueError("invalid chat preference response")
        return {"send_while_running": mode, "revision": revision}
    except (httpx.HTTPError, ValueError, AttributeError) as exc:
        raise AIOSError(
            "账号云发送设置暂不可用，请保留草稿并重试",
            code="chat_preferences_unavailable",
            http_status=503,
        ) from exc
