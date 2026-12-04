package top.qiuli55.flux.buildlogic

import groovy.json.JsonSlurper
import org.gradle.api.DefaultTask
import org.gradle.api.GradleException
import org.gradle.api.file.DirectoryProperty
import org.gradle.api.file.RegularFileProperty
import org.gradle.api.tasks.CacheableTask
import org.gradle.api.tasks.InputFile
import org.gradle.api.tasks.OutputDirectory
import org.gradle.api.tasks.PathSensitive
import org.gradle.api.tasks.PathSensitivity
import org.gradle.api.tasks.TaskAction
import java.io.File

/**
 * FE-01：从 `core/designsystem/tokens/design-tokens.json` 生成 `FluxColorTokens.kt`。
 *
 * 规则（docs/ENGINEERING.md 5.6.1）：
 *   * JSON 是唯一来源，生成的 Kotlin 禁止手改；
 *   * 浅色、深色必须同时给出全部颜色令牌，缺任何一个都让构建失败；
 *   * 键名去掉 `color.` 后转小驼峰（`accentbg` → `accentBg`）。
 */
@CacheableTask
abstract class GenerateFluxTokensTask : DefaultTask() {

    @get:InputFile
    @get:PathSensitive(PathSensitivity.NONE)
    abstract val tokenFile: RegularFileProperty

    @get:OutputDirectory
    abstract val outputDir: DirectoryProperty

    @TaskAction
    fun generate() {
        val root = JsonSlurper().parseText(tokenFile.get().asFile.readText(Charsets.UTF_8))
            as? Map<*, *> ?: throw GradleException("设计令牌 JSON 顶层不是对象：${tokenFile.get().asFile}")

        val themes = root["主题"] as? Map<*, *>
            ?: throw GradleException("设计令牌 JSON 缺少「主题」节点")
        val light = themes["浅色"] as? Map<*, *>
            ?: throw GradleException("设计令牌 JSON 缺少「浅色」主题")
        val dark = themes["深色"] as? Map<*, *>
            ?: throw GradleException("设计令牌 JSON 缺少「深色」主题")

        val lightEntries = colorEntries(light, "浅色")
        val darkEntries = colorEntries(dark, "深色")

        val missingInDark = lightEntries.keys - darkEntries.keys
        val missingInLight = darkEntries.keys - lightEntries.keys
        if (missingInDark.isNotEmpty() || missingInLight.isNotEmpty()) {
            throw GradleException(
                "设计令牌的浅色/深色不完整：仅浅色有 ${missingInDark.sorted()}，" +
                    "仅深色有 ${missingInLight.sorted()}。每个令牌必须同时给出浅、深两个值。"
            )
        }

        val expected = EXPECTED_COLOR_TOKENS.toSet()
        val actual = lightEntries.keys
        val missingRequired = expected - actual
        val unknown = actual - expected
        if (missingRequired.isNotEmpty() || unknown.isNotEmpty()) {
            throw GradleException(
                "设计令牌集合与 5.6.2 约定不一致：缺少 ${missingRequired.sorted()}，" +
                    "多出 ${unknown.sorted()}。新增令牌请先更新约定与测试。"
            )
        }

        val dir = outputDir.get().asFile.resolve(COLOR_TOKENS_PACKAGE.replace('.', '/'))
        dir.mkdirs()
        val file = File(dir, "FluxColorTokens.kt")
        file.writeText(render(lightEntries, darkEntries), Charsets.UTF_8)
        logger.lifecycle("[FluxTokens] 已生成 ${file.relativeTo(project.rootDir)}（21 项 × 2 主题）")
    }

    private fun colorEntries(theme: Map<*, *>, themeName: String): Map<String, Long> {
        val out = LinkedHashMap<String, Long>()
        for ((rawKey, rawValue) in theme) {
            val key = rawKey as? String ?: continue
            if (!key.startsWith("color.")) continue
            val value = rawValue as? Map<*, *>
                ?: throw GradleException("$themeName.$key 不是对象")
            val argb = value["argb"] as? String
            val color = if (argb != null) {
                parseArgb(argb, "$themeName.$key")
            } else {
                val hex = value["值"] as? String
                    ?: throw GradleException("$themeName.$key 缺少「值」或「argb」")
                parseHexColor(hex, "$themeName.$key")
            }
            out[key] = color
        }
        return out
    }

    private fun parseArgb(raw: String, where: String): Long {
        val hex = raw.removePrefix("0x").removePrefix("0X")
        if (hex.length != 8 || hex.any { it.digitToIntOrNull(16) == null }) {
            throw GradleException("$where 的 argb 必须是 8 位十六进制（如 0x1F000000），实际：$raw")
        }
        return java.lang.Long.parseUnsignedLong(hex, 16)
    }

    private fun parseHexColor(raw: String, where: String): Long {
        val hex = raw.removePrefix("#")
        if (hex.length != 6 || hex.any { it.digitToIntOrNull(16) == null }) {
            throw GradleException("$where 的色值必须是 #RRGGBB，实际：$raw")
        }
        return 0xFF000000L or java.lang.Long.parseLong(hex, 16)
    }

    private fun render(light: Map<String, Long>, dark: Map<String, Long>): String = buildString {
        appendLine("// 由 generateFluxTokens 从 tokens/design-tokens.json 生成，禁止手改。")
        appendLine("// 新增或修改令牌：先改设计侧 JSON，再同步副本，然后重新构建。")
        appendLine("package $COLOR_TOKENS_PACKAGE")
        appendLine()
        appendLine("import androidx.compose.ui.graphics.Color")
        appendLine()
        appendLine("@Suppress(\"MagicNumber\")")
        appendLine("val LightFluxColors: FluxColors = FluxColors(")
        for (key in EXPECTED_COLOR_TOKENS) {
            appendLine("    ${kotlinName(key)} = Color(0x${hex(light.getValue(key))}),")
        }
        appendLine("    isDark = false,")
        appendLine(")")
        appendLine()
        appendLine("@Suppress(\"MagicNumber\")")
        appendLine("val DarkFluxColors: FluxColors = FluxColors(")
        for (key in EXPECTED_COLOR_TOKENS) {
            appendLine("    ${kotlinName(key)} = Color(0x${hex(dark.getValue(key))}),")
        }
        appendLine("    isDark = true,")
        appendLine(")")
    }

    private fun hex(value: Long): String = value.toString(16).uppercase().padStart(8, '0')

    private fun kotlinName(token: String): String {
        val bare = token.removePrefix("color.")
        return when (bare) {
            "accentbg" -> "accentBg"
            "onaccent" -> "onAccent"
            "successbg" -> "successBg"
            "warnbg" -> "warnBg"
            "errorbg" -> "errorBg"
            "disabledink" -> "disabledInk"
            else -> bare
        }
    }

    private companion object {
        const val COLOR_TOKENS_PACKAGE =
            "top.qiuli55.flux.mobile.core.designsystem.token"

        /** 与 docs/ENGINEERING.md 5.6.2 表格顺序一致。 */
        val EXPECTED_COLOR_TOKENS = listOf(
            "color.canvas",
            "color.surface",
            "color.raised",
            "color.subtle",
            "color.line",
            "color.edge",
            "color.ink",
            "color.secondary",
            "color.muted",
            "color.accent",
            "color.accentbg",
            "color.onaccent",
            "color.success",
            "color.successbg",
            "color.warn",
            "color.warnbg",
            "color.error",
            "color.errorbg",
            "color.disabled",
            "color.disabledink",
            "color.scrim",
        )
    }
}
