"""服务端分流判定：简单问题 / 整理附件 / 电脑 Agent。"""

from __future__ import annotations

import pytest

from flux.core.task_engine.turn_router import (
    ORGANIZE_CLARIFY_QUESTION,
    TurnReason,
    TurnRoute,
    decide_turn,
)


@pytest.mark.parametrize(
    "text",
    [
        "你好",
        "谢谢！",
        "什么是闭包？",
        "Python 怎么读取文件？",
        "刚才说的那个参数是什么意思",
        "解释一下这段原理",
        "REST 和 GraphQL 的区别",
        "能再说一遍吗",
        "为什么天空是蓝色的？",
        "how do I install a package?",
        "what is a monad",
        "ok",
    ],
)
def test_direct_questions_stay_on_the_server(text: str) -> None:
    decision = decide_turn(text)
    assert decision.route is TurnRoute.SERVER_ASSISTANT
    assert decision.needs_computer is False


@pytest.mark.parametrize(
    "text",
    [
        "帮我加一个按完成状态过滤的接口",
        "把登录页改成暗色",
        "跑一下测试",
        "部署到服务器",
        "打开项目里的配置文件看看",
        "这个仓库里有没有缓存实现",
        "实现邮箱修改",
        "给待办服务加一个按完成状态过滤的接口",
        "开始执行",
        "交给 Agent 处理",
        "continue from last time",
        "write a function to parse dates",
    ],
)
def test_execution_intent_goes_to_the_computer(text: str) -> None:
    decision = decide_turn(text)
    assert decision.route is TurnRoute.COMPUTER_AGENT
    assert decision.needs_computer is True


def test_long_requirements_go_to_the_computer() -> None:
    text = "需求如下：\n1. 支持登录\n2. 支持注册\n3. 支持找回密码"
    decision = decide_turn(text)
    assert decision.route is TurnRoute.COMPUTER_AGENT
    assert decision.reason is TurnReason.LONG_REQUEST


def test_attachment_without_organize_intent_goes_to_the_computer() -> None:
    decision = decide_turn("看看这个", attachment_count=1)
    assert decision.route is TurnRoute.COMPUTER_AGENT
    assert decision.reason is TurnReason.ATTACHMENT


@pytest.mark.parametrize(
    "text",
    [
        "整理成文档",
        "帮我把这张照片整理成文档",
        "把这份分享整理为 Markdown",
        "把这份文件存成文档",
        "把它做成文档",
        "把这份会议记录做成文档",
        "把这份PDF做成文档",
        "把这些资料做成文档",
        "参考这份文件做成文档",
        "根据这份会议记录做成文档",
        "用这些资料做成文档",
        "参考这张图做成文档",
        "汇总成一份说明文档",
    ],
)
def test_organize_doc_with_attachment(text: str) -> None:
    decision = decide_turn(text, attachment_count=1)
    assert decision.route is TurnRoute.ORGANIZE_DOCUMENT
    assert decision.organize_target == "doc"
    assert decision.needs_computer is False


@pytest.mark.parametrize(
    "text",
    [
        "整理成页面",
        "把这张图整理成网页",
        "把这张截图做成网页",
        "把这份设计稿做成网页",
        "把设计稿做成网页",
        "把这张设计图做成网页",
        "把原型图做成网页",
        "把效果图做成网页",
        "把这张截图做成深色模式页面",
        "参考这个页面，把这张截图做成网页",
        "把首页截图做成页面",
        "把登录页面截图做成页面",
        "把这个页面的截图做成网页",
        "把这张图里的页面做成网页",
        "这张图里的页面做成网页",
        "把截图里的页面做成网页",
        "截图里的页面做成网页",
        "把文件里的首页做成网页",
        "文件里的首页做成网页",
        "把这张首页设计图做成页面",
        "把这张手绘草图做成页面",
        "把这个Excel表格做成网页",
        "把这张图直接做成网页",
        "把这张图也做成网页",
        "把这张图重新做成网页",
        "把这张图给我做成网页",
        "这张图帮我做成网页",
        "根据这张图做成网页",
        "参考这张图做成网页",
        "用这张图做成网页",
        "把这张截图里的内容做成页面",
        "把这个网页的内容做成页面",
        "把这张图上的页面做成网页",
        "把这份文档里的注册页面做成页面",
        "把这两张图做成页面",
        "整理为 HTML 页面",
    ],
)
def test_organize_page_with_attachment(text: str) -> None:
    decision = decide_turn(text, attachment_count=1)
    assert decision.route is TurnRoute.ORGANIZE_PAGE
    assert decision.organize_target == "page"
    assert decision.needs_computer is False


def test_organize_without_target_asks_once() -> None:
    decision = decide_turn("帮我整理一下这张照片", attachment_count=1)
    assert decision.route is TurnRoute.CLARIFY
    assert decision.reason is TurnReason.ORGANIZE_NEEDS_TARGET


def test_organize_without_attachment_asks_for_one() -> None:
    decision = decide_turn("整理成文档")
    assert decision.route is TurnRoute.CLARIFY
    assert decision.reason is TurnReason.ORGANIZE_WITHOUT_ATTACHMENT


@pytest.mark.parametrize(
    "text",
    [
        "不要整理成文档",
        "别把这张图做成网页",
        "不用把这份文件做成文档",
        "不要把这张截图整理成页面",
        "不用整理成PPT",
        "无需把这份资料写成文档",
        "不要再把这张图转成网页",
        "别再整理成文档",
        "别整理成文档",
        "别给我整理成文档",
        "别将这份文件整理成文档",
        "请别整理成文档",
        "千万别整理成文档",
        "这个别整理成文档",
        "这部分别整理成文档",
        "别乱整理成文档",
        "别继续整理成文档",
        "别一起整理成文档",
        "别瞎整理成文档",
        "别光整理成文档",
        "别只整理成文档",
        "别同时整理成文档",
        "别开始整理成文档",
        "别急整理成文档",
        "别急着整理成文档",
        "别单整理成文档",
        "别净整理成文档",
        "别尽整理成文档",
        "别老是整理成文档",
        "别一直整理成文档",
        "别乱把图做成网页",
        # 左侧构词字放行后，常见名词 + 否定仍须判否定。
        "学生别整理成文档",
        "报告别整理成文档",
        "说话别整理成文档",
        "可惜别整理成文档",
    ],
)
def test_negated_organize_with_attachment_goes_to_the_computer(text: str) -> None:
    decision = decide_turn(text, attachment_count=1)
    assert decision.route is TurnRoute.COMPUTER_AGENT
    assert decision.reason not in {
        TurnReason.ORGANIZE_DOCUMENT,
        TurnReason.ORGANIZE_PAGE,
        TurnReason.ORGANIZE_NEEDS_TARGET,
        TurnReason.ORGANIZE_WITHOUT_ATTACHMENT,
    }


def test_negated_organize_without_attachment_does_not_ask_for_files() -> None:
    decision = decide_turn("不要整理成文档")
    assert decision.route is not TurnRoute.CLARIFY
    assert decision.reason is not TurnReason.ORGANIZE_WITHOUT_ATTACHMENT


def test_negation_is_limited_to_its_clause() -> None:
    decision = decide_turn("不要整理成文档，整理成页面", attachment_count=1)
    assert decision.route is TurnRoute.ORGANIZE_PAGE


def test_unrelated_negation_does_not_block_organize() -> None:
    decision = decide_turn("不要犹豫，把这张图做成网页", attachment_count=1)
    assert decision.route is TurnRoute.ORGANIZE_PAGE


@pytest.mark.parametrize(
    "text",
    [
        "把这份文件分别整理成文档",
        "特别把这份文件整理成文档",
        "按类别把这份文件整理成文档",
        "把这份文件按类别整理成文档",
        "先识别这份文件再整理成文档",
        "按级别把这份文件整理成文档",
        "把这份文件按级别整理成文档",
        "把这份文件按性别整理成文档",
        "把这份文件按差别整理成文档",
        "把别的文件整理成文档",
        "把别名整理成文档",
        "把这份文件分别做成文档",
        "把这份文件按类别做成文档",
        "按类别把这份文件做成文档",
        "按级别把这份文件做成文档",
        "先识别这份文件再做成文档",
        "别忘了把这份文件整理成文档",
        "把告别整理成文档",
        "把送别整理成文档",
        "把离别整理成文档",
        "把诀别整理成文档",
        "把永别整理成文档",
        "把辞别整理成文档",
        "把拜别整理成文档",
        "把惜别整理成文档",
        "把话别整理成文档",
        "把暂别整理成文档",
        "把阔别整理成文档",
        "把久别整理成文档",
        "把死别整理成文档",
        "把生别整理成文档",
        "把小别整理成文档",
        # 告别作修饰语时中心词是「信」，整理 / 做成两种说法都不误伤。
        "把告别信整理成文档",
        "把告别信做成文档",
    ],
)
def test_bie_compounds_are_not_negation_for_documents(text: str) -> None:
    """分别 / 特别 / 类别 / 识别 / 级别 / 告别等含「别」的词不是单字否定「别」。"""
    decision = decide_turn(text, attachment_count=1)
    assert decision.route is TurnRoute.ORGANIZE_DOCUMENT
    assert decision.organize_target == "doc"
    assert decision.needs_computer is False


@pytest.mark.parametrize(
    "text",
    [
        "把这张截图分别做成网页",
        "特别把这张截图做成网页",
        "把这张截图特别做成网页",
        "把这张截图按类别做成页面",
        "先识别这张截图再做成网页",
    ],
)
def test_bie_compounds_are_not_negation_for_pages(text: str) -> None:
    decision = decide_turn(text, attachment_count=1)
    assert decision.route is TurnRoute.ORGANIZE_PAGE
    assert decision.organize_target == "page"
    assert decision.needs_computer is False


@pytest.mark.parametrize(
    "text",
    ["把地图做成网页", "把这张地图做成页面", "地图做成文档", "把中国地图做成网页"],
)
def test_map_is_not_an_image_material(text: str) -> None:
    decision = decide_turn(text, attachment_count=1)
    assert decision.route is TurnRoute.COMPUTER_AGENT


@pytest.mark.parametrize(
    "text",
    ["把地图截图做成网页", "把这张图做成网页", "把流程图做成网页", "把热力图做成网页"],
)
def test_actual_image_materials_still_organize(text: str) -> None:
    decision = decide_turn(text, attachment_count=1)
    assert decision.route is TurnRoute.ORGANIZE_PAGE


def test_explicit_organize_map_is_allowed() -> None:
    decision = decide_turn("把地图整理成文档", attachment_count=1)
    assert decision.route is TurnRoute.ORGANIZE_DOCUMENT


@pytest.mark.parametrize(
    "text",
    [
        "把这份文件做成Word",
        "把这份文件做成 WORD 文档",
        "整理成PPT",
        "把这份会议记录做成ppt",
        "把这张图做成幻灯片",
        "整理成幻灯片",
        "把这份文件做成docx",
        "把这份文件做成pptx",
    ],
)
def test_word_and_ppt_targets_organize_documents(text: str) -> None:
    decision = decide_turn(text, attachment_count=1)
    assert decision.route is TurnRoute.ORGANIZE_DOCUMENT


def test_password_is_not_a_word_document_target() -> None:
    decision = decide_turn("把这份文件做成password", attachment_count=1)
    assert decision.route is TurnRoute.COMPUTER_AGENT


@pytest.mark.parametrize("text", ["生成一个PPT", "做成一个Word文档"])
def test_word_and_ppt_creation_without_attachment_stays_with_agent(text: str) -> None:
    decision = decide_turn(text)
    assert decision.route is TurnRoute.COMPUTER_AGENT
    assert decision.reason is not TurnReason.ORGANIZE_WITHOUT_ATTACHMENT


def test_word_and_ppt_creation_without_material_stays_with_agent() -> None:
    decision = decide_turn("生成一个PPT", attachment_count=1)
    assert decision.route is TurnRoute.COMPUTER_AGENT


@pytest.mark.parametrize(
    "text",
    [
        "做成一个可交互页面",
        "生成一个登录页面",
        "写成一份文档",
    ],
)
def test_creation_phrases_without_attachment_do_not_ask_for_files(text: str) -> None:
    """「做成 / 生成一个 / 写成」是从零创建，不该被当成整理去要附件。"""
    decision = decide_turn(text)
    assert decision.route is TurnRoute.COMPUTER_AGENT
    assert decision.reason is not TurnReason.ORGANIZE_WITHOUT_ATTACHMENT
    assert decision.reason is not TurnReason.ORGANIZE_NEEDS_TARGET


@pytest.mark.parametrize(
    "text",
    [
        "把这个页面做成深色模式",
        "把网页做成响应式的",
        "仿照这个网页生成一个登录页面",
        "在现有页面上生成一个弹窗",
        "将数据保存为CSV文件",
    ],
)
def test_material_references_without_attachment_go_to_the_computer(text: str) -> None:
    decision = decide_turn(text)
    assert decision.route is TurnRoute.COMPUTER_AGENT
    assert decision.needs_computer is True
    assert decision.reason is not TurnReason.ORGANIZE_WITHOUT_ATTACHMENT
    assert decision.reason is not TurnReason.ORGANIZE_NEEDS_TARGET


@pytest.mark.parametrize(
    "text",
    [
        "看看这个页面",
        "将数据保存为CSV文件",
    ],
)
def test_material_reference_without_organize_target_goes_to_the_computer(text: str) -> None:
    decision = decide_turn(text, attachment_count=1)
    assert decision.route is TurnRoute.COMPUTER_AGENT
    assert decision.needs_computer is True
    assert decision.reason is not TurnReason.ORGANIZE_NEEDS_TARGET


@pytest.mark.parametrize(
    "text",
    [
        "把这个页面做成深色模式",
        "把这个页面做成深色模式页面",
        "把这个页面做成浅色页面",
        "把这个设置页面做成深色页面",
        "把这个登录页面做成深色页面",
        "参考这张截图，把注册页面做成深色页面",
        "把这个详情页面做成深色页面",
        "把当前这个页面做成深色页面",
        "当前这个页面改一下，做成深色页面",
        "把当前这个页面改一下，做成深色页面",
        "这个页面帮我做成深色页面",
        "把这个页面帮我做成深色页面",
        "这个页面帮我改一下做成深色页面",
        "这个页面稍微改一下做成深色页面",
        "把页面的导航做成侧边栏页面",
        "把这个页面的导航做成侧边栏页面",
        "参考这张截图，页面的导航做成侧边栏页面",
        "参考这张截图，把这个页面的导航栏做成侧边栏页面",
        "参考这张截图，把登录页做成深色页面",
        "参考这张截图，把首页做成商城页面",
        "把这个首页做成商城页面",
        "参考这张截图，把项目首页做成商城页面",
        "把这个项目首页做成商城页面",
        "项目首页做成商城页面",
        "将这个登录页做成注册页面",
        "参考这张截图，把登录页面做成注册页面",
        "登录页面做成注册页面",
        "把这个登录页面做成注册页面",
        "参考这张截图，把这个页面做成博客页面",
        "这个页面做成商城页面",
        "把页面整体做成深色页面",
        "把这个页面全部做成深色页面",
        "页面重新做成深色页面",
        "这个页面也做成深色页面",
        "把导航和页脚做成深色页面",
        "参考这张图，把顶部导航做成深色页面",
        "参考这张图做成深色页面",
        "参考这张图，把落地页做成商城页面",
        "把HTML页面做成深色页面",
        "落地页做成商城页面",
        "把网页做成响应式的",
        "在现有页面上生成一个弹窗",
    ],
)
def test_workspace_page_modification_with_attachment_goes_to_the_computer(text: str) -> None:
    decision = decide_turn(text, attachment_count=1)
    assert decision.route is TurnRoute.COMPUTER_AGENT
    assert decision.needs_computer is True
    assert decision.organize_target is None


@pytest.mark.parametrize(
    "text",
    [
        "做成一个可交互页面",
        "生成一个登录页面",
        "写成一份文档",
    ],
)
def test_creation_phrases_with_attachment_are_not_organize(text: str) -> None:
    """带附件也一样：没有「整理已有材料」的上下文就不是整理。"""
    decision = decide_turn(text, attachment_count=1)
    assert decision.route is TurnRoute.COMPUTER_AGENT
    assert decision.organize_target is None
    assert decision.reason is not TurnReason.ORGANIZE_WITHOUT_ATTACHMENT


def test_both_targets_ask_instead_of_guessing() -> None:
    decision = decide_turn("整理成文档或页面都行", attachment_count=1)
    assert decision.route is TurnRoute.CLARIFY
    assert decision.reason is TurnReason.ORGANIZE_NEEDS_TARGET


def test_explicit_start_wins_over_organize() -> None:
    decision = decide_turn("整理成文档并开始执行", attachment_count=1, explicit_start=True)
    assert decision.route is TurnRoute.COMPUTER_AGENT
    assert decision.explicit_start is True


def test_empty_message_asks_or_hands_attachment_to_agent() -> None:
    assert decide_turn("").route is TurnRoute.CLARIFY
    decision = decide_turn("", attachment_count=2)
    assert decision.route is TurnRoute.COMPUTER_AGENT
    assert decision.reason is TurnReason.ATTACHMENT


def test_unknown_short_statement_is_conservative() -> None:
    decision = decide_turn("邮箱需要支持更换通知")
    assert decision.route is TurnRoute.COMPUTER_AGENT
    assert decision.reason is TurnReason.CONSERVATIVE


def test_clarify_question_is_honest_and_specific() -> None:
    assert "Markdown" in ORGANIZE_CLARIFY_QUESTION
    assert "页面" in ORGANIZE_CLARIFY_QUESTION
