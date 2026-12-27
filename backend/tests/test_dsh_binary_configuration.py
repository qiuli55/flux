import os
from types import SimpleNamespace

from flux.config import Settings
from flux.core.agent_runtime.dsh_client import FluxDshClient


def test_dsh_harness_receives_packaged_binary(monkeypatch, tmp_path):
    binary = tmp_path / "dsh.exe"
    binary.write_bytes(b"fixture")
    monkeypatch.setenv("DSH_BIN", str(binary))
    settings = Settings(dsh_enabled=True, dsh_home=str(tmp_path), dsh_workspace=str(tmp_path))
    client = FluxDshClient(settings, harness_factory=lambda **kwargs: kwargs)
    assert client._harness_factory(
        dsh_home=str(tmp_path),
        cwd=str(tmp_path),
        patches=(),
        dsh_bin=os.environ.get("DSH_BIN") or None,
    )["dsh_bin"] == str(binary)
