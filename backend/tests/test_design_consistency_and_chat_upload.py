"""设计稿渲染一致性（image.src 缓存失效 + 裁切）与创作作品聊天附件测试。"""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from flux.api.v1.artifacts import _format_design_for_chat
from flux.core.attachment_store import resolve_upload
from flux.core.design_compile import compile_node
from flux.core.design_preview import _cache_path
from flux.core.design_render import render_capture_html

PREFIX = "/api/v1"


def test_replacing_image_src_updates_ir_html_and_preview_cache_path(tmp_path: Path) -> None:
    def _doc(src: str) -> dict:
        return {
            "id": "mag-1",
            "name": "杂志首页",
            "version": 3,
            "screens": [
                {
                    "id": "home",
                    "name": "首页",
                    "w": 390,
                    "h": 844,
                    "bg": "#FFFFFF",
                    "nodes": [
                        {
                            "id": "cover",
                            "type": "image",
                            "name": "首页封面",
                            "x": 0,
                            "y": 0,
                            "w": 390,
                            "h": 240,
                            "src": src,
                            "fit": "cover",
                            "focusX": 0.3,
                            "focusY": 0.5,
                        }
                    ],
                }
            ],
        }

    doc_a = _doc("https://cdn.example.com/cover-a.jpg")
    doc_b = _doc("https://cdn.example.com/cover-b.jpg")

    ir_a = compile_node(doc_a["screens"][0]["nodes"][0])
    ir_b = compile_node(doc_b["screens"][0]["nodes"][0])
    assert ir_a is not None and ir_b is not None
    assert ir_a["image"]["src"] == "https://cdn.example.com/cover-a.jpg"
    assert ir_b["image"]["src"] == "https://cdn.example.com/cover-b.jpg"
    assert ir_a["image"]["posX"] == 0.3

    html_a, meta_a = render_capture_html(doc_a)
    html_b, meta_b = render_capture_html(doc_b)
    assert "cover-a.jpg" in html_a
    assert "cover-b.jpg" in html_b
    assert "object-fit:cover;object-position:30% 50%" in html_a
    assert html_a != html_b

    # 即使版本号仍是 v3，替换封面后 PNG 缓存路径也必须变化，绝不命中旧图
    cache_a = _cache_path(tmp_path, doc_a, meta_a, 2.0, html_a)
    cache_b = _cache_path(tmp_path, doc_b, meta_b, 2.0, html_b)
    assert cache_a != cache_b


def test_format_design_for_chat_includes_screens_version_cover_and_card_gap() -> None:
    doc = {
        "id": "mag-1",
        "name": "杂志双画板",
        "version": 4,
        "screens": [
            {
                "id": "home",
                "name": "杂志首页",
                "w": 390,
                "h": 844,
                "nodes": [
                    {
                        "id": "cover",
                        "type": "image",
                        "name": "封面图",
                        "x": 16,
                        "y": 16,
                        "w": 358,
                        "h": 200,
                        "src": "https://cdn.example.com/hero.jpg",
                        "fit": "cover",
                        "focusX": 0.25,
                        "focusY": 0.5,
                    },
                    {
                        "id": "c1",
                        "type": "card",
                        "name": "卡片1",
                        "x": 16,
                        "y": 240,
                        "w": 358,
                        "h": 100,
                    },
                    {
                        "id": "c2",
                        "type": "card",
                        "name": "卡片2",
                        "x": 16,
                        "y": 356,
                        "w": 358,
                        "h": 100,
                    },
                    {
                        "id": "c3",
                        "type": "card",
                        "name": "卡片3",
                        "x": 16,
                        "y": 472,
                        "w": 358,
                        "h": 100,
                    },
                ],
            },
            {
                "id": "detail",
                "name": "文章详情",
                "w": 390,
                "h": 844,
                "nodes": [
                    {
                        "id": "t2",
                        "type": "text",
                        "name": "文章标题",
                        "x": 20,
                        "y": 40,
                        "w": 350,
                        "h": 48,
                        "text": "冬日建筑光影录",
                        "fontSize": 22,
                        "fontWeight": 700,
                    }
                ],
            },
        ],
    }

    md, version = _format_design_for_chat(doc, artifact_id="design:mag-1")
    assert version == 4
    assert "v4" in md
    assert "杂志首页" in md
    assert "文章详情" in md
    assert "冬日建筑光影录" in md
    assert "卡片1 -> 卡片2: 16px" in md
    assert "卡片2 -> 卡片3: 16px" in md
    assert "hero.jpg" in md


def test_artifact_chat_upload_endpoint_for_doc_and_page(client: TestClient) -> None:
    created = client.post(
        f"{PREFIX}/artifacts",
        json={
            "type": "doc",
            "title": "设计评审纪要",
            "content": "# 结论\n\n## 封面裁切\n保留人物右侧留白。",
        },
    )
    assert created.status_code == 200
    artifact_id = created.json()["data"]["id"]

    uploaded_resp = client.post(f"{PREFIX}/artifacts/{artifact_id}/chat-upload", json={})
    assert uploaded_resp.status_code == 200
    data = uploaded_resp.json()["data"]
    assert data["artifact_id"] == artifact_id
    assert data["version"] == 1
    assert data["name"].endswith("-v1.md")

    stored = resolve_upload(client.app.state.container.settings, data["id"])
    assert stored is not None
    content = Path(stored.path).read_text(encoding="utf-8")
    assert "设计评审纪要" in content
    assert "固定版本：`v1`" in content
    assert "保留人物右侧留白" in content
