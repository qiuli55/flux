"""Discover locally installed ACP agents without starting a model session."""

from __future__ import annotations

import os
from dataclasses import replace

from flux.core.agent_runtime.adapters.base import CliAgentProbe
from flux.core.agent_runtime.adapters.generic import GenericCliAdapter
from flux.enums import AgentInstallStatus
from flux.errors import ValidationError

ACP_COMMANDS: dict[str, tuple[str, tuple[str, ...]]] = {
    "cursor": ("cursor-agent", ("acp",)),
    "antigravity": ("agy", ("acp",)),
    "kiro": ("kiro-cli", ("acp",)),
    "copilot": ("copilot", ("--acp", "--stdio")),
    "gemini": ("gemini", ("--acp",)),
}


class AcpAdapter(GenericCliAdapter):
    def __init__(self, name: str) -> None:
        executable, _ = ACP_COMMANDS[name]
        super().__init__(name=name, executable=executable, capabilities=("acp", "stream", "plan"))

    @property
    def binary_env(self) -> str:
        return f"FLUX_{self.name.upper()}_CLI_BINARY"

    def _resolve_path(self) -> str | None:
        override = os.environ.get(self.binary_env)
        if override:
            self._path = self._which(override)
            return self._path
        return super()._resolve_path()

    def discover(self) -> CliAgentProbe:
        probe = super().discover()
        if not probe.path:
            return probe
        _, args = ACP_COMMANDS[self.name]
        help_args = ("acp", "--help") if args[0] == "acp" else ("--help",)
        try:
            code, help_text = self._probe((probe.path, *help_args), timeout=5)
        except (OSError, TimeoutError):
            code, help_text = 1, ""
        supported = code == 0 and (
            "acp" in help_text.lower() or "agent client protocol" in help_text.lower()
        )
        if not supported or not probe.version:
            return replace(
                probe,
                status=AgentInstallStatus.DISCOVERED,
                detail={"reason": "CLI 未通过 ACP 版本探测，请更新到支持 ACP 的版本"},
            )
        return replace(probe, status=AgentInstallStatus.VERIFIED)

    def verify(self) -> CliAgentProbe:
        probe = self.discover()
        if probe.path and probe.status is not AgentInstallStatus.VERIFIED:
            raise ValidationError(probe.detail["reason"], details={"agent": self.name})
        return probe
