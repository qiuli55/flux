"""聊天附件上传（手机端「+」传文件走这里）。

用裸请求体（`application/octet-stream`）+ 查询参数传文件名，不依赖 python-multipart：
文件最大 50MB，分块落盘，请求体超限时直接 4xx 并删掉半成品。

上传先于任务存在——新对话可以先把文件加进来，发送时再把 upload_id 交给任务消息。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Query, Request

from flux.api.deps import get_container
from flux.api.response import ok
from flux.container import Container
from flux.core.attachment_store import save_upload

router = APIRouter(prefix="/uploads", tags=["uploads"])


@router.post("")
async def create_upload(
    request: Request,
    name: str = Query(..., min_length=1, max_length=200, description="原始文件名"),
    mime: str = Query(default="", max_length=200, description="客户端给的 MIME，可留空"),
    container: Container = Depends(get_container),
) -> dict[str, object]:
    """收一个附件：返回 upload_id 与失效时间。

    绝对路径（`path`）只保留在内部 `UploadedFile` / `meta.json` 中供执行 Agent 读取，
    HTTP 响应不再交给 App（04 第 7.1 节：去掉服务器路径）。这是对旧客户端的
    潜在破坏性变更，已在交付说明中标注。
    """
    uploaded = await save_upload(container.settings, name=name, mime=mime, chunks=request.stream())
    data = uploaded.to_dict()
    data.pop("path", None)
    ttl_days = max(int(getattr(container.settings, "uploads_ttl_days", 7) or 0), 0)
    expires_at = datetime.now(timezone.utc) + timedelta(days=ttl_days)
    data["expires_at"] = expires_at.isoformat()
    return ok(data)
