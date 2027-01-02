package top.qiuli55.flux.mobile.core.navigation

import androidx.annotation.StringRes
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import androidx.navigation.NamedNavArgument
import androidx.navigation.NavGraph.Companion.findStartDestination
import androidx.navigation.NavHostController
import androidx.navigation.NavType
import androidx.navigation.compose.NavHost
import androidx.navigation.compose.composable
import androidx.navigation.compose.currentBackStackEntryAsState
import androidx.navigation.compose.rememberNavController
import androidx.navigation.navArgument

/**
 * FE-02 导航宿主骨架。
 *
 * 当前阶段：
 *  - 三个一级页显示底栏，其余路由不显示（00 第 5.2 节）；
 *  - 重复点击已选中的 Tab，回到该 Tab 的根（00 第 5.1 节第 4 条）；
 *  - 各路由先挂占位页，等 FE-01 的 BottomNav 与各功能模块的 FeatureEntry 合入后替换。
 *
 * 占位页不写颜色字面量，全部使用 MaterialTheme 默认值（docs/ENGINEERING.md 5.6.1）。
 */
@Composable
fun FluxNavHost(
    navController: NavHostController = rememberNavController(),
    startDestination: FluxRoute = FluxRoutes.Chat.Home,
    modifier: Modifier = Modifier,
) {
    val navigator = rememberFluxNavigator(navController)
    val backStackEntry by navController.currentBackStackEntryAsState()
    val currentPattern = backStackEntry?.destination?.route
    val currentRoute = FluxRoutes.all.firstOrNull { it.pattern == currentPattern }

    Scaffold(
        modifier = modifier,
        bottomBar = {
            if (currentRoute?.showsBottomBar == true) {
                FluxBottomBar(navController)
            }
        },
    ) { innerPadding ->
        NavHost(
            navController = navController,
            startDestination = startDestination.pattern,
            modifier = Modifier.padding(innerPadding),
        ) {
            // 静态路由先注册，避免 me/notifications/settings 被 {itemId} 抢走。
            FluxRoutes.matchingOrder.forEach { route ->
                composable(
                    route = route.pattern,
                    arguments = route.navArguments(),
                ) {
                    PlaceholderPage(route = route, navigator = navigator)
                }
            }
        }
    }
}

/** 占位页：仅用于证明导航图可装配，FE-01 与各功能模块合入后删除。 */
@Composable
private fun PlaceholderPage(route: FluxRoute, navigator: FluxNavigator) {
    Column(modifier = Modifier.fillMaxSize().padding(24.dp)) {
        Text(
            text = route.routeName,
            style = MaterialTheme.typography.titleLarge,
        )
        if (!route.showsBottomBar) {
            TextButton(onClick = { navigator.back() }) {
                Text(stringResource(R.string.navigation_back))
            }
        }
    }
}

private data class BottomTab(
    val route: FluxRoute,
    @StringRes val labelRes: Int,
)

private val bottomTabs = listOf(
    BottomTab(FluxRoutes.Chat.Home, R.string.navigation_tab_chat),
    BottomTab(FluxRoutes.Create.Home, R.string.navigation_tab_create),
    BottomTab(FluxRoutes.Me.Home, R.string.navigation_tab_me),
)

@Composable
private fun FluxBottomBar(navController: NavHostController) {
    val backStackEntry by navController.currentBackStackEntryAsState()
    val currentRouteName = backStackEntry?.destination?.route?.substringBefore('?')

    NavigationBar {
        bottomTabs.forEach { tab ->
            val selected = currentRouteName == tab.route.routeName
            NavigationBarItem(
                selected = selected,
                onClick = {
                    if (selected) {
                        // 重复点击已选中 Tab：回到该 Tab 根；已经在根时 popBackStack 返回 false，无副作用。
                        navController.popBackStack(tab.route.routeName, inclusive = false)
                    } else {
                        navController.navigate(tab.route.routeName) {
                            popUpTo(navController.graph.findStartDestination().id) { saveState = true }
                            launchSingleTop = true
                            restoreState = true
                        }
                    }
                },
                icon = {},
                label = { Text(stringResource(tab.labelRes)) },
            )
        }
    }
}

private fun FluxRoute.navArguments(): List<NamedNavArgument> = params.map { param ->
    navArgument(param.name) {
        type = NavType.StringType
        if (!isRequired(param.name)) {
            nullable = true
            defaultValue = null
        }
    }
}
