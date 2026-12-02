"""纯文本工具：按「用户感知字符」（grapheme）截断。

产品规则（BE-01 裁定 3）：对话标题回填时，description 先去掉首尾空白、把换行
（``\\r\\n`` / ``\\r`` / ``\\n``，连同两侧空白）合并成一个空格，再截取前 64 个
**用户感知字符**。不能用 ``text[:64]``：那会按 code point 切，可能切出半个 emoji、
半个代理对、断开的 ZWJ 家庭序列、单个国旗区域指示符或孤立的组合音标。

依赖里没有 grapheme 库（CI 只装 ``backend/requirements.txt``），这里用标准库
``unicodedata`` 实现 UAX #29 的一个小而清楚的子集：

- CR × LF 不拆；
- 组合字符（Unicode 类别 ``Mn`` / ``Mc`` / ``Me``）、变体选择符 ``U+FE0E`` /
  ``U+FE0F``、emoji 肤色修饰符 ``U+1F3FB``–``U+1F3FF``、tag 序列
  ``U+E0020``–``U+E007F`` 都并入前一个字符；
- ZWJ（``U+200D``）并入前一个字符，且 ZWJ 后面的字符继续属于同一簇
  （👨‍👩‍👧‍👦 不会被拆开）；
- 两个区域指示符（``U+1F1E6``–``U+1F1FF``）配对成一个国旗，第三个起另起一簇；
- keycap（数字 / ``#`` / ``*`` + ``U+FE0F`` + ``U+20E3``）由 ``Mn`` / ``Me``
  规则覆盖，整体保留。

已知局限（故意不做，避免把实现写成半个 Unicode 实现）：Hangul 字母的
L/V/T 音节拼接不合并（``각`` 这类已预组合的音节不受影响，只有分开输入的
Jamo 会被当成多个簇）；Indic 的 virama 连写不额外处理。标题截断场景下
这些局限最多让截断点略微保守，不会切出半个字符。
"""

from __future__ import annotations

import re
import unicodedata

#: 对话标题回填的最大用户感知字符数
TITLE_MAX_GRAPHEMES = 64
#: description 为空（或只有空白）时的默认标题
DEFAULT_CONVERSATION_TITLE = "新对话"

_ZWJ = "‍"
_VARIATION_SELECTORS = frozenset({"︎", "️"})
_EMOJI_MODIFIERS = range(0x1F3FB, 0x1F400)
_TAG_CHARS = range(0xE0020, 0xE0080)
_REGIONAL_INDICATORS = range(0x1F1E6, 0x1F200)

#: 一段连续换行及其两侧空白 → 一个空格（先 strip，再只处理换行组）。
_NEWLINE_RUN = re.compile(r"\s*(?:\r\n|\r|\n)+\s*")


def _is_regional_indicator(char: str) -> bool:
    return ord(char) in _REGIONAL_INDICATORS


def _is_extend(char: str) -> bool:
    """是否属于「并入前一字符」的扩展类字符（组合符 / 变体选择符 / 修饰符 / tag）。"""
    if char in _VARIATION_SELECTORS:
        return True
    code = ord(char)
    if code in _EMOJI_MODIFIERS or code in _TAG_CHARS:
        return True
    return unicodedata.category(char) in ("Mn", "Mc", "Me")


def graphemes(text: str) -> list[str]:
    """把字符串切成用户感知字符簇；规则见模块文档。

    只依赖码点类别与少量已知区间，Python 3.10 可用。
    """
    clusters: list[str] = []
    current = ""
    for char in text:
        if not current:
            current = char
            continue
        join = False
        if char == "\n" and current.endswith("\r"):
            # CR × LF：Windows 换行不能被拆成两个字符。
            join = True
        elif char == _ZWJ or _is_extend(char):
            join = True
        elif current.endswith(_ZWJ):
            # ZWJ 后面的字符必须与前面连成一簇（emoji 家庭序列）。
            join = True
        elif (
            _is_regional_indicator(char)
            and len(current) % 2 == 1
            and all(_is_regional_indicator(item) for item in current)
        ):
            # 区域指示符两两配对成国旗；第三、四个另起一簇。
            join = True
        if join:
            current += char
        else:
            clusters.append(current)
            current = char
    if current:
        clusters.append(current)
    return clusters


def truncate_graphemes(text: str, limit: int) -> str:
    """按用户感知字符截断；``limit <= 0`` 返回空串。"""
    if limit <= 0:
        return ""
    clusters = graphemes(text)
    if len(clusters) <= limit:
        return text
    return "".join(clusters[:limit])


def title_from_description(description: str | None, *, limit: int = TITLE_MAX_GRAPHEMES) -> str:
    """按裁定 3 的规则从 description 生成回填标题。

    只用于投影里的 ``title``，不改库里的 ``description``：
    1. 去掉首尾空白；
    2. 换行（含连续换行及两侧空白）合并成一个空格；
    3. 按 grapheme 截取前 ``limit`` 个字符；
    4. 结果为空时返回「新对话」。
    """
    text = (description or "").strip()
    if not text:
        return DEFAULT_CONVERSATION_TITLE
    text = _NEWLINE_RUN.sub(" ", text).strip()
    if not text:
        return DEFAULT_CONVERSATION_TITLE
    return truncate_graphemes(text, limit)


__all__ = [
    "DEFAULT_CONVERSATION_TITLE",
    "TITLE_MAX_GRAPHEMES",
    "graphemes",
    "title_from_description",
    "truncate_graphemes",
]
