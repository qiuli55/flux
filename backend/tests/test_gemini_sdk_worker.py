import sys
from types import SimpleNamespace

import pytest

from flux.core.agent_runtime.sdk_workers import gemini
from flux.errors import ConfigurationError


@pytest.mark.asyncio
@pytest.mark.parametrize("finish", ["STOP", None, "MAX_TOKENS"])
async def test_gemini_requires_complete_stream(monkeypatch, finish):
    seen = []

    class Client:
        def __init__(self, **kwargs):
            assert kwargs["api_key"] == "temporary"
            assert kwargs["http_options"]["base_url"] == "http://127.0.0.1:9100"
            self.aio = self.models = self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def generate_content_stream(self, model, contents):
            assert (model, contents) == ("demo", "hi")

            async def stream():
                yield SimpleNamespace(text="ok", candidates=[SimpleNamespace(finish_reason=finish)])

            return stream()

    monkeypatch.setitem(
        sys.modules, "google", SimpleNamespace(genai=SimpleNamespace(Client=Client))
    )

    async def emit(kind, data):
        seen.append((kind, data))

    req = dict(
        model="demo",
        instruction="hi",
        permission_mode="normal",
        channel=dict(provider="gemini", base_url="http://127.0.0.1:9100", api_key="temporary"),
    )
    if finish == "STOP":
        assert (await gemini.run(req, emit))["text"] == "ok"
    else:
        with pytest.raises(ConfigurationError):
            await gemini.run(req, emit)
    assert seen == [("message", {"delta": "ok"})]
    req["channel"]["provider"] = "openai_compatible"
    with pytest.raises(ConfigurationError):
        await gemini.run(req, emit)


def test_gemini_catalog_matches_native_sdk_protocol():
    from flux.core.agent_runtime.model_catalog import supports_key, supports_provider

    assert supports_key("gemini", "gemini", base_url="https://gateway.example")
    for provider in ("openai_compatible", "openai", "deepseek", "anthropic"):
        assert not supports_provider("gemini", provider)
        assert not supports_key("gemini", provider, base_url="https://gateway.example/v1")
