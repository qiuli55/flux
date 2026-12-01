package top.qiuli55.flux.mobile.core.navigation

import androidx.navigation.NavGraphBuilder

/**
 * 功能模块向导航层登记的入口（docs/ENGINEERING.md 5.2.1）。
 *
 * 每个功能模块恰好提供一个实现，通过 Hilt `@IntoSet` 交给 `:app`。
 * 模块只声明自己拥有的路由与深链处理函数，不直接改 `FluxRoutes`。
 */
interface FeatureEntry {

    /** 本模块拥有的路由，必须来自 [FluxRoutes.all]。 */
    val routes: Set<FluxRoute>

    /** 在 NavGraph 中注册页面。 */
    fun NavGraphBuilder.register(nav: FluxNavigator)

    /** 本模块负责的深链处理函数，例如 FE-17 的 github-link / connector-link。 */
    val deepLinkHandlers: List<DeepLinkHandler> get() = emptyList()
}
