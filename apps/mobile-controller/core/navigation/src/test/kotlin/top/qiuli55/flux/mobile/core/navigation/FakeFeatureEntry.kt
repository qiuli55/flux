package top.qiuli55.flux.mobile.core.navigation

import androidx.navigation.NavGraphBuilder

/** 测试用 FeatureEntry：只声明路由，不注册页面。 */
class FakeFeatureEntry(
    override val routes: Set<FluxRoute>,
    override val deepLinkHandlers: List<DeepLinkHandler> = emptyList(),
) : FeatureEntry {
    override fun NavGraphBuilder.register(nav: FluxNavigator) = Unit
}

/** 按 ownerModule 把所有路由分给各自的假 FeatureEntry。 */
fun completeFakeEntries(): List<FeatureEntry> = FluxRoutes.all
    .groupBy { it.ownerModule }
    .map { (_, routes) -> FakeFeatureEntry(routes.toSet()) }
