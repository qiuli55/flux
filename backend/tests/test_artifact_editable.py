"""可编辑项解析 / 回写纯函数，以及缩略图缓存键与 URL 组装。"""

from __future__ import annotations

import pytest

from flux.core import page_thumbnail as page_thumbnail_module
from flux.core.artifacts.editable import (
    DEFAULT_TEXT_MAX_LENGTH,
    apply_values,
    extract_fields,
    scan_page,
)
from flux.core.page_thumbnail import (
    THUMBNAIL_HEIGHT,
    THUMBNAIL_WIDTH,
    page_thumbnail_cache_path,
    page_thumbnail_url,
    render_page_thumbnail_png,
)
from flux.errors import BadRequestError, ValidationError

PAGE = (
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


def test_no_declarations_returns_empty() -> None:
    assert extract_fields("<html><body><h1>没有声明</h1></body></html>") == []


def test_declared_fields_shape_and_order() -> None:
    assert extract_fields(PAGE) == [
        {
            "key": "title",
            "label": "页面标题",
            "type": "text",
            "value": "一杯好茶，一段留白。",
            "max_length": 60,
        },
        {
            "key": "cta",
            "label": "按钮文字",
            "type": "text",
            "value": "了解今日茶单",
            "max_length": 20,
        },
        {
            "key": "background",
            "label": "背景颜色",
            "type": "color",
            "value": "#FFFCF7",
            "options": ["#FFFCF7", "#F5F1EA", "#F7E3D9"],
        },
    ]


def test_text_content_strips_edges_but_keeps_inner_whitespace() -> None:
    markup = '<div data-flux-editable="x">\n  你好 <span>世界</span> &amp; 留白 \n</div>'
    [field] = extract_fields(markup)
    assert field["value"] == "你好 世界 & 留白"


def test_missing_label_falls_back_to_numbered_chinese() -> None:
    [field] = extract_fields('<p data-flux-editable="headline">标题</p>')
    # 不显示英文 key；即使只有一项也带序号。
    assert field["label"] == "文字 1"
    assert field["label"] != "headline"
    assert field["max_length"] == DEFAULT_TEXT_MAX_LENGTH
    assert field["type"] == "text"


def test_fallback_labels_number_per_type_and_keep_explicit_labels() -> None:
    markup = (
        '<p data-flux-editable="a">A</p>'
        '<p data-flux-editable="b">B</p>'
        '<p data-flux-editable="c" data-flux-editable-label="自定义标签">C</p>'
        '<p data-flux-editable="d">D</p>'
        '<div data-flux-editable="e" data-flux-editable-type="color" '
        'style="background-color: #112233">E</div>'
        '<img data-flux-editable="f" data-flux-editable-type="image" '
        'src="https://cdn.example/f.png">'
    )
    fields = {field["key"]: field for field in extract_fields(markup)}
    assert fields["a"]["label"] == "文字 1"
    assert fields["b"]["label"] == "文字 2"
    # 已填写的 label 原样保留，也不占用编号。
    assert fields["c"]["label"] == "自定义标签"
    assert fields["d"]["label"] == "文字 3"
    assert fields["e"]["label"] == "颜色 1"
    assert fields["f"]["label"] == "图片 1"


def test_unknown_type_nodes_are_ignored() -> None:
    for kind in ("rich", "foo", "html"):
        markup = f'<p data-flux-editable="x" data-flux-editable-type="{kind}">内容</p>'
        assert extract_fields(markup) == []
        with pytest.raises(BadRequestError):
            apply_values(markup, {"x": "内容"})


def test_image_field_prefers_src_then_data_value() -> None:
    [from_src] = extract_fields(
        '<img data-flux-editable="hero" data-flux-editable-type="image" '
        'data-flux-editable-value="https://cdn.example/old.png" '
        'src="https://cdn.example/new.png">'
    )
    assert from_src == {
        "key": "hero",
        "label": "图片 1",
        "type": "image",
        "value": "https://cdn.example/new.png",
    }
    [from_value] = extract_fields(
        '<div data-flux-editable="hero" data-flux-editable-type="image" '
        'data-flux-editable-value="https://cdn.example/only.png"></div>'
    )
    assert from_value["value"] == "https://cdn.example/only.png"


def test_image_put_rewrites_src_and_syncs_data_value() -> None:
    markup = (
        '<div data-flux-editable="hero" data-flux-editable-type="image" '
        'data-flux-editable-value="https://cdn.example/old.png"></div>'
    )
    updated = apply_values(markup, {"hero": "https://cdn.example/new.png"})
    assert 'src="https://cdn.example/new.png"' in updated
    assert 'data-flux-editable-value="https://cdn.example/new.png"' in updated

    void = '<img data-flux-editable="hero" data-flux-editable-type="image" src="https://a/x.png">'
    assert 'src="https://b/y.png"' in apply_values(void, {"hero": "https://b/y.png"})


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "data:image/png;base64,AAAA",
        "file:///etc/passwd",
        "ftp://example.com/a.png",
        "//example.com/a.png",
        "https://",
        "",
        "<img src=x onerror=alert(1)>",
        "https://example.com/a b.png",
    ],
)
def test_image_rejects_unsafe_urls(url: str) -> None:
    markup = '<img data-flux-editable="hero" data-flux-editable-type="image" src="https://a/x.png">'
    with pytest.raises(ValidationError) as excinfo:
        apply_values(markup, {"hero": url})
    assert excinfo.value.code == "validation_error"
    assert excinfo.value.details["reason"] == "invalid_image_url"


def test_color_falls_back_to_data_value_and_ignores_invalid_options() -> None:
    markup = (
        '<div data-flux-editable="c" data-flux-editable-type="color" '
        'data-flux-editable-options="#abcdef, nope, #ABCDEF, #12345" '
        'data-flux-editable-value="#ff8800">x</div>'
    )
    [field] = extract_fields(markup)
    assert field["value"] == "#FF8800"
    assert field["options"] == ["#ABCDEF"]


def test_apply_text_escapes_and_preserves_undeclared_markup() -> None:
    updated = apply_values(
        PAGE,
        {
            "title": "<script>alert(1)</script> & \"q\" 'a'",
            "background": "#f5f1ea",
        },
    )
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &amp; &quot;q&quot; &#x27;a&#x27;" in updated
    assert "<script>alert(1)</script>" not in updated
    # 未声明的段落、文档头与 section 之后的空白原样保留。
    assert '<p class="untouched" style="x">不要动</p>' in updated
    assert updated.startswith(PAGE[: PAGE.index("<h1")])
    assert updated.endswith(PAGE[PAGE.index("</section>") :])
    # 只改 background-color，其它 style 属性与顺序不变。
    assert 'style="padding: 24px; background-color: #F5F1EA; color: #333"' in updated
    # 没提交的 cta 保持原值。
    assert "了解今日茶单" in updated


def test_apply_color_adds_style_and_syncs_data_value() -> None:
    markup = (
        '<div data-flux-editable="c" data-flux-editable-type="color" '
        'data-flux-editable-value="#000000">x</div>'
    )
    updated = apply_values(markup, {"c": "#abcdef"})
    assert 'style="background-color: #ABCDEF"' in updated
    assert 'data-flux-editable-value="#ABCDEF"' in updated


def test_apply_color_replaces_background_shorthand_fallback_value() -> None:
    markup = (
        '<div data-flux-editable="c" data-flux-editable-type="color" '
        'style="background: #112233; border: 1px solid red">x</div>'
    )
    updated = apply_values(markup, {"c": "#AABBCC"})
    # 已有 background-color 时只改它；这里没有，则追加 background-color 覆盖简写。
    assert 'style="background: #112233; border: 1px solid red; background-color: #AABBCC"' in (
        updated
    )


@pytest.mark.parametrize("color", ["red", "#fff", "#GGGGGG", "", "#1234567"])
def test_invalid_colors_are_rejected(color: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        apply_values(PAGE, {"background": color})
    assert excinfo.value.code == "validation_error"
    assert excinfo.value.details["reason"] == "invalid_color"


def test_color_outside_options_is_rejected() -> None:
    with pytest.raises(ValidationError) as excinfo:
        apply_values(PAGE, {"background": "#123456"})
    assert excinfo.value.details["reason"] == "color_not_in_options"


def test_text_over_max_length_is_rejected() -> None:
    with pytest.raises(ValidationError) as excinfo:
        apply_values(PAGE, {"title": "长" * 61})
    assert excinfo.value.details["reason"] == "text_too_long"


def test_unknown_key_is_rejected() -> None:
    with pytest.raises(BadRequestError) as excinfo:
        apply_values(PAGE, {"nope": "x"})
    assert excinfo.value.code == "bad_request"
    assert "nope" in excinfo.value.message


def test_non_string_value_is_rejected() -> None:
    with pytest.raises(BadRequestError):
        apply_values(PAGE, {"title": 1})  # type: ignore[dict-item]


def test_duplicate_key_updates_every_node() -> None:
    markup = '<p data-flux-editable="a">一</p><p data-flux-editable="a">二</p>'
    assert extract_fields(markup)[0]["value"] == "一"
    assert apply_values(markup, {"a": "新"}) == (
        '<p data-flux-editable="a">新</p><p data-flux-editable="a">新</p>'
    )


def test_malformed_html_degrades_without_crashing() -> None:
    # 未闭合的 text 节点不进入字段列表；color 只看开始标签，仍可读取。
    assert extract_fields('<div><span data-flux-editable="title">未闭合') == []
    [field] = extract_fields(
        '<div data-flux-editable="c" data-flux-editable-type="color" '
        'style="background-color: #ffffff">未闭合'
    )
    assert field["value"] == "#FFFFFF"
    # color 只改开始标签，未闭合也能安全回写。
    assert 'style="background-color: #000000"' in apply_values(
        '<div data-flux-editable="c" data-flux-editable-type="color" '
        'style="background-color: #ffffff">未闭合',
        {"c": "#000000"},
    )


def test_nested_declarations_are_reported_on_get() -> None:
    markup = (
        '<div data-flux-editable="outer">A'
        '<span data-flux-editable="inner">B<i data-flux-editable="deep">C</i></span>'
        '<b data-flux-editable="inner">重复</b>'
        "</div>"
    )
    page = scan_page(markup)
    # 只返回最外层字段；内层按文档顺序去重后报出来。
    assert [field["key"] for field in page.fields] == ["outer"]
    assert page.nested_ignored is True
    assert page.nested_ignored_keys == ["inner", "deep"]


def test_unknown_nested_type_does_not_count_as_nested() -> None:
    markup = (
        '<div data-flux-editable="outer">A'
        '<p data-flux-editable="inner" data-flux-editable-type="foo">B</p></div>'
    )
    page = scan_page(markup)
    assert [field["key"] for field in page.fields] == ["outer"]
    assert page.nested_ignored is False
    assert page.nested_ignored_keys == []


def test_nested_declarations_reject_put_even_for_outer_only() -> None:
    markup = '<div data-flux-editable="outer">A<span data-flux-editable="inner">B</span>C</div>'
    with pytest.raises(ValidationError) as excinfo:
        apply_values(markup, {"outer": "新"})
    assert excinfo.value.code == "validation_error"
    assert excinfo.value.details["reason"] == "nested_editable"
    assert "嵌套" in excinfo.value.message


def test_non_nested_page_has_clean_nested_flags() -> None:
    page = scan_page(PAGE)
    assert page.nested_ignored is False
    assert page.nested_ignored_keys == []


def test_thumbnail_url_and_cache_key() -> None:
    assert page_thumbnail_url("abc") == "/api/v1/artifacts/abc/thumbnail.png"
    assert page_thumbnail_url("abc", api_prefix="/v2/") == "/v2/artifacts/abc/thumbnail.png"
    assert (THUMBNAIL_WIDTH, THUMBNAIL_HEIGHT) == (390, 546)


async def test_page_thumbnail_cache_hit_and_refresh(tmp_path, monkeypatch) -> None:
    calls: list[dict] = []

    async def fake_capture(markup, **kwargs):
        calls.append(kwargs)
        return b"\x89PNG\r\n\x1a\nfake"

    monkeypatch.setattr(page_thumbnail_module, "capture_html_png", fake_capture)

    first, first_meta = await render_page_thumbnail_png(
        "artifact-1", 3, "<html>x</html>", cache_dir=tmp_path
    )
    second, second_meta = await render_page_thumbnail_png(
        "artifact-1", 3, "<html>x</html>", cache_dir=tmp_path
    )
    assert first == second
    assert first_meta["cached"] is False
    assert second_meta["cached"] is True
    assert len(calls) == 1
    # 视口 390×546、2 倍图；离线阻断参数必须继续传给截图函数。
    assert calls[0]["width"] == 390
    assert calls[0]["height"] == 546
    assert calls[0]["scale"] == 2.0
    assert "--host-resolver-rules=MAP * ~NOTFOUND" in calls[0]["extra_args"]
    assert "--disable-background-networking" in calls[0]["extra_args"]

    _, refreshed = await render_page_thumbnail_png(
        "artifact-1", 3, "<html>x</html>", cache_dir=tmp_path, refresh=True
    )
    assert refreshed["cached"] is False
    assert len(calls) == 2


def test_thumbnail_cache_key_uses_version_and_content(tmp_path) -> None:
    a = page_thumbnail_cache_path(tmp_path, "abc", 2, "<p>a</p>")
    b = page_thumbnail_cache_path(tmp_path, "abc", 2, "<p>a</p>")
    c = page_thumbnail_cache_path(tmp_path, "abc", 3, "<p>a</p>")
    d = page_thumbnail_cache_path(tmp_path, "abc", 2, "<p>b</p>")
    assert a == b
    assert a.name.startswith("page-abc-v2-h")
    assert a != c
    assert a != d
