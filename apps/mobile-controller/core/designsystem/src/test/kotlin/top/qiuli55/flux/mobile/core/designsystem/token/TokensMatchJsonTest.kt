package top.qiuli55.flux.mobile.core.designsystem.token

import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.toArgb
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/**
 * FE-01：`FluxColors` 与 `tokens/design-tokens.json` 逐项相等（07 FE-01 验收）。
 *
 * 直接读取仓库内的令牌副本而不是生成产物，保证「生成任务出错但编译通过」也会被发现。
 */
class TokensMatchJsonTest {

    private val json: JsonObject by lazy {
        Json.parseToJsonElement(tokenFile().readText(Charsets.UTF_8)).jsonObject
    }

    private fun tokenFile(): File {
        var dir: File? = File(System.getProperty("user.dir") ?: ".").absoluteFile
        while (dir != null) {
            val candidate = File(dir, "tokens/design-tokens.json")
            if (candidate.isFile) return candidate
            dir = dir.parentFile
        }
        error("无法从 ${System.getProperty("user.dir")} 找到 tokens/design-tokens.json")
    }

    private fun theme(name: String): JsonObject =
        json.getValue("主题").jsonObject.getValue(name).jsonObject

    @Test
    fun `浅色与深色各 21 项颜色令牌`() {
        assertEquals(21, theme("浅色").size)
        assertEquals(21, theme("深色").size)
        assertTrue(theme("浅色").containsKey("color.scrim"))
        assertTrue(theme("深色").containsKey("color.scrim"))
    }

    @Test
    fun `浅色实例逐项等于 JSON`() {
        assertThemeMatches(theme("浅色"), LightFluxColors, isDark = false)
    }

    @Test
    fun `深色实例逐项等于 JSON`() {
        assertThemeMatches(theme("深色"), DarkFluxColors, isDark = true)
    }

    private fun assertThemeMatches(theme: JsonObject, colors: FluxColors, isDark: Boolean) {
        assertEquals("isDark", isDark, colors.isDark)
        for ((token, raw) in theme) {
            val expected = expectedArgb(raw.jsonObject, token)
            val actual = colorFor(colors, token).toArgb()
            assertEquals(
                "$token 应等于 ${expected.toUInt().toString(16)}，实际 ${actual.toUInt().toString(16)}",
                expected,
                actual,
            )
        }
    }

    private fun expectedArgb(value: JsonObject, token: String): Int {
        val argb = value["argb"]?.jsonPrimitive?.content
        if (argb != null) {
            return java.lang.Long.parseUnsignedLong(argb.removePrefix("0x"), 16).toInt()
        }
        val hex = value.getValue("值").jsonPrimitive.content.removePrefix("#")
        check(hex.length == 6) { "$token 必须以 #RRGGBB 给出" }
        return (0xFF000000L or java.lang.Long.parseLong(hex, 16)).toInt()
    }

    private fun colorFor(colors: FluxColors, token: String): Color = when (token) {
        "color.canvas" -> colors.canvas
        "color.surface" -> colors.surface
        "color.raised" -> colors.raised
        "color.subtle" -> colors.subtle
        "color.line" -> colors.line
        "color.edge" -> colors.edge
        "color.ink" -> colors.ink
        "color.secondary" -> colors.secondary
        "color.muted" -> colors.muted
        "color.accent" -> colors.accent
        "color.accentbg" -> colors.accentBg
        "color.onaccent" -> colors.onAccent
        "color.success" -> colors.success
        "color.successbg" -> colors.successBg
        "color.warn" -> colors.warn
        "color.warnbg" -> colors.warnBg
        "color.error" -> colors.error
        "color.errorbg" -> colors.errorBg
        "color.disabled" -> colors.disabled
        "color.disabledink" -> colors.disabledInk
        "color.scrim" -> colors.scrim
        else -> error("测试未覆盖令牌 $token")
    }
}
