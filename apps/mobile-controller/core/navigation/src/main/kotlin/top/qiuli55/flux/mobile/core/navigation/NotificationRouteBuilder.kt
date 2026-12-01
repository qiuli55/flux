package top.qiuli55.flux.mobile.core.navigation

/** 系统通知类型（00 第 7.4 节）。 */
enum class NotificationType {
    /** 普通单聊回复完成或失败。 */
    CHAT_THREAD,

    /** 主助理子任务完成或失败。 */
    ASSISTANT_MAIN,

    /** 项目进度更新。 */
    ASSISTANT_PROJECT,

    /** 创作已整理完成：文档。 */
    CREATE_DOC,

    /** 创作已整理完成：设计稿。 */
    CREATE_DESIGN,

    /** 创作已整理完成：交互页面。 */
    CREATE_PAGE,

    /** 提醒到时。 */
    REMINDER,

    /** 连接需要重新授权。 */
    CONNECTOR,

    /** 密钥检查失败。 */
    KEY,
}

/** 返回栈中的一站。 */
data class NotificationDestination(
    val route: FluxRoute,
    val args: Map<String, String> = emptyMap(),
)

/** 通知点击的返回栈构建结果。 */
sealed interface NotificationRoute {

    /** 合法目标；[backStack] 第一个元素是一级页。 */
    data class Ready(val backStack: List<NotificationDestination>) : NotificationRoute

    /** 通知携带的 ID 不合法：打开目标所在的一级页，避免带非法参数进页面。 */
    data class Invalid(
        val type: NotificationType,
        val id: String?,
        val fallback: NotificationDestination,
    ) : NotificationRoute
}

/**
 * 系统通知点击的返回栈（00 第 7.4 节），供 FE-19 调用。
 *
 * 冷启动或栈内没有上一页时，先用一级页作为根，再依次压入目标页（必要时含中间列表页），
 * 保证返回一定回到一级页而不是直接退出 App（00 第 5.1 节第 4 条）。
 */
object NotificationRouteBuilder {

    fun build(type: NotificationType, id: String? = null): NotificationRoute {
        return when (type) {
            NotificationType.CHAT_THREAD -> withId(type, id, RouteParamType.UUID, FluxRoutes.Chat.Home) {
                listOf(
                    NotificationDestination(FluxRoutes.Chat.Home),
                    NotificationDestination(FluxRoutes.Chat.Thread, mapOf("taskId" to it)),
                )
            }

            NotificationType.ASSISTANT_MAIN -> NotificationRoute.Ready(
                listOf(
                    NotificationDestination(FluxRoutes.Chat.Home),
                    NotificationDestination(FluxRoutes.Assistant.Main),
                ),
            )

            NotificationType.ASSISTANT_PROJECT -> withId(
                type,
                id,
                RouteParamType.OPAQUE_ID,
                FluxRoutes.Chat.Home,
            ) {
                listOf(
                    NotificationDestination(FluxRoutes.Chat.Home),
                    NotificationDestination(FluxRoutes.Assistant.Project, mapOf("paId" to it)),
                )
            }

            NotificationType.CREATE_DOC -> withId(
                type,
                id,
                RouteParamType.UUID,
                FluxRoutes.Create.Home,
            ) {
                listOf(
                    NotificationDestination(FluxRoutes.Create.Home),
                    NotificationDestination(FluxRoutes.Create.Doc, mapOf("artifactId" to it)),
                )
            }

            NotificationType.CREATE_DESIGN -> withId(
                type,
                id,
                RouteParamType.DESIGN_ID,
                FluxRoutes.Create.Home,
            ) {
                listOf(
                    NotificationDestination(FluxRoutes.Create.Home),
                    NotificationDestination(FluxRoutes.Create.Design, mapOf("designId" to it)),
                )
            }

            NotificationType.CREATE_PAGE -> withId(
                type,
                id,
                RouteParamType.UUID,
                FluxRoutes.Create.Home,
            ) {
                listOf(
                    NotificationDestination(FluxRoutes.Create.Home),
                    NotificationDestination(FluxRoutes.Create.Page, mapOf("artifactId" to it)),
                )
            }

            NotificationType.REMINDER -> withId(
                type,
                id,
                RouteParamType.OPAQUE_ID,
                FluxRoutes.Me.Home,
            ) {
                listOf(
                    NotificationDestination(FluxRoutes.Me.Home),
                    NotificationDestination(FluxRoutes.Me.Notifications),
                    NotificationDestination(FluxRoutes.Me.Notification, mapOf("itemId" to it)),
                )
            }

            NotificationType.CONNECTOR -> withId(
                type,
                id,
                RouteParamType.CONNECTOR_ID,
                FluxRoutes.Me.Home,
            ) {
                listOf(
                    NotificationDestination(FluxRoutes.Me.Home),
                    NotificationDestination(FluxRoutes.Me.Connectors),
                    NotificationDestination(
                        FluxRoutes.Me.ConnectorDetail,
                        mapOf("connectorId" to it),
                    ),
                )
            }

            NotificationType.KEY -> withId(
                type,
                id,
                RouteParamType.UUID,
                FluxRoutes.Me.Home,
            ) {
                listOf(
                    NotificationDestination(FluxRoutes.Me.Home),
                    NotificationDestination(FluxRoutes.Me.Keys),
                    NotificationDestination(FluxRoutes.Me.KeyDetail, mapOf("keyId" to it)),
                )
            }
        }
    }

    private fun withId(
        type: NotificationType,
        id: String?,
        paramType: RouteParamType,
        fallback: FluxRoute,
        build: (String) -> List<NotificationDestination>,
    ): NotificationRoute {
        if (id == null || !paramType.isValid(id)) {
            return NotificationRoute.Invalid(
                type = type,
                id = id,
                fallback = NotificationDestination(fallback),
            )
        }
        return NotificationRoute.Ready(build(id))
    }
}
