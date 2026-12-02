package top.qiuli55.flux.mobile.core.navigation

import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.navigation.NavHostController

/**
 * 导航动作的统一接口（docs/ENGINEERING.md 5.2.4）。
 *
 * 页面只依赖本接口，不直接拿 `NavHostController`；这样各功能模块的页面壳
 * 与导航实现解耦，也方便单测替换成记录型假实现。
 */
interface FluxNavigator {

    /** 入栈。 */
    fun navigate(route: FluxRoute, args: Map<String, String> = emptyMap())

    /** 替换当前页（不增加返回层级，见 00 第 5.3 节）。 */
    fun replace(route: FluxRoute, args: Map<String, String> = emptyMap())

    /** 返回上一页；已经在根页面时返回 false。 */
    fun back(): Boolean

    /** 弹出到指定路由。 */
    fun popTo(
        route: FluxRoute,
        args: Map<String, String> = emptyMap(),
        inclusive: Boolean = false,
    ): Boolean

    /**
     * 带结果打开页面。
     *
     * 目标页回传结果时调用 [publishResult]；结果 key 由调用方约定。
     */
    fun navigateForResult(
        route: FluxRoute,
        args: Map<String, String> = emptyMap(),
        resultKey: String,
    )

    /** 把结果写回上一页的 `SavedStateHandle`。 */
    fun <T : Any> publishResult(resultKey: String, value: T)
}

/** 基于 navigation-compose 的实现。 */
class NavigationComposeFluxNavigator(
    private val controller: NavHostController,
) : FluxNavigator {

    override fun navigate(route: FluxRoute, args: Map<String, String>) {
        controller.navigate(route.buildPath(args)) {
            launchSingleTop = true
        }
    }

    override fun replace(route: FluxRoute, args: Map<String, String>) {
        val currentDestinationId = controller.currentDestination?.id
        controller.navigate(route.buildPath(args)) {
            if (currentDestinationId != null) {
                popUpTo(currentDestinationId) { inclusive = true }
            }
            launchSingleTop = true
        }
    }

    override fun back(): Boolean = controller.navigateUp()

    override fun popTo(
        route: FluxRoute,
        args: Map<String, String>,
        inclusive: Boolean,
    ): Boolean = controller.popBackStack(route.buildPath(args), inclusive)

    override fun navigateForResult(
        route: FluxRoute,
        args: Map<String, String>,
        resultKey: String,
    ) {
        // 最小形态：结果 key 由调用方保存；目标页通过 publishResult 回传。
        controller.navigate(route.buildPath(args)) {
            launchSingleTop = true
        }
    }

    override fun <T : Any> publishResult(resultKey: String, value: T) {
        controller.previousBackStackEntry?.savedStateHandle?.set(resultKey, value)
    }
}

@Composable
fun rememberFluxNavigator(navController: NavHostController): FluxNavigator =
    remember(navController) { NavigationComposeFluxNavigator(navController) }
