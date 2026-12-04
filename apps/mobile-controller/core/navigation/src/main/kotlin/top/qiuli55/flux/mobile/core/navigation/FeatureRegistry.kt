package top.qiuli55.flux.mobile.core.navigation

/**
 * 启动时汇总所有 [FeatureEntry]，并校验路由归属（docs/ENGINEERING.md 5.2.1 / 5.9 ROUTE-OWNER）。
 *
 * 校验规则：
 * 1. 每个登记路由必须来自 [FluxRoutes.all]；
 * 2. 每个路由有且只有一个拥有模块（重复或缺失都抛异常）；
 * 3. 一个功能模块只能提交一个 [FeatureEntry]；
 * 4. 深链处理函数 key 不能重复。
 *
 * 调试构建在启动时构造本类，校验失败直接崩溃；单元测试同样覆盖这些分支。
 */
class FeatureRegistry(entries: List<FeatureEntry>) {

    val entries: List<FeatureEntry> = entries.toList()

    /** ownerModule → 该模块拥有的路由。 */
    val routesByOwner: Map<String, Set<FluxRoute>>

    /** 路由 pattern → 拥有模块。 */
    val ownerByRoute: Map<String, String>

    private val entriesByOwner: Map<String, FeatureEntry>

    init {
        validate(entries)
        routesByOwner = entries
            .flatMap { it.routes }
            .groupBy { it.ownerModule }
            .mapValues { (_, routes) -> routes.toSet() }
        ownerByRoute = routesByOwner.flatMap { (owner, routes) ->
            routes.map { route -> route.pattern to owner }
        }.toMap()
        entriesByOwner = entries
            .filter { it.routes.isNotEmpty() }
            .associateBy { entry -> entry.routes.first().ownerModule }
    }

    fun ownerOf(pattern: String): String? = ownerByRoute[pattern]

    fun entryOf(ownerModule: String): FeatureEntry? = entriesByOwner[ownerModule]

    /** 所有模块的深链处理函数，供 [DeepLinkHandlerRegistry] 使用。 */
    fun deepLinkHandlers(): List<DeepLinkHandler> = entries.flatMap { it.deepLinkHandlers }

    companion object {

        /** 校验失败时抛出 [IllegalArgumentException]，消息里列出全部问题。 */
        fun validate(entries: List<FeatureEntry>) {
            val problems = mutableListOf<String>()

            // 1. 每条声明路由必须是已登记路由。
            val knownByPattern = FluxRoutes.all.associateBy { it.pattern }
            entries.forEach { entry ->
                entry.routes.forEach { route ->
                    if (route.pattern !in knownByPattern) {
                        problems += "路由 ${route.pattern} 未在 FluxRoutes 中登记，却由 ${route.ownerModule} 声明"
                    } else if (knownByPattern.getValue(route.pattern).ownerModule != route.ownerModule) {
                        problems += "路由 ${route.pattern} 的拥有模块应为 " +
                            "${knownByPattern.getValue(route.pattern).ownerModule}，实际声明为 ${route.ownerModule}"
                    }
                }
            }

            // 2. 每个路由恰好一个拥有者。
            val claims = entries.flatMap { entry -> entry.routes.map { it.pattern to entry } }
            claims.groupBy { it.first }.forEach { (pattern, owners) ->
                if (owners.size > 1) {
                    val modules = owners.map { it.second.routes.firstOrNull()?.ownerModule }
                        .filterNotNull()
                        .distinct()
                        .sorted()
                    problems += "路由 $pattern 被多个模块拥有：$modules"
                }
            }
            val claimed = claims.map { it.first }.toSet()
            FluxRoutes.all.filter { it.pattern !in claimed }.forEach { route ->
                problems += "路由 ${route.pattern}（${route.ownerModule}）没有拥有模块"
            }

            // 3a. 一个 FeatureEntry 不能跨模块声明路由。
            entries.forEach { entry ->
                val owners = entry.routes.map { it.ownerModule }.distinct().sorted()
                if (owners.size > 1) {
                    problems += "单个 FeatureEntry 声明了多个模块的路由：$owners"
                }
            }

            // 3b. 一个模块只能有一个 FeatureEntry。
            entries.mapNotNull { entry -> entry.routes.firstOrNull()?.ownerModule }
                .groupingBy { it }
                .eachCount()
                .filterValues { count -> count > 1 }
                .forEach { (owner, count) ->
                    problems += "模块 $owner 提交了 $count 个 FeatureEntry，应恰好一个"
                }

            // 4. 深链处理函数 key 唯一。
            entries.flatMap { it.deepLinkHandlers }
                .groupingBy { it.key }
                .eachCount()
                .filterValues { count -> count > 1 }
                .forEach { (key, count) ->
                    problems += "深链处理函数 $key 重复注册了 $count 次"
                }

            require(problems.isEmpty()) {
                "路由归属校验失败：\n" + problems.joinToString(separator = "\n") { "  - $it" }
            }
        }
    }
}
