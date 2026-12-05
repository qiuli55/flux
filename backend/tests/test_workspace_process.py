"""Windows command deadlines must not depend on a descendant closing its stdout."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from flux.core.agent_runtime.platforms import is_alive
from flux.core.workspace_process import run_workspace_command


@pytest.mark.skipif(os.name != "nt", reason="exercises native Windows Job Objects")
def test_windows_timeout_reaps_descendants_and_keeps_output(tmp_path: Path) -> None:
    script = (
        "import subprocess, sys, time\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(40)'])\n"
        "print(child.pid, flush=True)\n"
        "print('started', file=sys.stderr, flush=True)\n"
        "time.sleep(40)\n"
    )
    started = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired) as failure:
        run_workspace_command([sys.executable, "-c", script], cwd=tmp_path, timeout=2.0)

    assert time.monotonic() - started < 6.0
    assert failure.value.stderr.strip() == "started"
    assert not is_alive(int(failure.value.stdout.strip()))
