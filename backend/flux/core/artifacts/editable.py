"""交互页面里"可轻量修改的内容"：解析 ``data-flux-editable`` 声明并原位回写。

页面作者用属性声明哪些节点可以在 App 里改（见 BE-07-NOTES.md）：

- ``data-flux-editable="{key}"``：必填，字段键；同一 key 出现多次视为同一字段。
- ``data-flux-editable-type``：``text``（默认）/ ``color`` / ``image``；其它值整节点忽略。
- ``data-flux-editable-label``：字段标签；缺省按类型给中文兜底并编号（如「文字 1」）。
- ``data-flux-editable-max-length``：text 的最大字符数；缺省 200。
- ``data-flux-editable-options``：color 的可选色板，逗号分隔的 ``#RRGGBB``。

这里的实现刻意只做"节点级"替换，不重新序列化整篇 HTML：未声明节点、脚本、注释
与空白一律保持原样。解析用标准库 ``html.parser``，不会执行页面脚本。
"""

from __future__ import annotations

import html
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urlsplit

from flux.errors import BadRequestError, ValidationError

#: text 字段未声明 max-length 时的上限（按 Python 字符数计）。
DEFAULT_TEXT_MAX_LENGTH = 200

#: 允许的颜色写法：恰好 6 位十六进制；GET / PUT 都统一成大写。
COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")

#: 已知的可编辑类型；其它 ``data-flux-editable-type`` 整节点忽略。
KNOWN_TYPES = frozenset({"text", "color", "image"})

#: label 缺失/空白时按类型兜底的中文名；同类型按文档顺序从 1 编号。
FALLBACK_LABELS = {"text": "文字", "color": "颜色", "image": "图片"}

#: image 只接受 http(s) 绝对地址；``javascript:`` / ``data:`` / HTML 片段一律拒绝。
_IMAGE_URL_FORBIDDEN = frozenset("<>\"'\\ \t\r\n")

_HEX_IN_TEXT_RE = re.compile(r"(?<![0-9A-Fa-f])#([0-9A-Fa-f]{6})(?![0-9A-Fa-f])")
_URL_FUNC_RE = re.compile(r"url\([^)]*\)", re.IGNORECASE)

_VOID_TAGS = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)

_ATTR_EDITABLE = "data-flux-editable"
_ATTR_TYPE = "data-flux-editable-type"
_ATTR_LABEL = "data-flux-editable-label"
_ATTR_MAX_LENGTH = "data-flux-editable-max-length"
_ATTR_OPTIONS = "data-flux-editable-options"
_ATTR_VALUE = "data-flux-editable-value"

_WHITESPACE = " \t\r\n\f"

# --------------------------------------------------------------------------- 隐式闭合
#
# 浏览器解析 HTML 时允许省略 </p>、</li>、</td> 等结束标签，并按 HTML5 的
# 规则在合适的开始标签处隐式闭合。这里实现常用的一组（我们只关心节点边界，
# 不追求完整的解析器行为），否则未闭合的声明节点会一直留在栈里，把后续
# 声明误判成嵌套。

#: 新开这些标签时会隐式闭合仍在打开的 <p>（HTML5 “optional end tags”）。
_P_CLOSING_TAGS = frozenset(
    {
        "address",
        "article",
        "aside",
        "blockquote",
        "dd",
        "details",
        "dialog",
        "div",
        "dl",
        "dt",
        "fieldset",
        "figcaption",
        "figure",
        "footer",
        "form",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "hgroup",
        "hr",
        "li",
        "main",
        "menu",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "ul",
    }
)

#: 查找 <p> 时的作用域边界（简化版 button scope 加表格单元格）。
_P_SCOPE_BOUNDARY = frozenset(
    {"applet", "button", "caption", "html", "marquee", "object", "table", "td", "th", "template"}
)

#: 列表容器：新开 <li> 时不会越过它去关闭外层的 <li>。
_LIST_TAGS = frozenset({"ul", "ol", "menu"})

#: 表格作用域边界：关闭单元格 / 行时不应越过当前表格。
_TABLE_SCOPE = frozenset({"html", "table", "template"})

#: 标题标签：连续出现时按解析错误恢复规则关掉前一个。
_HEADING_TAGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})


# --------------------------------------------------------------------------- 属性扫描


@dataclass
class _Attr:
    """一个开始标签里的属性及其在原始标签文本中的位置。"""

    name: str
    value: str | None
    name_start: int
    name_end: int
    value_start: int | None
    value_end: int | None
    quote: str | None


def _scan_attrs(raw_start: str) -> list[_Attr]:
    """扫描开始标签里的属性，位置相对 ``raw_start``。

    标准库 ``HTMLParser`` 给出属性名/值但拿不到值的位置；回写 style 与
    data-flux-editable-value 需要原位替换，所以这里再扫一遍。异常/残缺输入
    返回已扫到的属性，不抛异常。
    """
    attrs: list[_Attr] = []
    length = len(raw_start)
    index = 1  # 跳过 '<'
    while index < length and raw_start[index] not in _WHITESPACE + "/>":
        index += 1  # 跳过标签名
    while index < length:
        while index < length and raw_start[index] in _WHITESPACE:
            index += 1
        if index >= length or raw_start[index] in "/>":
            break
        name_start = index
        while (
            index < length and raw_start[index] not in _WHITESPACE and raw_start[index] not in "=/>"
        ):
            index += 1
        name_end = index
        name = raw_start[name_start:name_end].lower()
        if not name:
            index += 1
            continue
        cursor = index
        while cursor < length and raw_start[cursor] in _WHITESPACE:
            cursor += 1
        value: str | None = None
        value_start: int | None = None
        value_end: int | None = None
        quote: str | None = None
        if cursor < length and raw_start[cursor] == "=":
            cursor += 1
            while cursor < length and raw_start[cursor] in _WHITESPACE:
                cursor += 1
            if cursor < length and raw_start[cursor] in "\"'":
                quote = raw_start[cursor]
                cursor += 1
                value_start = cursor
                while cursor < length and raw_start[cursor] != quote:
                    cursor += 1
                value_end = cursor
                value = html.unescape(raw_start[value_start:value_end])
                if cursor < length:
                    cursor += 1
            else:
                value_start = cursor
                while cursor < length and raw_start[cursor] not in _WHITESPACE + ">":
                    cursor += 1
                value_end = cursor
                value = html.unescape(raw_start[value_start:value_end])
            index = cursor
        attrs.append(
            _Attr(
                name=name,
                value=value,
                name_start=name_start,
                name_end=name_end,
                value_start=value_start,
                value_end=value_end,
                quote=quote,
            )
        )
    return attrs


def _first_attr(attrs: list[_Attr], name: str) -> _Attr | None:
    for attr in attrs:
        if attr.name == name:
            return attr
    return None


def _replace_attr_value(raw_start: str, attr: _Attr, value: str) -> str:
    """把属性值换成 ``value``；原本没引号的属性会补上双引号。"""
    escaped = html.escape(value, quote=True)
    if attr.value_start is None:
        return raw_start[: attr.name_end] + f'="{escaped}"' + raw_start[attr.name_end :]
    if attr.value_end is None:  # pragma: no cover - 扫描器的结构性兜底
        return raw_start
    if attr.quote:
        return raw_start[: attr.value_start] + escaped + raw_start[attr.value_end :]
    return raw_start[: attr.name_end] + f'="{escaped}"' + raw_start[attr.value_end :]


def _insert_attr(raw_start: str, name: str, value: str) -> str:
    """在开始标签末尾插入一个属性（保留自闭合斜杠）。"""
    escaped = html.escape(value, quote=True)
    close = raw_start.rfind(">")
    if close < 0:  # pragma: no cover - 扫描器只在完整标签上调用
        return raw_start
    head = raw_start[:close]
    tail = raw_start[close:]
    stripped = head.rstrip()
    if stripped.endswith("/"):
        core = stripped[:-1].rstrip()
        return f'{core} {name}="{escaped}" />'
    return f'{head} {name}="{escaped}"{tail}'


# --------------------------------------------------------------------------- 标签扫描


@dataclass
class _Element:
    tag: str
    start: int
    start_end: int
    raw_start: str
    attrs: dict[str, str]
    raw_attrs: list[_Attr]
    end_tag_start: int | None = None
    end_tag_end: int | None = None
    empty: bool = False
    source: str = ""
    #: 该节点是已知类型的可编辑声明（未知 type / 空 key 不算）。
    declared_known: bool = False
    #: 该节点套在一个已声明（已知类型）的祖先里；内层声明不参与读写。
    nested: bool = False

    @property
    def closed(self) -> bool:
        return self.end_tag_start is not None

    @property
    def text_writable(self) -> bool:
        return self.closed and not self.empty


@dataclass
class _ScanResult:
    declared: list[_Element] = field(default_factory=list)


class _Scanner(HTMLParser):
    """记录开始/结束标签的原始位置；只收集带可编辑声明的元素。"""

    def __init__(self, source: str) -> None:
        super().__init__(convert_charrefs=False)
        self._source = source
        self._line_starts = [0]
        for index, char in enumerate(source):
            if char == "\n":
                self._line_starts.append(index + 1)
        self._stack: list[_Element] = []
        self.result = _ScanResult()

    def _offset(self) -> int:
        line, column = self.getpos()
        if 1 <= line <= len(self._line_starts):
            return self._line_starts[line - 1] + column
        return 0

    def _close_element(self, index: int, position: int) -> None:
        """把栈中 ``index`` 及其上方元素在 ``position`` 处隐式闭合并出栈。"""
        for element in self._stack[index:]:
            if element.end_tag_start is None:
                element.end_tag_start = position
                element.end_tag_end = position
        del self._stack[index:]

    def _find_open(self, targets: frozenset[str], boundaries: frozenset[str]) -> int | None:
        """从栈顶往下找最近的 ``targets``，遇到 ``boundaries`` 就停止。"""
        for index in range(len(self._stack) - 1, -1, -1):
            tag = self._stack[index].tag
            if tag in targets:
                return index
            if tag in boundaries:
                return None
        return None

    def _close_first(
        self, targets: frozenset[str], boundaries: frozenset[str], position: int
    ) -> None:
        index = self._find_open(targets, boundaries)
        if index is not None:
            self._close_element(index, position)

    def _implicit_close(self, tag: str, position: int) -> None:
        """按 HTML5 的可选结束标签规则，在新标签开始处闭合应结束的元素。"""
        if tag in _P_CLOSING_TAGS:
            self._close_first(frozenset({"p"}), _P_SCOPE_BOUNDARY, position)
        if tag == "li":
            self._close_first(frozenset({"li"}), _LIST_TAGS | _TABLE_SCOPE, position)
        elif tag in ("dt", "dd"):
            self._close_first(frozenset({"dt", "dd"}), frozenset({"dl"}) | _TABLE_SCOPE, position)
        elif tag == "option":
            self._close_first(frozenset({"option"}), frozenset({"datalist", "select"}), position)
        elif tag == "optgroup":
            self._close_first(frozenset({"option"}), frozenset({"datalist", "select"}), position)
            self._close_first(frozenset({"optgroup"}), frozenset({"datalist", "select"}), position)
        elif tag in ("td", "th"):
            self._close_first(frozenset({"td", "th"}), _TABLE_SCOPE, position)
        elif tag == "tr":
            self._close_first(frozenset({"td", "th"}), _TABLE_SCOPE, position)
            self._close_first(frozenset({"tr"}), _TABLE_SCOPE, position)
        elif tag in ("tbody", "thead", "tfoot"):
            self._close_first(frozenset({"td", "th"}), _TABLE_SCOPE, position)
            self._close_first(frozenset({"tr"}), _TABLE_SCOPE, position)
            self._close_first(frozenset({"tbody", "thead", "tfoot"}), _TABLE_SCOPE, position)
        elif tag in ("rt", "rp"):
            self._close_first(frozenset({"rt", "rp"}), frozenset({"ruby"}) | _TABLE_SCOPE, position)
        if tag in _HEADING_TAGS and self._stack and self._stack[-1].tag in _HEADING_TAGS:
            # 连续标题按解析错误恢复处理：关掉当前标题，新标题与它同级。
            self._close_element(len(self._stack) - 1, position)

    def _open(self, tag: str, *, self_closing: bool) -> None:
        start = self._offset()
        raw_start = self.get_starttag_text() or ""
        start_end = start + len(raw_start)
        raw_attrs = _scan_attrs(raw_start)
        attrs: dict[str, str] = {}
        for attr in raw_attrs:
            if attr.name not in attrs:
                attrs[attr.name] = attr.value if attr.value is not None else ""
        lowered = tag.lower()
        # 先按隐式闭合规则整理栈，后续的嵌套判断才与浏览器 DOM 一致。
        self._implicit_close(lowered, start)
        element = _Element(
            tag=lowered,
            start=start,
            start_end=start_end,
            raw_start=raw_start,
            attrs=attrs,
            raw_attrs=raw_attrs,
            source=self._source,
        )
        key = attrs.get(_ATTR_EDITABLE, "").strip()
        kind = _kind_from_attrs(attrs)
        element.declared_known = bool(key) and kind is not None
        if element.declared_known and any(ancestor.declared_known for ancestor in self._stack):
            element.nested = True
        is_void = element.tag in _VOID_TAGS
        if self_closing or is_void:
            element.empty = True
            element.end_tag_start = start_end
            element.end_tag_end = start_end
        else:
            self._stack.append(element)
        if key:
            self.result.declared.append(element)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._open(tag, self_closing=False)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._open(tag, self_closing=True)

    def handle_endtag(self, tag: str) -> None:
        wanted = tag.lower()
        for index in range(len(self._stack) - 1, -1, -1):
            if self._stack[index].tag != wanted:
                continue
            end_start = self._offset()
            close = self._source.find(">", end_start)
            end_end = len(self._source) if close < 0 else close + 1
            # 父元素的结束标签会把其中仍打开的元素一并出栈（如省略的 </li>）。
            for child in self._stack[index + 1 :]:
                if child.end_tag_start is None:
                    child.end_tag_start = end_start
                    child.end_tag_end = end_start
            element = self._stack[index]
            element.end_tag_start = end_start
            element.end_tag_end = end_end
            del self._stack[index:]
            return

    def close(self) -> None:
        # 文档末尾仍未闭合的元素按浏览器语义在 EOF 处闭合，文本字段才能读写。
        try:
            super().close()
        finally:
            end = len(self._source)
            for element in self._stack:
                if element.end_tag_start is None:
                    element.end_tag_start = end
                    element.end_tag_end = end
            self._stack.clear()


def _scan(source: str) -> _ScanResult:
    scanner = _Scanner(source)
    try:
        scanner.feed(source)
        scanner.close()
    except Exception:  # noqa: BLE001 - 残缺 HTML 不能让 GET/PUT 500
        # HTMLParser 通常能容错；真遇到它自己崩掉时，保留已经扫到的声明。
        pass
    return scanner.result


# --------------------------------------------------------------------------- 字段声明


@dataclass
class _FieldSpec:
    key: str
    type: str
    #: ``None`` 表示作者没写 label，稍后按类型编号兜底。
    label: str | None
    max_length: int
    options: list[str]


def _parse_max_length(raw: str | None) -> int:
    if raw is None:
        return DEFAULT_TEXT_MAX_LENGTH
    try:
        value = int(raw.strip())
    except (TypeError, ValueError):
        return DEFAULT_TEXT_MAX_LENGTH
    return value if value > 0 else DEFAULT_TEXT_MAX_LENGTH


def _parse_options(raw: str | None) -> list[str]:
    if not raw:
        return []
    options: list[str] = []
    for item in raw.split(","):
        token = item.strip()
        if not COLOR_RE.fullmatch(token):
            continue
        normalized = token.upper()
        if normalized not in options:
            options.append(normalized)
    return options


def _kind_from_attrs(attrs: Mapping[str, str]) -> str | None:
    """归一化 ``data-flux-editable-type``；缺省 text，未知类型返回 None。"""
    raw = attrs.get(_ATTR_TYPE, "").strip().lower() or "text"
    return raw if raw in KNOWN_TYPES else None


def _spec(element: _Element) -> _FieldSpec | None:
    key = element.attrs.get(_ATTR_EDITABLE, "").strip()
    if not key:
        return None
    kind = _kind_from_attrs(element.attrs)
    if kind is None:
        return None
    label = element.attrs.get(_ATTR_LABEL, "").strip() or None
    return _FieldSpec(
        key=key,
        type=kind,
        label=label,
        max_length=_parse_max_length(element.attrs.get(_ATTR_MAX_LENGTH)),
        options=_parse_options(element.attrs.get(_ATTR_OPTIONS)) if kind == "color" else [],
    )


def _kind_of(element: _Element) -> str | None:
    return _kind_from_attrs(element.attrs)


# --------------------------------------------------------------------------- 取值


def _text_content(fragment: str) -> str:
    """取子孙文本拼接（DOM textContent 语义），只压缩首尾空白。"""
    if not fragment:
        return ""

    class _Collector(HTMLParser):
        def __init__(self) -> None:
            super().__init__(convert_charrefs=True)
            self.parts: list[str] = []

        def handle_data(self, data: str) -> None:
            self.parts.append(data)

    collector = _Collector()
    try:
        collector.feed(fragment)
        collector.close()
        return "".join(collector.parts).strip()
    except Exception:  # noqa: BLE001 - 解析失败时退回粗粒度去标签
        return html.unescape(re.sub(r"<[^>]*>", "", fragment)).strip()


def _declarations(style: str) -> list[tuple[str, str]]:
    items: list[tuple[str, str]] = []
    for part in style.split(";"):
        prop, separator, value = part.partition(":")
        if separator:
            items.append((prop.strip().lower(), value))
    return items


def _hex_in(value: str) -> str | None:
    cleaned = _URL_FUNC_RE.sub("", value)
    match = _HEX_IN_TEXT_RE.search(cleaned)
    if match is None:
        return None
    return f"#{match.group(1).upper()}"


def _color_from_style(style: str) -> str | None:
    background_color: str | None = None
    background: str | None = None
    for prop, value in _declarations(style):
        if prop == "background-color" and background_color is None:
            background_color = _hex_in(value)
        elif prop == "background" and background is None:
            background = _hex_in(value)
    # background-color 比 background 简写更具体，优先它。
    return background_color or background


def _color_value(element: _Element) -> str:
    from_style = _color_from_style(element.attrs.get("style", ""))
    if from_style is not None:
        return from_style
    fallback = element.attrs.get(_ATTR_VALUE, "").strip()
    return fallback.upper() if COLOR_RE.fullmatch(fallback) else ""


def _image_value(element: _Element) -> str:
    # 只有 <img> 才从 src 取值；其它节点以 data-flux-editable-value 为准，
    # 与回写规则保持一致。
    if element.tag == "img":
        src = element.attrs.get("src", "").strip()
        if src:
            return src
    return element.attrs.get(_ATTR_VALUE, "").strip()


def _field_dict(element: _Element, spec: _FieldSpec) -> dict[str, Any]:
    label = spec.label or ""
    if spec.type == "color":
        return {
            "key": spec.key,
            "label": label,
            "type": "color",
            "value": _color_value(element),
            "options": list(spec.options),
        }
    if spec.type == "image":
        return {
            "key": spec.key,
            "label": label,
            "type": "image",
            "value": _image_value(element),
        }
    return {
        "key": spec.key,
        "label": label,
        "type": "text",
        "value": _text_content(_inner(element)),
        "max_length": spec.max_length,
    }


def _inner(element: _Element) -> str:
    if not element.closed:
        return ""
    end = element.end_tag_start if element.end_tag_start is not None else element.start_end
    return element.source[element.start_end : end]


@dataclass
class _Prepared:
    """一次扫描的可用声明：外层字段、回写节点与嵌套告警。"""

    specs: dict[str, _FieldSpec]
    order: list[_FieldSpec]
    primary: dict[str, _Element]
    nodes: dict[str, list[_Element]]
    nested_keys: list[str]


def _prepare(result: _ScanResult) -> _Prepared:
    specs: dict[str, _FieldSpec] = {}
    order: list[_FieldSpec] = []
    primary: dict[str, _Element] = {}
    nodes: dict[str, list[_Element]] = {}
    nested_keys: list[str] = []
    seen_nested: set[str] = set()
    for element in result.declared:
        if element.nested:
            # 内层声明不读写，但要报出来，避免客户端以为页面没有内层。
            if not element.declared_known:
                continue
            key = element.attrs.get(_ATTR_EDITABLE, "").strip()
            if key and key not in seen_nested:
                seen_nested.add(key)
                nested_keys.append(key)
            continue
        if not element.declared_known:
            continue
        spec = _spec(element)
        if spec is None:
            continue
        if spec.type == "text" and not element.text_writable:
            continue
        if spec.key not in specs:
            specs[spec.key] = spec
            order.append(spec)
            primary[spec.key] = element
            nodes[spec.key] = [element]
        else:
            nodes[spec.key].append(element)
    counters = {kind: 0 for kind in FALLBACK_LABELS}
    for spec in order:
        if spec.label is None:
            counters[spec.type] += 1
            spec.label = f"{FALLBACK_LABELS[spec.type]} {counters[spec.type]}"
    return _Prepared(
        specs=specs,
        order=order,
        primary=primary,
        nodes=nodes,
        nested_keys=nested_keys,
    )


# --------------------------------------------------------------------------- 对外接口


@dataclass
class EditablePage:
    """GET 需要的完整结果：字段列表与嵌套声明信息。"""

    fields: list[dict[str, Any]]
    nested_ignored: bool
    nested_ignored_keys: list[str]


def scan_page(source: str) -> EditablePage:
    """解析页面里的可编辑声明（按文档顺序），并标出被忽略的内层声明。"""
    prepared = _prepare(_scan(source))
    fields = [_field_dict(prepared.primary[spec.key], spec) for spec in prepared.order]
    return EditablePage(
        fields=fields,
        nested_ignored=bool(prepared.nested_keys),
        nested_ignored_keys=list(prepared.nested_keys),
    )


def extract_fields(source: str) -> list[dict[str, Any]]:
    """解析页面里的可编辑声明，返回 App 需要的字段列表（按文档顺序）。

    没有声明、或声明节点是未闭合的 text 节点时返回空列表；这不是错误。
    """
    return scan_page(source).fields


def _set_background_color(style: str, color: str) -> str:
    """只改 background-color 声明，其它 style 属性原样保留。

    ``background`` 简写会重置 ``background-color``；如果它出现在 color 声明之后
    （通常是全部重置），原位置的 background-color 就不再生效。这种情况下删除原
    background-color，把新声明追加到所有简写之后，保证计算样式真正变化。
    """
    parts = style.split(";")
    has_shorthand = any(
        separator and prop.strip().lower() == "background"
        for part in parts
        for prop, separator, _ in (part.partition(":"),)
    )
    replaced = False
    output: list[str] = []
    for part in parts:
        prop, separator, _ = part.partition(":")
        if separator and prop.strip().lower() == "background-color":
            if has_shorthand:
                # 简写可能覆盖它，先删掉，统一在末尾追加。
                continue
            output.append(f"{prop}: {color}")
            replaced = True
        else:
            output.append(part)
    if has_shorthand:
        return ";".join([*output, f" background-color: {color}"])
    if replaced:
        return ";".join(output)
    base = style.rstrip()
    if not base:
        return f"background-color: {color}"
    if not base.endswith(";"):
        base += ";"
    return f"{base} background-color: {color}"


def _rewrite_color_start(raw_start: str, color: str) -> str:
    attrs = _scan_attrs(raw_start)
    style_attr = _first_attr(attrs, "style")
    if style_attr is None:
        rewritten = _insert_attr(raw_start, "style", f"background-color: {color}")
    else:
        current = style_attr.value or ""
        rewritten = _replace_attr_value(
            raw_start, style_attr, _set_background_color(current, color)
        )
    value_attr = _first_attr(_scan_attrs(rewritten), _ATTR_VALUE)
    if value_attr is not None:
        rewritten = _replace_attr_value(rewritten, value_attr, color)
    return rewritten


def _safe_image_url(value: str) -> bool:
    """只放行 http(s) 绝对地址；拒绝 userinfo、javascript:/data:/HTML 片段与空白。"""
    if not value or any(char in _IMAGE_URL_FORBIDDEN for char in value):
        return False
    try:
        parts = urlsplit(value)
        # 带 userinfo 的地址容易伪装来源（https://evil.com@good.com/x），拒绝。
        if parts.username is not None or parts.password is not None or "@" in parts.netloc:
            return False
    except ValueError:
        return False
    return parts.scheme.lower() in {"http", "https"} and bool(parts.netloc)


def _rewrite_image_start(raw_start: str, url: str, *, is_img: bool) -> str:
    """回写图片地址：``<img>`` 写 ``src``，其它节点只同步 data-flux-editable-value。"""
    if is_img:
        attrs = _scan_attrs(raw_start)
        src_attr = _first_attr(attrs, "src")
        if src_attr is None:
            rewritten = _insert_attr(raw_start, "src", url)
        else:
            rewritten = _replace_attr_value(raw_start, src_attr, url)
        value_attr = _first_attr(_scan_attrs(rewritten), _ATTR_VALUE)
        if value_attr is not None:
            rewritten = _replace_attr_value(rewritten, value_attr, url)
        return rewritten
    value_attr = _first_attr(_scan_attrs(raw_start), _ATTR_VALUE)
    if value_attr is not None:
        return _replace_attr_value(raw_start, value_attr, url)
    return _insert_attr(raw_start, _ATTR_VALUE, url)


def _validate_value(spec: _FieldSpec, key: str, raw: Any) -> str:
    if not isinstance(raw, str):
        raise BadRequestError(f"「{spec.label}」的值必须是字符串")
    value = raw.strip()
    if spec.type == "image":
        if not _safe_image_url(value):
            raise ValidationError(
                f"「{spec.label}」必须是安全的 http(s) 图片地址",
                details={"key": key, "reason": "invalid_image_url"},
            )
        return value
    if spec.type == "color":
        if not COLOR_RE.fullmatch(value):
            raise ValidationError(
                f"「{spec.label}」必须是 #RRGGBB 格式的颜色",
                details={"key": key, "reason": "invalid_color"},
            )
        normalized = value.upper()
        if spec.options and normalized not in spec.options:
            raise ValidationError(
                f"「{spec.label}」只能从可选色板里选择",
                # options 是页面作者声明的色板，不是用户输入，可以回显。
                details={
                    "key": key,
                    "reason": "color_not_in_options",
                    "options": list(spec.options),
                },
            )
        return normalized
    if len(value) > spec.max_length:
        raise ValidationError(
            f"「{spec.label}」最多 {spec.max_length} 个字符",
            details={
                "key": key,
                "reason": "text_too_long",
                "max_length": spec.max_length,
                "length": len(value),
            },
        )
    return value


@dataclass
class _Edit:
    start: int
    end: int
    replacement: str


def _is_nested_or_overlapping(edit: _Edit, kept: _Edit) -> bool:
    return edit.start < kept.end


def _apply_edits(source: str, edits: list[_Edit]) -> str:
    """从后往前替换；嵌套/重叠的编辑只保留外层，避免偏移错乱。"""
    if not edits:
        return source
    ordered = sorted(edits, key=lambda item: (item.start, -item.end))
    kept: list[_Edit] = []
    for edit in ordered:
        if kept and _is_nested_or_overlapping(edit, kept[-1]):
            continue
        kept.append(edit)
    for edit in sorted(kept, key=lambda item: item.start, reverse=True):
        source = source[: edit.start] + edit.replacement + source[edit.end :]
    return source


def apply_values(source: str, values: Mapping[str, Any]) -> str:
    """把 ``values`` 写回页面，只替换声明节点，返回新的 HTML。

    未知 key / 类型不匹配抛 ``BadRequestError``（400）；超长、非法颜色 / 图片地址等
    值级错误抛 ``ValidationError``（422）。页面存在嵌套声明时整体拒绝（422
    ``nested_editable``），不静默只改外层。未声明任何节点时 ``values`` 非空也按未知
    key 处理。
    """
    prepared = _prepare(_scan(source))
    if prepared.nested_keys:
        raise ValidationError(
            "页面存在嵌套的可编辑项，无法安全保存；请去掉嵌套后再试",
            details={"reason": "nested_editable", "keys": list(prepared.nested_keys)},
        )
    specs = prepared.specs

    normalized: dict[str, str] = {}
    for key, raw in values.items():
        spec = specs.get(key)
        if spec is None:
            raise BadRequestError(f"页面没有声明可编辑项「{key}」")
        normalized[key] = _validate_value(spec, key, raw)

    edits: list[_Edit] = []
    for key, value in normalized.items():
        spec = specs[key]
        for element in prepared.nodes.get(key, []):
            element_spec = _spec(element)
            if element_spec is None or element_spec.type != spec.type:
                # 同 key 的节点类型不一致时，只改与首次声明同类型的节点。
                continue
            if spec.type == "color":
                edits.append(
                    _Edit(
                        start=element.start,
                        end=element.start_end,
                        replacement=_rewrite_color_start(element.raw_start, value),
                    )
                )
            elif spec.type == "image":
                edits.append(
                    _Edit(
                        start=element.start,
                        end=element.start_end,
                        replacement=_rewrite_image_start(
                            element.raw_start, value, is_img=element.tag == "img"
                        ),
                    )
                )
            else:
                end = element.end_tag_start
                if not element.text_writable or end is None:
                    continue
                edits.append(
                    _Edit(
                        start=element.start_end,
                        end=end,
                        replacement=html.escape(value, quote=True),
                    )
                )
    return _apply_edits(source, edits)


__all__ = [
    "COLOR_RE",
    "DEFAULT_TEXT_MAX_LENGTH",
    "KNOWN_TYPES",
    "EditablePage",
    "apply_values",
    "extract_fields",
    "scan_page",
]
