package top.qiuli55.flux.mobile.core.navigation

import java.net.URI
import java.net.URLDecoder

/**
 * 深链解析结果（00 第 7.1、7.2 节）。
 *
 * 解析器是纯函数：只把 URI 变成「路由 + 参数」，不执行任何动作。
 * 需要换票、写数据、确认授权等动作的深链（例如 `flux://auth`、`flux://github-link`）
 * 归为 [Delegate]，交给对应功能包注册的 [DeepLinkHandler] 在用户可见流程里处理。
 */
sealed interface DeepLinkResult {

    /** 可以直接打开的内部页面。 */
    data class Route(
        val route: FluxRoute,
        val args: Map<String, String> = emptyMap(),
    ) : DeepLinkResult

    /**
     * 需要交给功能包处理的深链。
     *
     * @param key 处理函数 key，如 `auth`、`github-link`、`connector-link`。
     * @param params 已解码的参数；code / state / token 不得写日志或分析事件。
     */
    data class Delegate(
        val key: String,
        val params: Map<String, String>,
    ) : DeepLinkResult

    /** 参数非法：显示「内容不存在或已被删除」状态页，主按钮回到 [fallback]。 */
    data class ContentMissing(
        val requested: String,
        val fallback: FluxRoute,
        val reason: String,
    ) : DeepLinkResult

    /** 不是本 App 支持的深链（含已删除的邮件链接）。 */
    data class Unsupported(
        val reason: String,
    ) : DeepLinkResult
}

/**
 * 深链处理函数注册表（docs/ENGINEERING.md 5.2.4）。
 *
 * FE-17 在这里注册 `github-link`、`connector-link`；FE-05 注册 `auth`。
 * 处理函数只负责把参数解析成要打开的页面，真正的换票等动作由页面在用户可见流程里完成。
 */
interface DeepLinkHandler {
    val key: String
    fun resolve(params: Map<String, String>): DeepLinkResult
}

class DeepLinkHandlerRegistry(
    handlers: List<DeepLinkHandler> = emptyList(),
) {
    private val byKey: Map<String, DeepLinkHandler> = handlers.associateBy { it.key }

    init {
        require(byKey.size == handlers.size) {
            "深链处理函数 key 重复：${handlers.map { it.key }}"
        }
    }

    val keys: Set<String> get() = byKey.keys

    fun find(key: String): DeepLinkHandler? = byKey[key]

    fun resolve(key: String, params: Map<String, String>): DeepLinkResult? =
        byKey[key]?.resolve(params)
}

/**
 * `flux://` 深链解析器（00 第 7.2 节，扣除已删除的邮件链接）。
 *
 * 只接受清单内的路径。未知路径、已删除路径、非 http/https 的浏览器地址都按规则拒绝；
 * 参数格式不合法时返回 [DeepLinkResult.ContentMissing]，绝不带着非法参数打开页面。
 */
class DeepLinkParser {

    fun parse(raw: String): DeepLinkResult {
        val text = raw.trim()
        if (text.isEmpty()) return DeepLinkResult.Unsupported("空深链")

        val uri = try {
            URI(text)
        } catch (_: Exception) {
            return DeepLinkResult.Unsupported("无法解析的 URI")
        }
        val scheme = uri.scheme?.lowercase()
            ?: return DeepLinkResult.Unsupported("缺少 scheme")

        if (scheme == "http" || scheme == "https") {
            return parseHttps(uri)
        }
        if (scheme != "flux") {
            return DeepLinkResult.Unsupported("不支持的 scheme：$scheme")
        }

        val host = uri.host?.lowercase()
            ?: return DeepLinkResult.Unsupported("flux 深链缺少 host")
        val segments = (uri.path ?: "")
            .split('/')
            .filter { it.isNotEmpty() }
        val query = parseQuery(uri.rawQuery)

        return when (host) {
            "auth" -> parseAuth(query)
            "github-link" -> parseCallback("github-link", query)
            "connector-link" -> parseCallback("connector-link", query)
            "chat" -> parseChat(segments)
            "assistant" -> parseAssistant(segments)
            "create" -> parseCreate(segments)
            "notifications" -> parseNotification(segments)
            "connectors" -> parseConnector(segments)
            "keys" -> parseKey(segments)
            "browser" -> parseBrowser(query)
            else -> DeepLinkResult.Unsupported("未知深链：flux://$host")
        }
    }

    private fun parseHttps(uri: URI): DeepLinkResult {
        val host = uri.host?.lowercase().orEmpty()
        val path = uri.path.orEmpty()
        if (host == "flux.qiuli55.top" && (path == "/app/reset" || path == "/app/verify")) {
            return DeepLinkResult.Unsupported("邮件链接深链已按裁定删除")
        }
        return DeepLinkResult.Unsupported("非 flux:// 深链")
    }

    /** `flux://auth?code=`：账号登录码，交给 FE-05，不在导航层执行。 */
    private fun parseAuth(query: Map<String, String>): DeepLinkResult {
        val code = query["code"]
        if (code.isNullOrBlank()) {
            return missing("flux://auth", FluxRoutes.Chat.Home, "缺少 code")
        }
        return DeepLinkResult.Delegate("auth", mapOf("code" to code))
    }

    /** `flux://github-link`、`flux://connector-link`：交给 FE-17 的授权流程。 */
    private fun parseCallback(key: String, query: Map<String, String>): DeepLinkResult {
        val code = query["code"]
        val state = query["state"]
        if (code.isNullOrBlank() || state.isNullOrBlank()) {
            return missing(
                requested = "flux://$key",
                fallback = FluxRoutes.Me.Connectors,
                reason = "缺少 code 或 state",
            )
        }
        return DeepLinkResult.Delegate(key, mapOf("code" to code, "state" to state))
    }

    private fun parseChat(segments: List<String>): DeepLinkResult {
        if (segments.size == 2 && segments[0] == "thread") {
            val taskId = segments[1]
            if (!RouteParamType.UUID.isValid(taskId)) {
                return missing("flux://chat/thread/$taskId", FluxRoutes.Chat.Home, "taskId 不是 UUID")
            }
            return DeepLinkResult.Route(FluxRoutes.Chat.Thread, mapOf("taskId" to taskId))
        }
        return missing("flux://chat/${segments.joinToString("/")}", FluxRoutes.Chat.Home, "未知对话深链")
    }

    private fun parseAssistant(segments: List<String>): DeepLinkResult {
        if (segments.isEmpty()) {
            return DeepLinkResult.Route(FluxRoutes.Assistant.Main)
        }
        if (segments.size == 2 && segments[0] == "project") {
            val paId = segments[1]
            if (!RouteParamType.OPAQUE_ID.isValid(paId)) {
                return missing(
                    "flux://assistant/project/$paId",
                    FluxRoutes.Chat.Home,
                    "paId 不合法",
                )
            }
            return DeepLinkResult.Route(FluxRoutes.Assistant.Project, mapOf("paId" to paId))
        }
        return missing("flux://assistant/${segments.joinToString("/")}", FluxRoutes.Chat.Home, "未知助理深链")
    }

    private fun parseCreate(segments: List<String>): DeepLinkResult {
        if (segments.size != 2) {
            return missing("flux://create/${segments.joinToString("/")}", FluxRoutes.Create.Home, "缺少类型或 ID")
        }
        val type = segments[0]
        val id = segments[1]
        val (route, paramName, paramType) = when (type) {
            "doc" -> Triple(FluxRoutes.Create.Doc, "artifactId", RouteParamType.UUID)
            "design" -> Triple(FluxRoutes.Create.Design, "designId", RouteParamType.DESIGN_ID)
            "page" -> Triple(FluxRoutes.Create.Page, "artifactId", RouteParamType.UUID)
            else -> return missing("flux://create/$type/$id", FluxRoutes.Create.Home, "未知创作类型")
        }
        if (!paramType.isValid(id)) {
            return missing("flux://create/$type/$id", FluxRoutes.Create.Home, "$paramName 不合法")
        }
        return DeepLinkResult.Route(route, mapOf(paramName to id))
    }

    private fun parseNotification(segments: List<String>): DeepLinkResult {
        val itemId = segments.singleOrNull()
            ?: return missing("flux://notifications", FluxRoutes.Me.Home, "缺少通知 ID")
        if (!RouteParamType.OPAQUE_ID.isValid(itemId)) {
            return missing("flux://notifications/$itemId", FluxRoutes.Me.Home, "itemId 不合法")
        }
        return DeepLinkResult.Route(FluxRoutes.Me.Notification, mapOf("itemId" to itemId))
    }

    private fun parseConnector(segments: List<String>): DeepLinkResult {
        val connectorId = segments.singleOrNull()
            ?: return missing("flux://connectors", FluxRoutes.Me.Home, "缺少连接器 ID")
        if (!RouteParamType.CONNECTOR_ID.isValid(connectorId)) {
            return missing("flux://connectors/$connectorId", FluxRoutes.Me.Home, "connectorId 不合法")
        }
        return DeepLinkResult.Route(FluxRoutes.Me.ConnectorDetail, mapOf("connectorId" to connectorId))
    }

    private fun parseKey(segments: List<String>): DeepLinkResult {
        val keyId = segments.singleOrNull()
            ?: return missing("flux://keys", FluxRoutes.Me.Home, "缺少密钥 ID")
        if (!RouteParamType.UUID.isValid(keyId)) {
            return missing("flux://keys/$keyId", FluxRoutes.Me.Home, "keyId 不是 UUID")
        }
        return DeepLinkResult.Route(FluxRoutes.Me.KeyDetail, mapOf("keyId" to keyId))
    }

    private fun parseBrowser(query: Map<String, String>): DeepLinkResult {
        val url = query["url"]
        if (url.isNullOrBlank()) {
            return missing("flux://browser", FluxRoutes.Chat.Home, "缺少 url")
        }
        if (!RouteParamType.URL.isValid(url)) {
            return missing("flux://browser?url=$url", FluxRoutes.Chat.Home, "url 只接受 http/https")
        }
        return DeepLinkResult.Route(
            FluxRoutes.Browser.Root,
            mapOf(
                "url" to url,
                "origin" to FluxRoutes.Chat.Home.routeName,
            ),
        )
    }

    private fun missing(requested: String, fallback: FluxRoute, reason: String): DeepLinkResult =
        DeepLinkResult.ContentMissing(requested = requested, fallback = fallback, reason = reason)

    private fun parseQuery(rawQuery: String?): Map<String, String> {
        if (rawQuery.isNullOrEmpty()) return emptyMap()
        val result = linkedMapOf<String, String>()
        rawQuery.split('&').forEach { pair ->
            if (pair.isEmpty()) return@forEach
            val separator = pair.indexOf('=')
            val name = decode(if (separator >= 0) pair.substring(0, separator) else pair)
            val value = decode(if (separator >= 0) pair.substring(separator + 1) else "")
            if (name.isNotEmpty()) result[name] = value
        }
        return result
    }

    private fun decode(value: String): String = try {
        URLDecoder.decode(value, Charsets.UTF_8.name())
    } catch (_: Exception) {
        value
    }
}
