package top.qiuli55.flux.mobile.core.config

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ClientConfigParserTest {

    @Test
    fun `null 或空串使用内置默认`() {
        assertEquals(ClientConfig.DEFAULT, ClientConfigParser.parse(null))
        assertEquals(ClientConfig.DEFAULT, ClientConfigParser.parse(""))
        assertEquals(ClientConfig.DEFAULT, ClientConfigParser.parse("   "))
    }

    @Test
    fun `完整配置逐项解析`() {
        val config = ClientConfigParser.parse(
            """
            {
              "large_text_threshold": 10000,
              "attachment_max_bytes": 10485760,
              "attachment_max_files": 3,
              "extract_min_chars": 500,
              "gemini_openai_base_url": "https://gemini.example/v1",
              "features": {
                "skills": true,
                "request_connectors": true,
                "assistant_space": true,
                "notifications": true
              }
            }
            """.trimIndent(),
        )

        assertEquals(10000, config.largeTextThreshold)
        assertEquals(10_485_760L, config.attachmentMaxBytes)
        assertEquals(3, config.attachmentMaxFiles)
        assertEquals(500, config.extractMinChars)
        assertEquals("https://gemini.example/v1", config.geminiOpenAiBaseUrl)
        assertTrue(config.skills)
        assertTrue(config.requestConnectors)
        assertTrue(config.assistantSpace)
        assertTrue(config.notifications)
    }

    @Test
    fun `缺省字段取默认值`() {
        val config = ClientConfigParser.parse("""{"large_text_threshold": 9000}""")

        assertEquals(9000, config.largeTextThreshold)
        assertEquals(ConfigKeys.DEFAULT_ATTACHMENT_MAX_BYTES, config.attachmentMaxBytes)
        assertEquals(ConfigKeys.DEFAULT_ATTACHMENT_MAX_FILES, config.attachmentMaxFiles)
        assertEquals(ConfigKeys.DEFAULT_EXTRACT_MIN_CHARS, config.extractMinChars)
        assertNull(config.geminiOpenAiBaseUrl)
        assertFalse(config.skills)
    }

    @Test
    fun `功能开关默认全部 false`() {
        val config = ClientConfigParser.parse("""{"features": {}}""")

        assertFalse(config.skills)
        assertFalse(config.requestConnectors)
        assertFalse(config.assistantSpace)
        assertFalse(config.notifications)
    }

    @Test
    fun `未知键忽略`() {
        val config = ClientConfigParser.parse(
            """{"future_key": {"a": 1}, "features": {"future_flag": true, "skills": true}}""",
        )

        assertTrue(config.skills)
        assertFalse(config.notifications)
    }

    @Test
    fun `非法 JSON 整份回落默认`() {
        assertEquals(ClientConfig.DEFAULT, ClientConfigParser.parse("{not-json"))
    }

    @Test
    fun `字段类型不符整份回落默认`() {
        assertEquals(
            ClientConfig.DEFAULT,
            ClientConfigParser.parse("""{"large_text_threshold": "big"}"""),
        )
    }

    @Test
    fun `非正数字段单项回落默认`() {
        val config = ClientConfigParser.parse(
            """
            {
              "large_text_threshold": 0,
              "attachment_max_bytes": -1,
              "attachment_max_files": 0,
              "extract_min_chars": -5
            }
            """.trimIndent(),
        )

        assertEquals(ConfigKeys.DEFAULT_LARGE_TEXT_THRESHOLD, config.largeTextThreshold)
        assertEquals(ConfigKeys.DEFAULT_ATTACHMENT_MAX_BYTES, config.attachmentMaxBytes)
        assertEquals(ConfigKeys.DEFAULT_ATTACHMENT_MAX_FILES, config.attachmentMaxFiles)
        assertEquals(ConfigKeys.DEFAULT_EXTRACT_MIN_CHARS, config.extractMinChars)
    }

    @Test
    fun `空白 Gemini 地址视为未下发`() {
        assertNull(
            ClientConfigParser.parse("""{"gemini_openai_base_url": "   "}""").geminiOpenAiBaseUrl,
        )
    }

    @Test
    fun `FeatureFlags get 与属性一致`() {
        val config = ClientConfigParser.parse("""{"features": {"notifications": true}}""")

        assertTrue(config[FeatureFlag.NOTIFICATIONS])
        assertFalse(config[FeatureFlag.SKILLS])
    }
}
