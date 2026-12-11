"""Desktop approval evidence stays available when the associated repo's status times out."""

from __future__ import annotations

import json
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from flux.core.virtual_workspace.apply_engine import ApplyEngine
from flux.main import create_app
from flux.models.workspace import VirtualChange
from tests.conftest import python_script


@pytest.mark.skipif(shutil.which("git") is None, reason="requires real Git")
def test_approval_evidence_survives_git_status_timeout_and_duplicate_approval(
    apply_settings,
    db_schema: None,
    workspace_root: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def git(*args: str) -> str:
        return subprocess.check_output(["git", *args], cwd=workspace_root, text=True).strip()

    target = workspace_root / "answer.txt"
    writes: list[Path] = []
    write = ApplyEngine._write

    def count_write(change: VirtualChange, path: Path) -> None:
        writes.append(path)
        write(change, path)

    monkeypatch.setattr(ApplyEngine, "_write", staticmethod(count_write))
    git("init", "-q")
    target.write_text("old\n", encoding="utf-8")
    git("add", "-A")
    git(
        "-c",
        "user.name=Flux Test",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "-qm",
        "fixture",
    )
    head = git("rev-parse", "HEAD")

    # Only the status refresh uses this temporary Git config. The command still
    # runs the real repository's git status and blocks in its configured fsmonitor.
    slow = tmp_path / "status-monitor"
    slow.write_text("#!/bin/sh\nsleep 1\n", encoding="utf-8")
    slow.chmod(0o700)
    count_path = tmp_path / "checks.txt"
    check = tmp_path / "check.py"
    check.write_text(
        "from pathlib import Path\n"
        f"marker = Path({str(count_path)!r})\n"
        "with marker.open('a') as evidence: evidence.write('run\\n')\n"
        "assert Path('answer.txt').read_text() == 'approved\\n'\n"
        "print('PASS answer_keeps_its_expected_value')\n",
        encoding="utf-8",
    )
    app = create_app(
        apply_settings.model_copy(
            update={
                "git_timeout_seconds": 0.2,
                "test_command": python_script(check),
            }
        )
    )
    with TestClient(app) as client:
        project = client.post(
            "/api/v1/projects",
            json={
                "name": "Timeout fixture",
                "repository": str(workspace_root),
            },
        ).json()["data"]
        change = client.portal.call(
            lambda: app.state.container.workspace.propose(
                file_path="answer.txt",
                original_content="old\n",
                proposed_content="approved\n",
                project_id=project["id"],
            )
        )
        change_id = str(change.id)
        body = {"change_ids": [change_id]}
        gate = Barrier(2, timeout=5)

        def approve():
            gate.wait()
            return client.post("/api/v1/workspace/apply", json=body)

        with ThreadPoolExecutor(max_workers=2) as executor:
            first, second = executor.submit(approve), executor.submit(approve)
            results = sorted(
                [first.result(), second.result()], key=lambda response: response.status_code
            )
        applied, duplicate = results
        assert [response.status_code for response in results] == [200, 409], [
            r.text for r in results
        ]
        result = applied.json()["data"][0]
        assert result["verification"]["status"] == "passed"
        assert result["verification"]["output"] == "PASS answer_keeps_its_expected_value"
        assert result["project_id"] == project["id"]

        git("config", "core.fsmonitor", slow.as_posix())
        try:
            timeout = client.get("/api/v1/git/status")
        finally:
            git("config", "--unset", "core.fsmonitor")
        assert timeout.status_code == 500, timeout.text
        assert timeout.json()["code"] == "git_failed"
        assert timeout.json()["data"]["args"][0] == "status"
        assert timeout.json()["data"]["timeout_seconds"] == 0.2
        persisted = client.get(f"/api/v1/workspace/changes/{change_id}")
        assert persisted.json()["data"] == result
        listed = client.get("/api/v1/workspace/changes", params={"project_id": project["id"]})
        assert listed.json()["data"] == [result]
        repeated = client.post("/api/v1/workspace/apply", json=body)
        assert repeated.status_code == 409, repeated.text
        assert client.get(f"/api/v1/workspace/changes/{change_id}").json()["data"] == result
        assert target.read_text(encoding="utf-8") == "approved\n"
        assert count_path.read_text(encoding="utf-8") == "run\n"
        assert writes == [target]
        assert git("rev-parse", "HEAD") == head
        assert git("diff", "--cached", "--name-only") == ""
        print(
            "APPROVAL_EVIDENCE",
            json.dumps(
                {
                    "git_status": {"http": timeout.status_code, **timeout.json()},
                    "persisted": {
                        key: result[key]
                        for key in ("id", "project_id", "file_path", "status", "verification")
                    },
                    "duplicate": duplicate.status_code,
                    "repeated": repeated.status_code,
                    "file_writes": len(writes),
                    "test_runs": 1,
                    "git_head": head,
                },
                ensure_ascii=False,
            ),
        )
