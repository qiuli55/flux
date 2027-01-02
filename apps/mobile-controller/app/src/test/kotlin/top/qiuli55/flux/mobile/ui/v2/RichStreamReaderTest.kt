package top.qiuli55.flux.mobile.ui.v2

import kotlin.random.Random
import org.junit.Assert.assertEquals
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

class RichStreamReaderTest {
    private val sample = listOf(
        "标题之前\r\n# 流式校验", "一行正文", "下一行 **强调** 🧭", "",
        "1. 保持顺序", "2. 不漏字", "- 项目", "a|b", ":--|--:", "甲|乙", "丙|丁", "",
        "```kotlin", "val a = 2", "# 纯文本", "a | b", "-- | --", "", "```",
        "https://example.org/路径", "", "```ui",
        """{"title":"同步","progress":20,"actions":[{"label":"继续"}]}""",
        "```", "最后一段", "另一段\r", "结束",
    ).joinToString("\n")

    private fun compare(reader: RichContentParser.Stream, text: String) {
        assertEquals("length=${text.length}", RichContentParser.parse(text), reader.parse(text))
    }

    @Test fun everySplitIncludingSurrogatePairsFencesAndCrLfMatchesFullParse() {
        val reader = RichContentParser.Stream()
        for (end in 0..sample.length) compare(reader, sample.take(end))
        compare(reader, sample)
        compare(reader, "")
    }

    @Test fun resyncMayReplacePreviouslyDisplayedTextOrRewindAcrossBlocks() {
        val reader = RichContentParser.Stream()
        val random = Random(77)
        repeat(90) {
            val start = random.nextInt(sample.length)
            val end = random.nextInt(start, sample.length + 1)
            compare(reader, sample)
            compare(reader, sample.take(start))
            compare(reader, sample.replaceRange(start, end, "重写\n```\n边界\n"))
            compare(reader, sample.substring(start, end))
        }
    }

    @Test fun appendedRowsCanChangeTheLastBlockType() {
        val reader = RichContentParser.Stream()
        var current = "前置正文\n下一行\n标题|项目\n"
        for (part in listOf("--", "|", "--\n", "a", "|b\n", "下一段\n", "- ", "清单", "\n", "- 追加\n", "``", "`sql\n")) {
            current += part
            compare(reader, current)
        }
    }

    @Test fun resyncMayChangeWhichBlockOwnsTheLineBeforeTheCursor() {
        for ((first, corrected) in listOf(
            "- A\n正文\n末尾" to "- A\n- B\n末尾",
            "a|b\n--|--\n正文\n末尾" to "a|b\n--|--\nx|y\n末尾",
            "a|b\n正文\n末尾" to "a|b\n--|--\n末尾",
        )) {
            val reader = RichContentParser.Stream()
            compare(reader, first)
            compare(reader, corrected)
            compare(reader, corrected + "\n继续")
            compare(reader, first)
        }
    }

    @Test fun matureBlocksKeepIdentityOverManySmallAppends() {
        val reader = RichContentParser.Stream()
        val prefix = (1..100).joinToString("\n") { "# 第 ${it} 节\n内容 ${it}\n```text\n${it}\n```" } + "\n开始\n收尾\n"
        val first = reader.parse(prefix)
        assertEquals(301, first.size)
        val last = (1..70).fold(first) { _, n -> reader.parse(prefix + "补充".repeat(n)) }
        for (index in 0 until 300) assertSame("block ${index}", first[index], last[index])
        assertEquals(RichContentParser.parse(prefix + "补充".repeat(70)), last)
    }

    @Test fun malformedCardFieldsFallBackToReadableOutput() {
        val reader = RichContentParser.Stream()
        val bad = "```ui\n" + """{"title":{},"progress":[]}""" + "\n```"
        val usable = "```ui\n" + """{"title":"完成","metrics":[{"label":"项目","percent":[]}]}""" + "\n```"
        assertTrue(reader.parse(bad).single() is RichBlock.Code)
        val rendered = reader.parse(usable).single() as RichBlock.Generative
        assertEquals("完成", rendered.card.title)
        assertEquals(null, rendered.card.metrics.single().percent)
    }
}
