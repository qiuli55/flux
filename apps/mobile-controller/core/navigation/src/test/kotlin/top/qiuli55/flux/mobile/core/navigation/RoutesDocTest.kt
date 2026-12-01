package top.qiuli55.flux.mobile.core.navigation

import java.io.File
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 校验 `docs/ROUTES.md` 与 `FluxRoutes` 一致。
 *
 * 文档按「路由 → 拥有模块 → 来源」登记（docs/ENGINEERING.md 5.5.1）；
 * 这里解析表格并逐条比对，防止代码改了文档没改。
 */
class RoutesDocTest {

    private val doc: List<String> by lazy { routesDocFile().readLines() }

    @Test
    fun docsListEveryRouteExactlyOnce() {
        val rows = parseRouteRows()
        assertEquals("文档中的路由条数与代码不一致", FluxRoutes.all.size, rows.size)
        assertEquals(
            "文档中有重复路由",
            rows.size,
            rows.map { it.route }.distinct().size,
        )
        assertEquals(
            FluxRoutes.all.map { it.routeName }.toSet(),
            rows.map { it.route }.toSet(),
        )
    }

    @Test
    fun ownerModuleAndSourceMatchCode() {
        val rows = parseRouteRows().associateBy { it.route }
        FluxRoutes.all.forEach { route ->
            val row = rows[route.routeName]
            assertNotNull("文档缺少路由 ${route.routeName}", row)
            assertEquals(
                "路由 ${route.routeName} 的拥有模块不一致",
                route.ownerModule,
                row!!.ownerModule,
            )
            assertEquals(
                "路由 ${route.routeName} 的来源不一致",
                route.source,
                row.source,
            )
        }
    }

    @Test
    fun sectionCountsMatchByTab() {
        val counts = Regex(
            "^## (chat|create|browser|me|auth)（(\\d+) 条）$",
            RegexOption.MULTILINE,
        ).findAll(doc.joinToString("\n"))
            .associate { match ->
                match.groupValues[1] to match.groupValues[2].toInt()
            }
        val expected = FluxRoutes.byTab.entries.associate { (tab, routes) ->
            tab.name.lowercase() to routes.size
        }
        assertEquals(expected, counts)
    }

    private data class Row(val route: String, val ownerModule: String, val source: String)

    private fun parseRouteRows(): List<Row> = doc.mapNotNull { line ->
        val trimmed = line.trim()
        if (!trimmed.startsWith("| `")) return@mapNotNull null
        val cells = trimmed.split('|')
        if (cells.size < 5) return@mapNotNull null
        val route = cells[1].extractBackticked() ?: return@mapNotNull null
        val owner = cells[2].extractBackticked() ?: return@mapNotNull null
        Row(route = route, ownerModule = owner, source = cells[3].trim())
    }

    private fun String.extractBackticked(): String? {
        val start = indexOf('`')
        val end = lastIndexOf('`')
        return if (start >= 0 && end > start) substring(start + 1, end) else null
    }

    private fun routesDocFile(): File {
        val candidates = listOf(
            File("docs/ROUTES.md"),
            File("core/navigation/docs/ROUTES.md"),
            File("../core/navigation/docs/ROUTES.md"),
            File("apps/mobile-controller/core/navigation/docs/ROUTES.md"),
        )
        val file = candidates.firstOrNull { it.isFile }
        assertNotNull("找不到 docs/ROUTES.md，尝试过 $candidates", file)
        assertTrue(file!!.isFile)
        return file
    }
}
