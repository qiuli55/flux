"""BE-01 裁定 3：标题回填规则。

- 用户设置过 title（非空）优先；
- 否则 description 去首尾空白、换行（含连续换行及两侧空白）合并成一个空格，
  按 grapheme 截取前 64 个用户感知字符；
- description 为空 / 纯空白 → 「新对话」；
- 回填只影响投影 title，不改库里的 description。
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from flux.core.text import graphemes, title_from_description

PREFIX = "/api/v1"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("  整理访谈记录  ", "整理访谈记录"),
        ("第一行\n第二行", "第一行 第二行"),
        ("第一行\r\n第二行", "第一行 第二行"),
        ("第一行\r第二行", "第一行 第二行"),
        ("第一行\n\n第二行", "第一行 第二行"),
        ("第一行 \r\n \r\n 第二行", "第一行 第二行"),
        ("\n\n只有一行\n\n", "只有一行"),
    ],
)
def test_description_newlines_become_single_space(raw: str, expected: str) -> None:
    assert title_from_description(raw) == expected


@pytest.mark.parametrize("raw", ["", "   ", "\n\n", " \r\n \t "])
def test_empty_description_falls_back_to_default(raw: str) -> None:
    assert title_from_description(raw) == "新对话"


def test_exactly_64_graphemes_is_not_truncated() -> None:
    text = "字" * 64
    assert title_from_description(text) == text


def test_65_graphemes_is_truncated_to_64() -> None:
    assert title_from_description("字" * 65) == "字" * 64


#: 64 字符边界上可能被切开的典型「一个用户感知字符」。
#: 每个值都必须整体保留或整体舍去。
BOUNDARY_CLUSTERS = [
    "👨‍👩‍👧‍👦",  # ZWJ 家庭序列
    "👍🏽",  # emoji + 肤色修饰符
    "🇨🇳",  # 两个区域指示符组成的国旗
    "1️⃣",  # keycap：数字 + 变体选择符 + U+20E3
    "é",  # 字母 + 组合音标（Mn）
    "✈️",  # 变体选择符（U+FE0F）
]


@pytest.mark.parametrize("cluster", BOUNDARY_CLUSTERS)
def test_boundary_at_64_keeps_or_drops_whole_cluster(cluster: str) -> None:
    # 63 个普通字符 + 一个多码点字符 = 恰好 64 个用户感知字符；后面还有内容，
    # 截断不能把这个多码点字符切成两半。
    text = "a" * 63 + cluster + "b" * 5
    title = title_from_description(text)
    assert title == "a" * 63 + cluster
    # 最后一个用户感知字符必须仍是完整的一簇；组合符 / 变体选择符只允许作为
    # 这一簇的组成部分，不能孤立出现。
    assert graphemes(title)[-1] == cluster
    assert title.encode("utf-8").decode("utf-8") == title
    assert not title.endswith("‍")  # 孤立 ZWJ 结尾
    assert len(graphemes(title)[-1]) > 1 or graphemes(title)[-1] not in {
        "́",  # 孤立组合音标
        "︎",
        "️",
    }


@pytest.mark.parametrize("cluster", BOUNDARY_CLUSTERS)
def test_cluster_is_dropped_whole_when_it_would_exceed_limit(cluster: str) -> None:
    # 64 个普通字符 + 一个多码点字符：多出来的那个字符整体舍去，不留下残片。
    text = "a" * 64 + cluster
    title = title_from_description(text)
    assert title == "a" * 64
    assert title.encode("utf-8").decode("utf-8") == title


def test_user_title_wins_over_description(client: TestClient) -> None:
    response = client.post(
        f"{PREFIX}/tasks",
        json={"description": "这是很长的需求描述\n带换行", "title": "用户起的名字"},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["title"] == "用户起的名字"
    # 回填不反写 description
    assert data["description"] == "这是很长的需求描述\n带换行"


def test_api_falls_back_to_description_and_keeps_description(client: TestClient) -> None:
    description = "  第一行需求\r\n\r\n第二行需求  "
    response = client.post(f"{PREFIX}/tasks", json={"description": description})
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["title"] == "第一行需求 第二行需求"
    assert data["description"] == description


def test_api_whitespace_description_uses_default_title(client: TestClient) -> None:
    response = client.post(f"{PREFIX}/tasks", json={"description": "   \n  "})
    assert response.status_code == 200, response.text
    assert response.json()["data"]["title"] == "新对话"
