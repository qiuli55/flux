"""执行 Agent 官方安装器生命周期（R1）。

覆盖：
- 仅有桌面端头 + env=local 才能安装 / 升级 / 卸载；Web 中文拒绝且不执行命令；
- 取消接入（DELETE /installations/{name}）不调用卸载；
- 安装结束后重新扫描，不自动接入；
- 卸载成功后登记同步清除；
- 卸载失败保留登记与本机事实，并给出中文原因；
- 官方命令按安装来源选择（brew / npm / standalone）。
"""

from __future__ import annotations

import time
from collections.abc import Sequence

import pytest
from fastapi.testclient import TestClient

from flux.config import Settings
from flux.container import Container
from flux.core.agent_runtime.adapters.base import CliAgentAdapter, CliAgentProbe
from flux.core.agent_runtime.installation import InstallationRepository, InstallationService
from flux.core.agent_runtime.installer import (
    SUPPORTED_AGENTS,
    AgentLifecycleService,
    LifecycleError,
    build_recipe,
    detect_source,
)
from flux.enums import AgentInstallStatus
from flux.main import create_app

PREFIX = "/api/v1"


class _StubAdapter(CliAgentAdapter):
    def __init__(self, name: str, *, installed: bool = True) -> None:
        self.name = name
        self.installed = installed
        self.scans = 0

    def discover(self) -> CliAgentProbe:
        self.scans += 1
        if not self.installed:
            return CliAgentProbe(
                name=self.name,
                adapter=self.name,
                status=AgentInstallStatus.NOT_INSTALLED,
                executable=self.name,
            )
        return CliAgentProbe(
            name=self.name,
            adapter=self.name,
            status=AgentInstallStatus.VERIFIED,
            executable=self.name,
            path=f"/usr/local/bin/{self.name}",
            version="1.2.3",
            auth_status="ok",
        )

    def get_version(self) -> str | None:
        return "1.2.3"

    def check_auth(self) -> str:
        return "ok"


class _Runner:
    """可替换的命令执行器：记录调用并按预设返回退出码。"""

    def __init__(self, code: int = 0) -> None:
        self.code = code
        self.calls: list[list[str]] = []

    async def __call__(
        self,
        argv: Sequence[str],
        on_line,
        timeout: float,  # noqa: ARG002
    ) -> int:
        self.calls.append(list(argv))
        on_line("official installer output")
        return self.code


def _wait(client: TestClient, service: AgentLifecycleService, job_id: str) -> dict:
    deadline = time.time() + 5
    while time.time() < deadline:
        body = client.get(PREFIX + f"/agent-lifecycle/jobs/{job_id}").json()
        if body.get("success") and body["data"]["settled"]:
            return body["data"]
        time.sleep(0.01)
    raise AssertionError("安装任务未在 5 秒内结束")


@pytest.fixture()
def local_client(settings: Settings, db_schema: None):
    """env=local 的应用（桌面端安装门禁要求本地环境）。"""
    local = settings.model_copy(update={"env": "local"})
    app = create_app(local)
    with TestClient(app) as client:
        yield client


def _wire(client: TestClient, runner: _Runner, *, installed: bool = True) -> _StubAdapter:
    container: Container = client.app.state.container
    adapter = _StubAdapter("codex", installed=installed)
    container.installations = InstallationService(
        InstallationRepository(container.session_factory), adapters=[adapter]
    )
    container.agent_lifecycle = AgentLifecycleService(
        container.installations, runner=runner, os_name="linux", timeout=5
    )
    return adapter


def _desktop(client: TestClient) -> dict[str, str]:
    return {"X-Flux-Desktop": "1"}


# ---------------------------------------------------------------- 门禁


def test_install_requires_desktop_header(local_client: TestClient) -> None:
    runner = _Runner()
    _wire(local_client, runner)
    response = local_client.post(PREFIX + "/agent-lifecycle/codex/install")
    assert response.status_code == 403
    assert response.json()["detail"] == "请在桌面端安装"
    assert runner.calls == []


def test_upgrade_requires_desktop_header(local_client: TestClient) -> None:
    runner = _Runner()
    _wire(local_client, runner)
    response = local_client.post(PREFIX + "/agent-lifecycle/codex/upgrade")
    assert response.status_code == 403
    assert response.json()["detail"] == "请在桌面端升级"
    assert runner.calls == []


def test_uninstall_requires_desktop_header(local_client: TestClient) -> None:
    runner = _Runner()
    _wire(local_client, runner)
    response = local_client.post(
        PREFIX + "/agent-lifecycle/codex/uninstall",
        json={"confirm": True},
    )
    assert response.status_code == 403
    assert response.json()["detail"] == "请在桌面端卸载"
    assert runner.calls == []


def test_install_rejected_when_env_is_not_local(client: TestClient) -> None:
    """默认测试 client 是 env=test：即使带了桌面头也不允许执行安装器。"""
    runner = _Runner()
    _wire(client, runner)
    response = client.post(PREFIX + "/agent-lifecycle/codex/install", headers=_desktop(client))
    assert response.status_code == 403
    assert response.json()["detail"] == "请在桌面端安装"
    assert runner.calls == []


def test_upgrade_rejected_when_env_is_not_local(client: TestClient) -> None:
    runner = _Runner()
    _wire(client, runner)
    response = client.post(PREFIX + "/agent-lifecycle/codex/upgrade", headers=_desktop(client))
    assert response.status_code == 403
    assert response.json()["detail"] == "请在桌面端升级"
    assert runner.calls == []


def test_uninstall_rejected_when_env_is_not_local(client: TestClient) -> None:
    runner = _Runner()
    _wire(client, runner)
    response = client.post(
        PREFIX + "/agent-lifecycle/codex/uninstall",
        headers=_desktop(client),
        json={"confirm": True},
    )
    assert response.status_code == 403
    assert response.json()["detail"] == "请在桌面端卸载"
    assert runner.calls == []


def test_uninstall_requires_confirmation(local_client: TestClient) -> None:
    runner = _Runner()
    _wire(local_client, runner)
    response = local_client.post(
        PREFIX + "/agent-lifecycle/codex/uninstall",
        headers=_desktop(local_client),
        json={"confirm": False},
    )
    assert response.status_code == 400
    assert "确认" in response.json()["message"]
    assert runner.calls == []


# ---------------------------------------------------------------- 安装


def test_install_runs_official_command_and_rescans(local_client: TestClient) -> None:
    runner = _Runner(code=0)
    adapter = _wire(local_client, runner, installed=False)
    # 扫描前登记表为空；CLI 未安装
    scans_before = adapter.scans

    response = local_client.post(
        PREFIX + "/agent-lifecycle/codex/install", headers=_desktop(local_client)
    )
    assert response.status_code == 200
    job = _wait(
        local_client,
        local_client.app.state.container.agent_lifecycle,
        response.json()["data"]["job_id"],
    )
    assert job["status"] == "succeeded"
    assert runner.calls, "必须真正调用官方安装命令"
    assert any("官方" in line or "install" in line for line in job["logs"])
    # 结束后重新扫描（扫描事实为准），且不自动接入（READY 只能由用户点「接入」产生）
    assert adapter.scans > scans_before
    rows = local_client.get(PREFIX + "/installations").json()["data"]
    assert rows and rows[0]["status"] != "READY"


def test_upgrade_uses_recipe_for_detected_source(local_client: TestClient) -> None:
    runner = _Runner(code=0)
    _wire(local_client, runner)
    response = local_client.post(
        PREFIX + "/agent-lifecycle/codex/upgrade", headers=_desktop(local_client)
    )
    assert response.status_code == 200
    _wait(
        local_client,
        local_client.app.state.container.agent_lifecycle,
        response.json()["data"]["job_id"],
    )
    assert runner.calls
    # 未扫描到 npm/brew 来源时，codex 走官方 standalone 安装脚本
    assert any("codex/install.sh" in part for call in runner.calls for part in call)


# ---------------------------------------------------------------- 卸载


def test_uninstall_success_removes_registration(local_client: TestClient) -> None:
    runner = _Runner(code=0)
    _wire(local_client, runner)
    local_client.post(PREFIX + "/installations/scan")
    assert local_client.get(PREFIX + "/installations").json()["metadata"]["count"] == 1

    response = local_client.post(
        PREFIX + "/agent-lifecycle/codex/uninstall",
        headers=_desktop(local_client),
        json={"confirm": True},
    )
    assert response.status_code == 200
    job = _wait(
        local_client,
        local_client.app.state.container.agent_lifecycle,
        response.json()["data"]["job_id"],
    )
    assert job["status"] == "succeeded"
    assert runner.calls
    # 卸载成功：Flux 登记同步清除
    assert local_client.get(PREFIX + "/installations").json()["metadata"]["count"] == 0


def test_uninstall_failure_keeps_registration_and_reports_chinese_reason(
    local_client: TestClient,
) -> None:
    runner = _Runner(code=1)
    _wire(local_client, runner)
    local_client.post(PREFIX + "/installations/scan")
    response = local_client.post(
        PREFIX + "/agent-lifecycle/codex/uninstall",
        headers=_desktop(local_client),
        json={"confirm": True},
    )
    job = _wait(
        local_client,
        local_client.app.state.container.agent_lifecycle,
        response.json()["data"]["job_id"],
    )
    assert job["status"] == "failed"
    assert "退出码 1" in job["error"]
    # 失败保留登记（真实状态仍可见），不把用户环境假装清掉
    rows = local_client.get(PREFIX + "/installations").json()["data"]
    assert [row["name"] for row in rows] == ["codex"]


def test_cancel_connect_does_not_call_uninstall(local_client: TestClient) -> None:
    """取消接入只是删 Flux 登记，不得调用任何卸载命令。"""
    runner = _Runner(code=0)
    _wire(local_client, runner)
    local_client.post(PREFIX + "/installations/scan")
    local_client.post(PREFIX + "/installations/connect", json={"agent": "codex"})
    removed = local_client.delete(PREFIX + "/installations/codex")
    assert removed.status_code == 200
    assert runner.calls == []
    assert local_client.get(PREFIX + "/installations").json()["metadata"]["count"] == 0


# ---------------------------------------------------------------- 配方


def test_detect_source() -> None:
    assert detect_source("/opt/homebrew/Cellar/claude-code/1/bin/claude") == "brew"
    assert detect_source("/usr/local/lib/node_modules/@openai/codex/bin/codex") == "npm"
    assert detect_source(r"C:\Users\me\AppData\Local\Microsoft\WindowsApps\codex.exe") == "winget"
    assert detect_source("/home/me/.local/bin/claude") == "standalone"
    assert detect_source(None) == "path"


#: 卸载 CLI 绝不能被实现成删除的用户配置 / 登录态目录名。
_CONFIG_DIR_NAMES = (".claude", ".codex")


def _targets_config_directory(part: str) -> bool:
    """判断 argv 的某一项是否就是 ``~/.claude`` / ``~/.codex`` 这类配置目录本身。

    只认「目录本身」：``~/.codex``、``~/.CODEX``、``/home/me/.codex``、
    ``C:\\Users\\me\\.codex`` 都算违规；``/home/me/.codex/bin/codex`` 只是删目录里
    的一个文件，不算。
    """
    text = str(part).strip().strip("'\"").replace("\\", "/").rstrip("/")
    lowered = text.lower()
    return any(lowered == name or lowered.endswith(f"/{name}") for name in _CONFIG_DIR_NAMES)


def test_recipes_follow_official_sources() -> None:
    brew = build_recipe("claude-code", "upgrade", os_name="darwin", source="brew")
    assert brew.argv == ("brew", "upgrade", "claude-code")
    winget = build_recipe("claude-code", "upgrade", os_name="win32", source="winget")
    assert winget.argv == ("winget", "upgrade", "Anthropic.ClaudeCode")
    native = build_recipe("claude-code", "upgrade", os_name="linux", source="standalone")
    assert native.argv == ("claude", "update")
    opencode = build_recipe("opencode", "uninstall", os_name="linux", source="path")
    assert opencode.argv == ("opencode", "uninstall", "--force")
    npm = build_recipe("codex", "uninstall", os_name="linux", source="npm")
    assert npm.argv == ("npm", "uninstall", "-g", "@openai/codex")

    # 回归锁：遍历所有 Agent × 平台 × 安装来源的卸载配方（3 × 3 × 5 = 45 组）。
    # 卸载 CLI 绝不能被实现成删除 ~/.claude / ~/.codex 等用户配置 / 登录态目录；
    # 目录判断不区分大小写，且只针对「目录本身」，不误伤「只删除目录里的可执行文件」。
    expected = {
        (agent, os_name, source)
        for agent in SUPPORTED_AGENTS
        for os_name in ("darwin", "linux", "win32")
        for source in ("brew", "npm", "winget", "standalone", "path")
    }
    built: set[tuple[str, str, str]] = set()
    for agent, os_name, source in sorted(expected):
        try:
            recipe = build_recipe(
                agent,
                "uninstall",
                os_name=os_name,
                source=source,
                # 中性的可执行文件路径：断言针对配方本身，而不是用户路径。
                executable_path="/opt/flux-test/bin/agent",
            )
        except LifecycleError as exc:
            raise AssertionError(f"{agent}/{os_name}/{source} 卸载配方构建失败：{exc}") from exc
        built.add((agent, os_name, source))
        for part in recipe.argv:
            assert not _targets_config_directory(part), (
                f"{agent}/{os_name}/{source} 卸载配方触碰用户配置目录：{part}"
            )
    missing = expected - built
    assert not missing, f"以下卸载组合未生成配方：{sorted(missing)}"
    assert len(built) == 45


def test_standalone_uninstall_only_removes_the_executable_file() -> None:
    """standalone / path 且无官方卸载命令时，只删扫描到的可执行文件本身。

    真实路径常常位于 ``~/.codex/bin/codex`` / ``~/.claude/local/claude`` 之下：
    必须删这个文件，绝不能把 ``~/.codex`` / ``~/.claude`` 整个目录当目标。
    """
    cases = [
        (
            "codex",
            "linux",
            "/home/me/.codex/bin/codex",
            ("rm", "-f", "/home/me/.codex/bin/codex"),
        ),
        (
            "claude-code",
            "darwin",
            "/Users/me/.claude/local/claude",
            ("rm", "-f", "/Users/me/.claude/local/claude"),
        ),
        (
            "codex",
            "linux",
            "~/.codex/bin/codex",
            ("rm", "-f", "~/.codex/bin/codex"),
        ),
        (
            "codex",
            "win32",
            r"C:\Users\me\.codex\codex.exe",
            ("cmd", "/c", "del", "/f", "/q", r"C:\Users\me\.codex\codex.exe"),
        ),
    ]
    for agent, os_name, path, expected in cases:
        recipe = build_recipe(
            agent,
            "uninstall",
            os_name=os_name,
            source="standalone",
            executable_path=path,
        )
        assert recipe.argv == expected
        # 只删文件：没有递归删除，也没有把配置目录本身当作目标。
        assert not any(part in ("-r", "-rf", "-R", "rmdir") for part in recipe.argv)
        assert recipe.argv[-1] == path
        for part in recipe.argv:
            assert not _targets_config_directory(part), (
                f"{agent}/{os_name} 卸载把配置目录当成了删除目标：{part}"
            )
