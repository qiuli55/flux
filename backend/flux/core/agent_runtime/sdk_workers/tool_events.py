"""Project vendor tool metadata only. Never stringify arbitrary SDK payloads."""

from typing import Any


def activity(call_id: str, name: str, args: Any = None, *, failed: bool | None = None):
    data = {"call_id": call_id, "name": name[:80]}
    if failed is not None:
        return "tool_result", {
            **data,
            "status": "failed" if failed else "completed",
            "is_error": failed,
        }
    if isinstance(args, dict):
        for field in ("file_path", "path", "filePath", "target_file", "pattern"):
            value = args.get(field)
            if isinstance(value, str) and value:
                data["detail"] = value[:600]
                break
    return "tool_call", data
