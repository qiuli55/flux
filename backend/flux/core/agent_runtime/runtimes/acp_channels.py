"""Isolated provider settings for ACP clients with documented BYOK channels."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import quote, urlsplit

from flux.core.agent_runtime.model_catalog import PROVIDER_ANTHROPIC, supports_provider
from flux.core.agent_runtime.runtimes.base import ModelChannel
from flux.errors import ConfigurationError

_PRIVATE_HOME = {
    "HOME": "",
    "USERPROFILE": "",
    "XDG_CONFIG_HOME": ".config",
    "XDG_DATA_HOME": ".local/share",
    "XDG_CACHE_HOME": ".cache",
    "APPDATA": "AppData/Roaming",
    "LOCALAPPDATA": "AppData/Local",
}


def prepare_acp_vault(
    runtime: str, run_dir: Path, model: str, channel: ModelChannel
) -> tuple[dict[str, str], tuple[str, ...]]:
    """Prepare a one-run profile. The key goes to the agent process environment only."""
    if not supports_provider(runtime, channel.provider):
        raise ConfigurationError(f"{runtime} CLI 不支持该密钥协议，当前可使用原生账号")
    if not model or not channel.api_key or not channel.base_url:
        raise ConfigurationError("密钥通道缺少模型、API Key 或 Base URL")

    try:
        home = run_dir.resolve() / "acp-home"
        home.mkdir(mode=0o700)
        env = {name: str(home / relative) for name, relative in _PRIVATE_HOME.items()}
        if runtime == "copilot":
            provider_type = "anthropic" if channel.provider == PROVIDER_ANTHROPIC else "openai"
            env.update(
                COPILOT_HOME=str(home / ".copilot"),
                COPILOT_CACHE_HOME=str(home / ".cache" / "copilot"),
                COPILOT_OFFLINE="true",
                COPILOT_MODEL=model,
                COPILOT_PROVIDER_TYPE=provider_type,
                COPILOT_PROVIDER_BASE_URL=channel.base_url,
                COPILOT_PROVIDER_API_KEY=channel.api_key,
            )
            if provider_type == "openai":
                env["COPILOT_PROVIDER_WIRE_API"] = (
                    "responses" if channel.wire_api == "responses" else "completions"
                )
            return env, (model,)

        parsed = urlsplit(channel.base_url)
        if not parsed.hostname or any(
            (parsed.username, parsed.password, parsed.query, parsed.fragment)
        ):
            raise ConfigurationError("Gemini Base URL 必须为不含凭据、查询或片段的 API 地址")
        endpoint = f"{parsed.netloc}{parsed.path.rstrip('/')}"
        model_id = f"gemini-api://{endpoint}/models/{quote(model.removeprefix('models/'), safe='')}"
        settings = home / ".gemini" / "antigravity-cli" / "settings.json"
        settings.parent.mkdir(parents=True, mode=0o700)
        settings.write_text(
            json.dumps(
                {
                    "modelProvider": "gemini",
                    "model": model,
                    "customModelsConfig": {
                        "customModels": [{"modelName": model_id, "label": model}],
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        env.update(
            GEMINI_API_KEY=channel.api_key,
            GOOGLE_GEMINI_BASE_URL=channel.base_url,
        )
        return env, (model_id, model)
    except (OSError, ValueError) as exc:
        raise ConfigurationError(f"{runtime} CLI 的密钥配置无法建立，请检查工作节点") from exc
