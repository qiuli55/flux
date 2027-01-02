package top.qiuli55.flux.mobile.core.network.sse

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SseFrameParserTest {

    @Test
    fun `解析基本帧`() {
        val frames = SseFrameParser.parse(
            "id: 12\nevent: task.event\ndata: {\"seq\":12}\n\n",
        )

        assertEquals(1, frames.size)
        assertEquals("12", frames.single().id)
        assertEquals("task.event", frames.single().event)
        assertEquals("""{"seq":12}""", frames.single().data)
        assertNull(frames.single().retryMillis)
    }

    @Test
    fun `注释心跳被忽略`() {
        assertTrue(SseFrameParser.parse(": keep-alive\n\n").isEmpty())
    }

    @Test
    fun `多行 data 用换行连接`() {
        val frame = SseFrameParser.parse("data: line1\ndata: line2\n\n").single()

        assertEquals("line1\nline2", frame.data)
    }

    @Test
    fun `没有 data 的帧不派发`() {
        assertTrue(SseFrameParser.parse("event: x\nid: 1\n\n").isEmpty())
    }

    @Test
    fun `兼容 CRLF 与 CR`() {
        val crlf = SseFrameParser.parse("id: 1\r\ndata: a\r\n\r\n")
        val cr = SseFrameParser.parse("id: 2\rdata: b\r\r")

        assertEquals("a", crlf.single().data)
        assertEquals("b", cr.single().data)
    }

    @Test
    fun `流结束时没有空行也能派发`() {
        val frame = SseFrameParser.parse("data: tail").single()

        assertEquals("tail", frame.data)
    }

    @Test
    fun `retry 字段解析为毫秒`() {
        assertEquals(1_500L, SseFrameParser.parse("retry: 1500\ndata: x\n\n").single().retryMillis)
        assertNull(SseFrameParser.parse("retry: abc\ndata: x\n\n").single().retryMillis)
        assertNull(SseFrameParser.parse("retry: -1\ndata: x\n\n").single().retryMillis)
    }

    @Test
    fun `空 id 是有效字段`() {
        val frame = SseFrameParser.parse("id:\ndata: x\n\n").single()

        assertEquals("", frame.id)
    }

    @Test
    fun `去掉 BOM 并忽略未知字段`() {
        val frames = SseFrameParser.parse("﻿id: 3\nunknown: value\ndata: x\n\n")

        assertEquals("3", frames.single().id)
        assertEquals("x", frames.single().data)
    }

    @Test
    fun `字段冒号后没有空格也能解析`() {
        val frame = SseFrameParser.parse("id:7\ndata:value\n\n").single()

        assertEquals("7", frame.id)
        assertEquals("value", frame.data)
    }
}
