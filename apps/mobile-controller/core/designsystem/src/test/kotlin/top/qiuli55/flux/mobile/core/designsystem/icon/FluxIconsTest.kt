package top.qiuli55.flux.mobile.core.designsystem.icon

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** FE-01：图标数量与 01 第 4.3 节规格表一致（44 个 + eyeOff）。 */
class FluxIconsTest {

    private val specIcons = setOf(
        "back", "next", "down", "plus", "close", "check", "arrow", "send", "chat",
        "create", "person", "search", "mic", "image", "file", "camera", "history",
        "copy", "stop", "play", "edit", "doc", "design", "page", "globe", "lock",
        "link", "key", "bell", "moon", "sun", "shield", "logout", "refresh",
        "external", "info", "alert", "clock", "mail", "eye", "download", "more",
        "folder", "settings",
    )

    @Test
    fun `规格表 44 个图标全部存在`() {
        assertEquals(44, specIcons.size)
        val names = FluxIcons.all.map { it.name.removePrefix("FluxIcons.") }.toSet()
        assertEquals(specIcons + "eyeOff", names)
        assertTrue("eyeOff" in names)
    }

    @Test
    fun `图标总数为 45 且没有重复`() {
        assertEquals(45, FluxIcons.all.size)
        assertEquals(45, FluxIcons.all.map { it.name }.distinct().size)
    }

    @Test
    fun `全部图标为 24 视口`() {
        FluxIcons.all.forEach { icon ->
            assertEquals(icon.name, 24f, icon.viewportWidth)
            assertEquals(icon.name, 24f, icon.viewportHeight)
        }
    }
}
