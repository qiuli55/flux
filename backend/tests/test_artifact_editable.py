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


def test_image_put_rewrites_src_only_for_img_tag() -> None:
    img = (
        '<img data-flux-editable="hero" data-flux-editable-type="image" '
        'src="https://a/x.png" data-flux-editable-value="https://a/x.png">'
    )
    updated_img = apply_values(img, {"hero": "https://b/y.png"})
    assert 'src="https://b/y.png"' in updated_img
    assert 'data-flux-editable-value="https://b/y.png"' in updated_img

    # 非 <img> 节点不写 src：已有 data-flux-editable-value 时只同步它。
    div = (
        '<div data-flux-editable="hero" data-flux-editable-type="image" '
        'data-flux-editable-value="https://cdn.example/old.png"></div>'
    )
    updated_div = apply_values(div, {"hero": "https://cdn.example/new.png"})
    assert "src=" not in updated_div
    assert 'data-flux-editable-value="https://cdn.example/new.png"' in updated_div

    # 没有 data-flux-editable-value 时补上，而不是插入 src。
    bare = '<div data-flux-editable="hero" data-flux-editable-type="image"></div>'
    updated_bare = apply_values(bare, {"hero": "https://cdn.example/new.png"})
    assert "src=" not in updated_bare
    assert 'data-flux-editable-value="https://cdn.example/new.png"' in updated_bare


def test_image_non_img_ignores_src_on_get_and_put() -> None:
    markup = (
        '<div data-flux-editable="hero" data-flux-editable-type="image" '
        'src="https://cdn.example/stale.png" '
        'data-flux-editable-value="https://cdn.example/current.png"></div>'
    )
    # 非 <img> 节点的 GET 与 PUT 都以 data-flux-editable-value 为准。
    [field] = extract_fields(markup)
    assert field["value"] == "https://cdn.example/current.png"
    updated = apply_values(markup, {"hero": "https://cdn.example/new.png"})
    assert 'src="https://cdn.example/stale.png"' in updated
    assert 'data-flux-editable-value="https://cdn.example/new.png"' in updated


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
        # 带 userinfo 的地址容易伪装来源，一律拒绝。
        "https://user:pass@example.com/a.png",
        "https://user@example.com/a.png",
        "https://@example.com/a.png",
    ],
)
def test_image_rejects_unsafe_urls(url: str) -> None:
    markup = '<img data-flux-editable="hero" data-flux-editable-type="image" src="https://a/x.png">'
    with pytest.raises(ValidationError) as excinfo:
        apply_values(markup, {"hero": url})
    assert excinfo.value.code == "validation_error"
    assert excinfo.value.details["reason"] == "invalid_image_url"
    # 不回显用户提交的原始值。
    assert "value" not in excinfo.value.details


def test_image_accepts_plain_http_url_without_userinfo() -> None:
    markup = '<img data-flux-editable="hero" data-flux-editable-type="image" src="https://a/x.png">'
    updated = apply_values(markup, {"hero": "http://cdn.example/p.png"})
    assert 'src="http://cdn.example/p.png"' in updated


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


def test_color_after_background_shorthand_moves_to_end() -> None:
    # background 简写会重置 background-color；原位置的新颜色会被后面的简写覆盖，
    # 因此要把 background-color 移到最后一个简写之后，视觉才会真正变化。
    markup = (
        '<div data-flux-editable="c" data-flux-editable-type="color" '
        'style="background-color:#111111; background:#222222">x</div>'
    )
    updated = apply_values(markup, {"c": "#333333"})
    style_start = updated.index('style="') + len('style="')
    style = updated[style_start : updated.index('"', style_start)]
    # 原颜色被删除，简写原样保留，新声明排在简写之后。
    assert "#111111" not in style
    assert "background:#222222" in style
    assert style.rindex("background-color: #333333") > style.index("background:#222222")


def test_gradient_background_still_covers_background_color() -> None:
    # 现状：background 简写里的渐变仍会盖住 background-color；改 background-image
    # 属于产品口径，这里只把当前行为写清楚，不做修改。
    markup = (
        '<div data-flux-editable="c" data-flux-editable-type="color" '
        'style="background: linear-gradient(#000,#fff)">x</div>'
    )
    updated = apply_values(markup, {"c": "#ABCDEF"})
    assert "background: linear-gradient(#000,#fff)" in updated
    assert "background-color: #ABCDEF" in updated
    # 简写仍在 background-color 之前，渐变继续覆盖纯色。
    assert updated.index("background: linear-gradient") < updated.index("background-color: #ABCDEF")


@pytest.mark.parametrize("color", ["red", "#fff", "#GGGGGG", "", "#1234567"])
def test_invalid_colors_are_rejected(color: str) -> None:
    with pytest.raises(ValidationError) as excinfo:
        apply_values(PAGE, {"background": color})
    assert excinfo.value.code == "validation_error"
    assert excinfo.value.details["reason"] == "invalid_color"
    assert excinfo.value.details["key"] == "background"
    # 不回显用户提交的原始值。
    assert "value" not in excinfo.value.details


def test_color_outside_options_is_rejected() -> None:
    with pytest.raises(ValidationError) as excinfo:
        apply_values(PAGE, {"background": "#123456"})
    assert excinfo.value.details["reason"] == "color_not_in_options"
    # options 是页面作者声明的色板，可以回显；用户提交的值不可以。
    assert excinfo.value.details["options"] == ["#FFFCF7", "#F5F1EA", "#F7E3D9"]
    assert "value" not in excinfo.value.details


def test_text_over_max_length_is_rejected() -> None:
    with pytest.raises(ValidationError) as excinfo:
        apply_values(PAGE, {"title": "长" * 61})
    assert excinfo.value.details["reason"] == "text_too_long"
    assert "value" not in excinfo.value.details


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
    # 文档末尾仍未闭合的 text 节点按浏览器语义在 EOF 处闭合，仍可读写。
    [field] = extract_fields('<div><span data-flux-editable="title">未闭合')
    assert field["value"] == "未闭合"
    assert (
        apply_values('<div><span data-flux-editable="title">未闭合', {"title": "新"})
        == '<div><span data-flux-editable="title">新'
    )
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


# --------------------------------------------------------------------- 隐式闭合


def test_implicitly_closed_p_are_siblings() -> None:
    # 第二个 <p> 隐式闭合第一个 <p>，两个声明是兄弟而不是嵌套。
    markup = (
        '<body><p data-flux-editable="a">A<p data-flux-editable="b">B</p>'
        '<p class="tail">尾巴</p></body>'
    )
    page = scan_page(markup)
    assert [field["key"] for field in page.fields] == ["a", "b"]
    assert page.nested_ignored is False
    assert page.nested_ignored_keys == []
    assert apply_values(markup, {"a": "甲", "b": "乙"}) == (
        '<body><p data-flux-editable="a">甲<p data-flux-editable="b">乙</p>'
        '<p class="tail">尾巴</p></body>'
    )


def test_implicitly_closed_li_are_siblings() -> None:
    # <li> 省略 </li>，下一个 <li> 隐式闭合前一个；</ul> 闭合最后一个。
    markup = (
        '<ul><li data-flux-editable="a">A<li data-flux-editable="b">B</ul>'
        '<p data-flux-editable="c">C</p>'
    )
    page = scan_page(markup)
    assert [field["key"] for field in page.fields] == ["a", "b", "c"]
    assert page.nested_ignored is False
    assert apply_values(markup, {"a": "甲", "b": "乙", "c": "丙"}) == (
        '<ul><li data-flux-editable="a">甲<li data-flux-editable="b">乙</ul>'
        '<p data-flux-editable="c">丙</p>'
    )


def test_div_does_not_implicitly_close_heading_so_inner_declaration_is_nested() -> None:
    # 按 HTML5，开 <div> 只会隐式闭合 <p>，不会关闭 <h1>；
    # 浏览器 DOM 中 div 仍是 h1 的子节点，所以 b 判为嵌套。
    markup = '<h1 data-flux-editable="a">未闭合…<div data-flux-editable="b">B</div>'
    page = scan_page(markup)
    assert [field["key"] for field in page.fields] == ["a"]
    assert page.nested_ignored is True
    assert page.nested_ignored_keys == ["b"]
    with pytest.raises(ValidationError) as excinfo:
        apply_values(markup, {"a": "新"})
    assert excinfo.value.details["reason"] == "nested_editable"


def test_consecutive_headings_are_siblings() -> None:
    markup = '<h1 data-flux-editable="a">A<h2 data-flux-editable="b">B</h2>'
    page = scan_page(markup)
    assert [field["key"] for field in page.fields] == ["a", "b"]
    assert page.nested_ignored is False
    assert apply_values(markup, {"a": "甲", "b": "乙"}) == (
        '<h1 data-flux-editable="a">甲<h2 data-flux-editable="b">乙</h2>'
    )


def test_dt_dd_implicitly_close_each_other() -> None:
    markup = (
        '<dl><dt data-flux-editable="a">A<dd data-flux-editable="b">B'
        '<dt data-flux-editable="c">C</dl>'
    )
    page = scan_page(markup)
    assert [field["key"] for field in page.fields] == ["a", "b", "c"]
    assert page.nested_ignored is False
    assert apply_values(markup, {"a": "甲", "b": "乙", "c": "丙"}) == (
        '<dl><dt data-flux-editable="a">甲<dd data-flux-editable="b">乙'
        '<dt data-flux-editable="c">丙</dl>'
    )


def test_unclosed_p_at_document_end_is_still_editable() -> None:
    markup = '<div><p data-flux-editable="a">A'
    page = scan_page(markup)
    assert [field["key"] for field in page.fields] == ["a"]
    assert page.fields[0]["value"] == "A"
    assert page.nested_ignored is False
    assert apply_values(markup, {"a": "新"}) == '<div><p data-flux-editable="a">新'


def test_p_closed_by_parent_end_tag_is_still_editable() -> None:
    markup = '<div><p data-flux-editable="a">A</div>'
    page = scan_page(markup)
    assert [field["key"] for field in page.fields] == ["a"]
    assert page.nested_ignored is False
    assert apply_values(markup, {"a": "新"}) == '<div><p data-flux-editable="a">新</div>'


def test_optional_end_tags_in_table_and_select_do_not_nest() -> None:
    table = '<table><tr><td data-flux-editable="a">A<td data-flux-editable="b">B</table>'
    table_page = scan_page(table)
    assert [field["key"] for field in table_page.fields] == ["a", "b"]
    assert table_page.nested_ignored is False
    assert apply_values(table, {"a": "甲", "b": "乙"}) == (
        '<table><tr><td data-flux-editable="a">甲<td data-flux-editable="b">乙</table>'
    )

    select = '<select><option data-flux-editable="a">A<option data-flux-editable="b">B</select>'
    select_page = scan_page(select)
    assert [field["key"] for field in select_page.fields] == ["a", "b"]
    assert select_page.nested_ignored is False
    assert apply_values(select, {"a": "甲", "b": "乙"}) == (
        '<select><option data-flux-editable="a">甲<option data-flux-editable="b">乙</select>'
    )


def test_p_inside_declared_ancestor_is_still_nested() -> None:
    # 隐式闭合不能把真正的嵌套也放过去（裁定 5 不回退）。
    markup = '<div data-flux-editable="outer">A<p data-flux-editable="inner">B</p></div>'
    page = scan_page(markup)
    assert [field["key"] for field in page.fields] == ["outer"]
    assert page.nested_ignored is True
    assert page.nested_ignored_keys == ["inner"]
    with pytest.raises(ValidationError) as excinfo:
        apply_values(markup, {"outer": "新"})
    assert excinfo.value.details["reason"] == "nested_editable"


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
