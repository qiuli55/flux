"""Artifacts API 测试：页面 / 文档落库，设计稿只做 Luma 投影。"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterator

import httpx
import pytest
from fastapi.testclient import TestClient

from flux.api.v1 import artifacts as artifacts_api
from flux.api.v1 import designs
from flux.config import Settings
from flux.core.artifacts.content import (
    ASSET_MAX_FILES,
    ASSET_MAX_TOTAL_BYTES,
    MAX_CONTENT_BYTES,
)
from flux.core.page_thumbnail import reset_thumbnail_state
from flux.main import create_app

PREFIX = "/api/v1"

EDITABLE_PAGE = (
    "<!doctype html>\n"
    "<html><head><title>茶</title></head>\n"
    "<body>\n"
    '  <h1 data-flux-editable="title" data-flux-editable-label="页面标题" '
    'data-flux-editable-max-length="60">一杯好茶，一段留白。</h1>\n'
    '  <a class="cta" href="/menu" data-flux-editable="cta" '
    'data-flux-editable-label="按钮文字" data-flux-editable-max-length="20">了解今日茶单</a>\n'
    '  <section data-flux-editable="background" data-flux-editable-type="color" '
    'data-flux-editable-label="背景颜色" '
    'data-flux-editable-options="#FFFCF7, #F5F1EA,#F7E3D9" '
    'style="padding: 24px; background-color: #fffcf7; color: #333">内容</section>\n'
    '  <p class="untouched" style="x">不要动</p>\n'
    "</body></html>"
)


def _create_page(client: TestClient, content: str = EDITABLE_PAGE) -> dict:
    created = client.post(
        f"{PREFIX}/artifacts",
        json={"type": "page", "title": "可编辑页面", "content": content},
    )
    assert created.status_code == 200
    return created.json()["data"]


def _mock_client(handler: Callable[[httpx.Request], httpx.Response]):
    transport = httpx.MockTransport(handler)
    return httpx.AsyncClient(transport=transport, base_url="http://design.test")


@pytest.fixture()
def artifacts_client(settings: Settings, db_schema: None) -> Iterator[tuple[TestClient, dict]]:
    app = create_app(settings)
    holder: dict[str, Callable[[httpx.Request], httpx.Response]] = {
        "handler": lambda request: httpx.Response(200, json={"ok": True, "designs": []})
    }

    def override():
        return _mock_client(holder["handler"])

    app.dependency_overrides[designs.design_client] = override
    artifacts_api.clear_design_snapshot_cache()
    reset_thumbnail_state()
    try:
        with TestClient(app) as test_client:
            yield test_client, holder
    finally:
        artifacts_api.clear_design_snapshot_cache()
        reset_thumbnail_state()
        app.dependency_overrides.clear()


def test_page_artifact_crud(artifacts_client) -> None:
    client, _ = artifacts_client
    created = client.post(
        f"{PREFIX}/artifacts",
        json={"type": "page", "title": "落地页", "content": "<h1>Hi</h1>"},
    )
    assert created.status_code == 200
    artifact = created.json()["data"]
    assert artifact["type"] == "page"
    assert artifact["version"] == 1
    assert artifact["content"] == "<h1>Hi</h1>"

    listed = client.get(f"{PREFIX}/artifacts", params={"type": "page"})
    data = listed.json()["data"]
    assert [item["title"] for item in data] == ["落地页"]
    assert "content" not in data[0]
    assert data[0]["summary"] == "<h1>Hi</h1>"

    updated = client.put(
        f"{PREFIX}/artifacts/{artifact['id']}",
        json={"title": "落地页 v2", "base_version": 1},
    )
    assert updated.status_code == 200
    assert updated.json()["data"]["version"] == 2

    stale = client.put(
        f"{PREFIX}/artifacts/{artifact['id']}",
        json={"base_version": 1},
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "artifact_conflict"

    assert client.delete(f"{PREFIX}/artifacts/{artifact['id']}").status_code == 200
    assert client.get(f"{PREFIX}/artifacts/{artifact['id']}").status_code == 404


def test_reject_design_type_on_create(artifacts_client) -> None:
    client, _ = artifacts_client
    response = client.post(f"{PREFIX}/artifacts", json={"type": "design", "title": "设计稿"})
    assert response.status_code == 400
    assert response.json()["code"] == "bad_request"


def test_designs_are_projected_into_list(artifacts_client) -> None:
    client, holder = artifacts_client
    design = {
        "id": "landing-a",
        "name": "首页投稿",
        "description": "三屏落地页",
        "version": 4,
        "screens": [{}, {}],
        "updated_at": "2026-11-22T10:00:00+00:00",
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/landing-a"):
            return httpx.Response(200, json={"ok": True, "design": design})
        return httpx.Response(200, json={"ok": True, "designs": [design]})

    holder["handler"] = handler
    client.post(f"{PREFIX}/artifacts", json={"type": "doc", "title": "发布说明"})

    response = client.get(f"{PREFIX}/artifacts")
    assert response.status_code == 200
    body = response.json()
    assert body["metadata"]["design_available"] is True
    data = body["data"]
    assert {item["type"] for item in data} == {"design", "doc"}
    projected = next(item for item in data if item["type"] == "design")
    assert projected["id"] == "design:landing-a"
    assert projected["screen_count"] == 2
    assert "thumbnail_url" not in projected

    detail = client.get(f"{PREFIX}/artifacts/design:landing-a")
    assert detail.status_code == 200
    assert detail.json()["data"]["title"] == "首页投稿"


def test_design_failure_does_not_block_stored_artifacts(artifacts_client) -> None:
    client, holder = artifacts_client

    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    holder["handler"] = boom
    client.post(f"{PREFIX}/artifacts", json={"type": "doc", "title": "离线文档"})

    response = client.get(f"{PREFIX}/artifacts")
    assert response.status_code == 200
    body = response.json()
    assert [item["title"] for item in body["data"]] == ["离线文档"]
    assert body["metadata"]["design_available"] is False

    # doc / page 列表不并设计稿，但仍要给出可达性。
    doc_only = client.get(f"{PREFIX}/artifacts", params={"type": "doc"}).json()
    assert doc_only["metadata"]["design_available"] is False


def test_design_update_and_delete_rejected(artifacts_client) -> None:
    client, _ = artifacts_client
    assert client.put(f"{PREFIX}/artifacts/design:x", json={"title": "改"}).status_code == 400
    assert client.delete(f"{PREFIX}/artifacts/design:x").status_code == 400
    assert client.post(f"{PREFIX}/artifacts/design:x/pin").status_code == 400
    assert client.get(f"{PREFIX}/artifacts/design:x/versions").status_code == 400


def test_extended_fields_and_html_title(artifacts_client) -> None:
    client, _ = artifacts_client
    html = (
        "<!doctype html><html><head><title>真实标题</title></head><body><h1>Hi</h1></body></html>"
    )
    created = client.post(
        f"{PREFIX}/artifacts",
        json={
            "type": "page",
            "title": "参数标题不应覆盖标签",
            "content": html,
            "description": "画廊副标题",
            "icon": "chart",
            "label": "初版",
            "capabilities": {"downloads": {}},
            "contract": "latest",
            "pinned": True,
        },
    )
    assert created.status_code == 200
    data = created.json()["data"]
    assert data["title"] == "真实标题"
    assert data["description"] == "画廊副标题"
    assert data["icon"] == "chart"
    assert data["label"] == "初版"
    assert data["capabilities"] == {"downloads": {}}
    assert data["contract"] == "latest"
    assert data["pinned"] is True
    assert data["version"] == 1

    listed = client.get(f"{PREFIX}/artifacts", params={"type": "page"}).json()["data"][0]
    assert listed["description"] == "画廊副标题"
    assert listed["pinned"] is True
    assert "content" not in listed

    # 省略 capabilities → 沿用已存声明，不会被顺手清空。
    carried = client.put(
        f"{PREFIX}/artifacts/{data['id']}",
        json={"icon": "map"},
    )
    assert carried.status_code == 200
    assert carried.json()["data"]["version"] == 2
    assert carried.json()["data"]["capabilities"] == {"downloads": {}}
    assert carried.json()["data"]["description"] == "画廊副标题"

    updated = client.put(
        f"{PREFIX}/artifacts/{data['id']}",
        json={
            "description": "新副标题",
            "icon": "map",
            "label": "二版",
            "capabilities": {},
            "contract": "",
        },
    )
    assert updated.status_code == 200
    changed = updated.json()["data"]
    assert changed["version"] == 3
    assert changed["description"] == "新副标题"
    assert changed["icon"] == "map"
    assert changed["label"] == "二版"
    assert changed["capabilities"] == {}
    assert changed["contract"] is None
    assert changed["title"] == "真实标题"

    # 更新时也不能用参数覆盖 HTML 里已有的 <title>。
    retitled = client.put(f"{PREFIX}/artifacts/{data['id']}", json={"title": "想覆盖"})
    assert retitled.status_code == 200
    assert retitled.json()["data"]["title"] == "真实标题"


def test_content_validation_rejects_replacement_char_and_oversize(artifacts_client) -> None:
    client, _ = artifacts_client
    bad = client.post(
        f"{PREFIX}/artifacts",
        json={"type": "page", "content": "<p>ok</p>\n坏字符�"},
    )
    assert bad.status_code == 422
    details = bad.json()["data"]
    assert details["reason"] == "invalid_encoding"
    assert details["position"]["line"] == 2

    oversize = client.post(
        f"{PREFIX}/artifacts",
        json={"type": "doc", "content": "a" * (MAX_CONTENT_BYTES + 1)},
    )
    assert oversize.status_code == 422
    assert oversize.json()["data"]["reason"] == "content_too_large"


def test_version_history_written_and_read(artifacts_client) -> None:
    client, _ = artifacts_client
    created = client.post(
        f"{PREFIX}/artifacts",
        json={"type": "doc", "title": "版本测试", "content": "# v1"},
    ).json()["data"]
    artifact_id = created["id"]

    put = client.put(
        f"{PREFIX}/artifacts/{artifact_id}",
        json={"title": "版本测试 v2", "content": "# v2"},
    )
    assert put.status_code == 200
    assert put.json()["data"]["version"] == 2

    # 只改描述也应有快照：历史是「正文 / 元数据写入」的历史，不只是正文。
    put2 = client.put(
        f"{PREFIX}/artifacts/{artifact_id}",
        json={"description": "第三版说明"},
    )
    assert put2.json()["data"]["version"] == 3

    versions = client.get(f"{PREFIX}/artifacts/{artifact_id}/versions")
    assert versions.status_code == 200
    body = versions.json()
    assert body["metadata"]["total"] == 3
    assert [item["version"] for item in body["data"]] == [3, 2, 1]
    assert all("content" not in item for item in body["data"])

    first = client.get(f"{PREFIX}/artifacts/{artifact_id}/versions/1")
    assert first.status_code == 200
    snapshot = first.json()["data"]
    assert snapshot["title"] == "版本测试"
    assert snapshot["content"] == "# v1"
    assert snapshot["capabilities"] == {}

    missing = client.get(f"{PREFIX}/artifacts/{artifact_id}/versions/99")
    assert missing.status_code == 404


def test_base_version_conflict_returns_current_and_force_overwrites(artifacts_client) -> None:
    client, _ = artifacts_client
    created = client.post(
        f"{PREFIX}/artifacts",
        json={"type": "doc", "title": "冲突", "content": "# v1"},
    ).json()["data"]
    artifact_id = created["id"]
    client.put(f"{PREFIX}/artifacts/{artifact_id}", json={"content": "# v2"})

    stale = client.put(
        f"{PREFIX}/artifacts/{artifact_id}",
        json={"content": "# stale", "base_version": 1},
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "artifact_conflict"
    current = stale.json()["data"]
    assert current["version"] == 2
    assert current["content"] == "# v2"
    assert current["title"] == "冲突"

    forced = client.put(
        f"{PREFIX}/artifacts/{artifact_id}",
        json={"content": "# forced", "base_version": 1, "force": True},
    )
    assert forced.status_code == 200
    assert forced.json()["data"]["version"] == 3
    assert forced.json()["data"]["content"] == "# forced"


def test_list_pagination_and_next_page_token(artifacts_client) -> None:
    client, _ = artifacts_client
    for index in range(3):
        client.post(
            f"{PREFIX}/artifacts",
            json={"type": "doc", "title": f"分页 {index}", "content": f"# {index}"},
        )

    everything = client.get(f"{PREFIX}/artifacts").json()
    assert len(everything["data"]) == 3
    assert everything["metadata"]["total"] == 3

    first = client.get(f"{PREFIX}/artifacts", params={"limit": 2}).json()
    assert len(first["data"]) == 2
    token = first["metadata"]["next_page_token"]
    assert token

    second = client.get(f"{PREFIX}/artifacts", params={"limit": 2, "page_token": token}).json()
    assert len(second["data"]) == 1
    assert second["metadata"]["next_page_token"] is None


def test_list_types_endpoint(artifacts_client) -> None:
    client, _ = artifacts_client
    response = client.get(f"{PREFIX}/artifacts/types")
    assert response.status_code == 200
    types = {item["type"]: item for item in response.json()["data"]}
    assert set(types) == {"page", "doc", "design"}
    assert types["design"]["stored"] is False
    assert "只读" in types["design"]["description"]


def test_pin_and_unpin(artifacts_client) -> None:
    client, _ = artifacts_client
    created = client.post(
        f"{PREFIX}/artifacts", json={"type": "doc", "title": "钉选", "content": "# x"}
    ).json()["data"]
    artifact_id = created["id"]

    pinned = client.post(f"{PREFIX}/artifacts/{artifact_id}/pin")
    assert pinned.status_code == 200
    assert pinned.json()["data"]["pinned"] is True
    assert pinned.json()["data"]["version"] == 1
    assert client.get(f"{PREFIX}/artifacts/{artifact_id}").json()["data"]["pinned"] is True

    unpinned = client.post(f"{PREFIX}/artifacts/{artifact_id}/unpin")
    assert unpinned.status_code == 200
    assert unpinned.json()["data"]["pinned"] is False
    assert client.get(f"{PREFIX}/artifacts/{artifact_id}").json()["data"]["version"] == 1


def test_asset_upload_list_download_delete_and_usage(artifacts_client) -> None:
    client, _ = artifacts_client
    created = client.post(
        f"{PREFIX}/artifacts", json={"type": "doc", "title": "带资产", "content": "# x"}
    ).json()["data"]
    artifact_id = created["id"]

    uploaded = client.post(
        f"{PREFIX}/artifacts/{artifact_id}/assets",
        params={"name": "note.txt", "mime": "text/plain"},
        content=b"hello",
    )
    assert uploaded.status_code == 200
    asset = uploaded.json()["data"]
    assert len(asset["id"]) == 32
    assert asset["file_name"] == "note.txt"
    assert asset["content_type"] == "text/plain"
    assert asset["size_bytes"] == 5
    assert len(asset["sha256"]) == 64
    assert "storage_path" not in asset
    assert uploaded.json()["metadata"]["usage"]["files"] == 1

    listed = client.get(f"{PREFIX}/artifacts/{artifact_id}/assets").json()
    assert [item["id"] for item in listed["data"]["assets"]] == [asset["id"]]
    usage = listed["data"]["usage"]
    assert usage == {
        "files": 1,
        "bytes": 5,
        "max_files": ASSET_MAX_FILES,
        "max_bytes": ASSET_MAX_TOTAL_BYTES,
    }

    download = client.get(f"{PREFIX}/artifacts/{artifact_id}/assets/{asset['id']}")
    assert download.status_code == 200
    assert download.content == b"hello"
    assert download.headers["content-type"].startswith("text/plain")
    assert "attachment" in download.headers["content-disposition"]

    deleted = client.delete(f"{PREFIX}/artifacts/{artifact_id}/assets/{asset['id']}")
    assert deleted.status_code == 200
    assert deleted.json()["data"]["deleted"] is True
    assert deleted.json()["metadata"]["usage"]["files"] == 0
    assert client.get(f"{PREFIX}/artifacts/{artifact_id}/assets/{asset['id']}").status_code == 404


def test_asset_rejects_unsupported_type_and_empty_file(artifacts_client) -> None:
    client, _ = artifacts_client
    created = client.post(
        f"{PREFIX}/artifacts", json={"type": "doc", "title": "资产校验", "content": "# x"}
    ).json()["data"]
    artifact_id = created["id"]

    unsupported = client.post(
        f"{PREFIX}/artifacts/{artifact_id}/assets",
        params={"name": "page.html", "mime": "text/html"},
        content=b"<h1>x</h1>",
    )
    assert unsupported.status_code == 422
    assert unsupported.json()["data"]["reason"] == "unsupported_content_type"

    empty = client.post(
        f"{PREFIX}/artifacts/{artifact_id}/assets",
        params={"name": "empty.txt", "mime": "text/plain"},
        content=b"",
    )
    assert empty.status_code == 422
    assert empty.json()["data"]["reason"] == "empty_file"


def test_list_page_thumbnail_url_and_design_available(artifacts_client, monkeypatch) -> None:
    client, _ = artifacts_client
    monkeypatch.setattr(artifacts_api, "find_chromium", lambda: "/usr/bin/chromium")
    page = _create_page(client)
    doc = client.post(
        f"{PREFIX}/artifacts", json={"type": "doc", "title": "文档", "content": "# x"}
    ).json()["data"]

    body = client.get(f"{PREFIX}/artifacts").json()
    assert body["metadata"]["design_available"] is True
    by_id = {item["id"]: item for item in body["data"]}
    assert by_id[page["id"]]["thumbnail_url"] == (f"{PREFIX}/artifacts/{page['id']}/thumbnail.png")
    assert "thumbnail_url" not in by_id[doc["id"]]

    # 只要 doc 时不再把设计稿并进列表，但仍要给出可达性。
    doc_only = client.get(f"{PREFIX}/artifacts", params={"type": "doc"}).json()
    assert doc_only["metadata"]["design_available"] is True
    assert [item["id"] for item in doc_only["data"]] == [doc["id"]]
    assert "thumbnail_url" not in doc_only["data"][0]


def test_editable_get_put_roundtrip_and_history(artifacts_client) -> None:
    client, _ = artifacts_client
    page = _create_page(client)
    artifact_id = page["id"]

    first = client.get(f"{PREFIX}/artifacts/{artifact_id}/editable")
    assert first.status_code == 200
    body = first.json()["data"]
    assert body["version"] == 1
    assert [field["key"] for field in body["fields"]] == ["title", "cta", "background"]
    assert body["fields"][2]["value"] == "#FFFCF7"
    assert body["nested_ignored"] is False
    assert body["nested_ignored_keys"] == []

    updated = client.put(
        f"{PREFIX}/artifacts/{artifact_id}/editable",
        json={
            "base_version": 1,
            "values": {
                "title": "新标题",
                "cta": "马上看看",
                "background": "#f5f1ea",
            },
        },
    )
    assert updated.status_code == 200
    artifact = updated.json()["data"]
    assert artifact["version"] == 2
    assert "新标题" in artifact["content"]
    assert "马上看看" in artifact["content"]
    assert "background-color: #F5F1EA" in artifact["content"]
    assert '<p class="untouched" style="x">不要动</p>' in artifact["content"]

    again = client.get(f"{PREFIX}/artifacts/{artifact_id}/editable").json()["data"]
    assert again["version"] == 2
    values = {field["key"]: field["value"] for field in again["fields"]}
    assert values == {
        "title": "新标题",
        "cta": "马上看看",
        "background": "#F5F1EA",
    }

    versions = client.get(f"{PREFIX}/artifacts/{artifact_id}/versions").json()
    assert [item["version"] for item in versions["data"]] == [2, 1]
    snapshot = client.get(f"{PREFIX}/artifacts/{artifact_id}/versions/1").json()["data"]
    assert snapshot["content"] == EDITABLE_PAGE


def test_editable_conflict_returns_current_and_force_overwrites(artifacts_client) -> None:
    client, _ = artifacts_client
    page = _create_page(client)
    artifact_id = page["id"]
    client.put(
        f"{PREFIX}/artifacts/{artifact_id}/editable",
        json={"base_version": 1, "values": {"title": "第一次"}},
    )

    stale = client.put(
        f"{PREFIX}/artifacts/{artifact_id}/editable",
        json={"base_version": 1, "values": {"title": "过期修改"}},
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "artifact_conflict"
    current = stale.json()["data"]["current"]
    assert current["version"] == 2
    assert "第一次" in current["content"]

    # 冲突没有落盘。
    detail = client.get(f"{PREFIX}/artifacts/{artifact_id}").json()["data"]
    assert detail["version"] == 2
    assert "第一次" in detail["content"]
    assert "过期修改" not in detail["content"]

    forced = client.put(
        f"{PREFIX}/artifacts/{artifact_id}/editable",
        json={"base_version": 1, "force": True, "values": {"title": "强制覆盖"}},
    )
    assert forced.status_code == 200
    assert forced.json()["data"]["version"] == 3
    assert "强制覆盖" in forced.json()["data"]["content"]


def test_editable_rejects_doc_design_and_missing(artifacts_client) -> None:
    client, _ = artifacts_client
    doc = client.post(
        f"{PREFIX}/artifacts", json={"type": "doc", "title": "文档", "content": "# x"}
    ).json()["data"]
    payload = {"base_version": 1, "values": {"title": "改"}}

    assert client.get(f"{PREFIX}/artifacts/{doc['id']}/editable").status_code == 400
    assert client.put(f"{PREFIX}/artifacts/{doc['id']}/editable", json=payload).status_code == 400
    assert client.get(f"{PREFIX}/artifacts/design:landing/editable").status_code == 400
    assert (
        client.put(f"{PREFIX}/artifacts/design:landing/editable", json=payload).status_code == 400
    )
    missing = "00000000-0000-0000-0000-000000000000"
    assert client.get(f"{PREFIX}/artifacts/{missing}/editable").status_code == 404
    assert client.put(f"{PREFIX}/artifacts/{missing}/editable", json=payload).status_code == 404


def test_editable_rejects_bad_payloads_and_values(artifacts_client) -> None:
    client, _ = artifacts_client
    page = _create_page(client)
    url = f"{PREFIX}/artifacts/{page['id']}/editable"

    bad_requests = [
        {"values": {"title": "x"}},
        {"base_version": True, "values": {"title": "x"}},
        {"base_version": 1, "values": ["title"]},
        {"base_version": 1, "values": {"title": 1}},
        {"base_version": 1, "values": {"nope": "x"}},
        {"base_version": 1, "force": "yes", "values": {"title": "x"}},
    ]
    for payload in bad_requests:
        response = client.put(url, json=payload)
        assert response.status_code == 400, payload
        assert response.json()["code"] == "bad_request"

    too_long = client.put(url, json={"base_version": 1, "values": {"title": "长" * 61}})
    assert too_long.status_code == 422
    assert too_long.json()["data"]["reason"] == "text_too_long"

    bad_color = client.put(url, json={"base_version": 1, "values": {"background": "red"}})
    assert bad_color.status_code == 422
    assert bad_color.json()["data"]["reason"] == "invalid_color"

    outside_options = client.put(url, json={"base_version": 1, "values": {"background": "#123456"}})
    assert outside_options.status_code == 422
    assert outside_options.json()["data"]["reason"] == "color_not_in_options"

    # 所有失败请求都没有改正文、没有升版本。
    detail = client.get(f"{PREFIX}/artifacts/{page['id']}").json()["data"]
    assert detail["version"] == 1
    assert detail["content"] == EDITABLE_PAGE


def test_editable_empty_values_is_ok_without_bumping_version(artifacts_client) -> None:
    client, _ = artifacts_client
    page = _create_page(client)
    url = f"{PREFIX}/artifacts/{page['id']}/editable"

    response = client.put(url, json={"base_version": 1, "values": {}})
    assert response.status_code == 200
    body = response.json()["data"]
    assert body["version"] == 1
    assert body["content"] == EDITABLE_PAGE
    # 不追加历史快照。
    versions = client.get(f"{PREFIX}/artifacts/{page['id']}/versions").json()
    assert [item["version"] for item in versions["data"]] == [1]

    # 过期 base_version 与有值时一致：不 force → 409，force → 200 但仍不升版本。
    first = client.put(url, json={"base_version": 1, "values": {"title": "第一次"}})
    assert first.status_code == 200
    stale = client.put(url, json={"base_version": 1, "values": {}})
    assert stale.status_code == 409
    assert stale.json()["code"] == "artifact_conflict"
    assert stale.json()["data"]["current"]["version"] == 2

    forced = client.put(url, json={"base_version": 1, "values": {}, "force": True})
    assert forced.status_code == 200
    assert forced.json()["data"]["version"] == 2
    assert "第一次" in forced.json()["data"]["content"]


def test_editable_labels_are_chinese_not_keys(artifacts_client) -> None:
    client, _ = artifacts_client
    page = _create_page(
        client,
        content=(
            "<body>"
            '<h1 data-flux-editable="title">标题</h1>'
            '<p data-flux-editable="subtitle">副标题</p>'
            '<img data-flux-editable="hero" data-flux-editable-type="image" '
            'src="https://cdn.example/hero.png">'
            "</body>"
        ),
    )
    fields = client.get(f"{PREFIX}/artifacts/{page['id']}/editable").json()["data"]["fields"]
    labels = {field["key"]: field["label"] for field in fields}
    assert labels == {"title": "文字 1", "subtitle": "文字 2", "hero": "图片 1"}
    assert all(label != key for key, label in labels.items())
    assert fields[1]["type"] == "text"
    assert fields[2]["type"] == "image"
    assert fields[2]["value"] == "https://cdn.example/hero.png"


def test_editable_unknown_type_is_hidden_and_rejected(artifacts_client) -> None:
    client, _ = artifacts_client
    page = _create_page(
        client,
        content=(
            "<body>"
            '<div data-flux-editable="raw" data-flux-editable-type="html"><b>x</b></div>'
            "</body>"
        ),
    )
    body = client.get(f"{PREFIX}/artifacts/{page['id']}/editable").json()["data"]
    assert body["fields"] == []

    response = client.put(
        f"{PREFIX}/artifacts/{page['id']}/editable",
        json={"base_version": 1, "values": {"raw": "y"}},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "bad_request"


def test_editable_nested_declarations_are_reported_and_rejected(artifacts_client) -> None:
    client, _ = artifacts_client
    nested_page = (
        "<body>"
        '<div data-flux-editable="outer">A'
        '<span data-flux-editable="inner">B</span>C</div>'
        "</body>"
    )
    page = _create_page(client, content=nested_page)

    body = client.get(f"{PREFIX}/artifacts/{page['id']}/editable").json()["data"]
    assert [field["key"] for field in body["fields"]] == ["outer"]
    assert body["nested_ignored"] is True
    assert body["nested_ignored_keys"] == ["inner"]

    response = client.put(
        f"{PREFIX}/artifacts/{page['id']}/editable",
        json={"base_version": 1, "values": {"outer": "只改外层"}},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"
    assert response.json()["data"]["reason"] == "nested_editable"
    assert "嵌套" in response.json()["message"]

    # 原 HTML 与版本都没变。
    detail = client.get(f"{PREFIX}/artifacts/{page['id']}").json()["data"]
    assert detail["version"] == 1
    assert detail["content"] == nested_page


def test_thumbnail_png_returns_image(artifacts_client, monkeypatch) -> None:
    client, _ = artifacts_client
    page = _create_page(client)
    calls: dict = {}

    async def fake_render(artifact_id, version, content, *, refresh, cache_dir):
        calls.update(artifact_id=artifact_id, version=version, content=content, refresh=refresh)
        return (
            b"\x89PNG\r\n\x1a\nfake",
            {"width": 390, "height": 546, "scale": 2.0, "cached": False},
        )

    monkeypatch.setattr(artifacts_api, "render_page_thumbnail_png", fake_render)
    response = client.get(f"{PREFIX}/artifacts/{page['id']}/thumbnail.png")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.content.startswith(b"\x89PNG")
    assert response.headers["x-thumbnail-version"] == "1"
    assert response.headers["x-thumbnail-size"] == "390x546"
    assert response.headers["x-thumbnail-cached"] == "0"
    assert calls == {
        "artifact_id": page["id"],
        "version": 1,
        "content": EDITABLE_PAGE,
        "refresh": False,
    }


def test_thumbnail_png_without_chromium_is_unavailable(artifacts_client, monkeypatch) -> None:
    client, _ = artifacts_client
    page = _create_page(client)

    async def fake_render(*args, **kwargs):
        raise artifacts_api.PreviewUnavailable("本机没有可用的 Chromium")

    monkeypatch.setattr(artifacts_api, "render_page_thumbnail_png", fake_render)
    monkeypatch.setattr(artifacts_api, "find_chromium", lambda: None)

    response = client.get(f"{PREFIX}/artifacts/{page['id']}/thumbnail.png")
    assert response.status_code == 503
    assert response.json()["code"] == "thumbnail_unavailable"
    assert "Chromium" in response.json()["message"]

    # Chromium 不可用时列表省略字段（不是 null），App 按类型图标降级。
    listed = client.get(f"{PREFIX}/artifacts", params={"type": "page"})
    assert listed.status_code == 200
    assert "thumbnail_url" not in listed.json()["data"][0]

    # 探测到可执行文件时列表仍给 URL。
    monkeypatch.setattr(artifacts_api, "find_chromium", lambda: "/usr/bin/chromium")
    listed_again = client.get(f"{PREFIX}/artifacts", params={"type": "page"})
    assert listed_again.status_code == 200
    assert listed_again.json()["data"][0]["thumbnail_url"].endswith("/thumbnail.png")


def test_thumbnail_rejects_doc_design_and_missing(artifacts_client) -> None:
    client, _ = artifacts_client
    doc = client.post(
        f"{PREFIX}/artifacts", json={"type": "doc", "title": "文档", "content": "# x"}
    ).json()["data"]

    assert client.get(f"{PREFIX}/artifacts/{doc['id']}/thumbnail.png").status_code == 400
    assert client.get(f"{PREFIX}/artifacts/design:landing/thumbnail.png").status_code == 400
    missing = "00000000-0000-0000-0000-000000000000"
    assert client.get(f"{PREFIX}/artifacts/{missing}/thumbnail.png").status_code == 404


def test_design_snapshot_is_cached_between_list_requests(artifacts_client) -> None:
    client, holder = artifacts_client
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={"ok": True, "designs": []})

    holder["handler"] = handler
    for _ in range(3):
        response = client.get(f"{PREFIX}/artifacts")
        assert response.status_code == 200
        assert response.json()["metadata"]["design_available"] is True
    assert calls == ["/api/designs"]


def test_design_snapshot_cache_expires_after_30_seconds(artifacts_client, monkeypatch) -> None:
    client, holder = artifacts_client
    clock = {"now": 1000.0}
    monkeypatch.setattr(artifacts_api, "_now", lambda: clock["now"])
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={"ok": True, "designs": []})

    holder["handler"] = handler
    assert client.get(f"{PREFIX}/artifacts").status_code == 200
    clock["now"] += 29.0
    assert client.get(f"{PREFIX}/artifacts").status_code == 200
    assert len(calls) == 1

    clock["now"] += 1.5  # 超过 30 秒
    assert client.get(f"{PREFIX}/artifacts").status_code == 200
    assert len(calls) == 2


def test_design_snapshot_timeout_uses_two_seconds_and_is_cached(
    artifacts_client, monkeypatch
) -> None:
    client, _ = artifacts_client
    captured: dict[str, object] = {"calls": 0}

    async def fake_get(self, url, **kwargs):
        captured["calls"] = int(captured["calls"]) + 1
        captured["timeout"] = kwargs.get("timeout")
        raise httpx.TimeoutException("timed out", request=httpx.Request("GET", url))

    # 真正拦截 httpx 调用，证明 2 秒短超时确实传到了下游，而不是只测墙钟。
    monkeypatch.setattr(httpx.AsyncClient, "get", fake_get)
    started = time.perf_counter()
    first = client.get(f"{PREFIX}/artifacts")
    assert time.perf_counter() - started < 5.0
    assert first.status_code == 200
    assert first.json()["metadata"]["design_available"] is False
    assert captured["timeout"] == 2.0

    # 失败结果也被缓存：第二次不再打上游，也不会再传超时。
    second = client.get(f"{PREFIX}/artifacts")
    assert second.status_code == 200
    assert second.json()["metadata"]["design_available"] is False
    assert captured["calls"] == 1
    assert captured["timeout"] == 2.0


@pytest.mark.parametrize("failure", ["http_500", "connect_error"])
def test_design_snapshot_failure_is_false_and_cached(artifacts_client, failure: str) -> None:
    client, holder = artifacts_client
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if failure == "http_500":
            return httpx.Response(500, json={"ok": False, "error": "boom"})
        raise httpx.ConnectError("down", request=request)

    holder["handler"] = handler
    for _ in range(2):
        response = client.get(f"{PREFIX}/artifacts", params={"type": "doc"})
        assert response.status_code == 200
        assert response.json()["metadata"]["design_available"] is False
    assert calls["count"] == 1
