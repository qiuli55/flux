#!/usr/bin/env python3
"""机械检查 QA-01 夹具：文件名含 success 的 response.status 必须是 2xx。

同时拒绝「错误类文件名却是 2xx」这类名字与内容不符的夹具
（文件名含 success 的除外，例如 success-status-error 表示 HTTP 200 且探活 status=error）。

用法（仓库根目录或任意目录均可）：

    python docs/qa/qa-01/scripts/check_sample_names.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

SAMPLES_ROOT = Path(__file__).resolve().parents[1] / "samples"

ERROR_MARKERS = (
    "-error",
    "_error",
    "-conflict",
    "-unavailable",
    "-not-found",
    "-unauthenticated",
    "-validation",
    "-bad-",
    "-empty",
)


def _status(path: Path) -> int | None:
    data = json.loads(path.read_text(encoding="utf-8"))
    status = data.get("response", {}).get("status")
    return status if isinstance(status, int) else None


def check(root: Path = SAMPLES_ROOT) -> list[str]:
    errors: list[str] = []
    files = sorted(p for p in root.rglob("*.json") if p.is_file())
    if not files:
        errors.append(f"未找到夹具：{root}")
        return errors
    for path in files:
        name = path.name
        status = _status(path)
        rel = path.relative_to(root)
        if "success" in name:
            if status is None or not (200 <= status < 300):
                errors.append(f"{rel}: 文件名含 success，但 response.status={status}（必须是 2xx）")
            continue
        if any(marker in name for marker in ERROR_MARKERS):
            if status is None or status < 400:
                errors.append(f"{rel}: 错误类文件名，但 response.status={status}（必须是 4xx/5xx）")
    return errors


def main() -> int:
    errors = check()
    if errors:
        print("夹具文件名与内容不符：", file=sys.stderr)
        for item in errors:
            print(f" - {item}", file=sys.stderr)
        return 1
    print(f"ok: 已扫描 {SAMPLES_ROOT}，文件名含 success 的夹具均为 2xx，错误类文件名均为 4xx/5xx")
    return 0


if __name__ == "__main__":
    sys.exit(main())
