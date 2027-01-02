package top.qiuli55.flux.mobile.core.navigation

/**
 * 登录门槛与 `next` 白名单（00 第 2.4、7.1 节）。
 *
 * `next` 只接受 [FluxRoutes] 中已登记的内部路由名（可带合法的路径参数），
 * 任何外部地址、未知路径、非法参数、伪造的占位符都回落到 `chat/home`。
 */
object LoginGate {

    /** `next` 非法时的默认落地页。 */
    const val DEFAULT_NEXT: String = "chat/home"

    /**
     * 清洗 `next` 参数，返回可安全导航的具体路径。
     *
     * 接受：
     *  - 一级页：`chat/home`、`create/home`、`me/home`；
     *  - 带合法参数的二级页：`chat/thread/{uuid}`、`create/design/{designId}` 等。
     *
     * 拒绝：外部 URL（含 `://`）、`javascript:` 等伪协议、以 `/` 或 `//` 开头的路径、
     * 带查询串或片段的输入、路径穿越、非法参数、`auth/login` 自身（防止循环）。
     */
    fun sanitizeNext(raw: String?): String {
        val match = matchNext(raw) ?: return DEFAULT_NEXT
        return match.route.buildPath(match.args)
    }

    /** `next` 是否是已登记的内部路由（含 `chat/home` 本身）。 */
    fun isAllowedNext(raw: String?): Boolean = matchNext(raw) != null

    private fun matchNext(raw: String?): RouteMatch? {
        val candidate = raw?.trim().orEmpty()
        if (candidate.isEmpty() || candidate.length > 512) return null
        if (candidate.startsWith("/") || candidate.startsWith("\\")) return null
        if (candidate.contains('\\') || candidate.contains('?') || candidate.contains('#')) return null
        if (candidate.contains("://")) return null
        if (candidate.contains("..")) return null
        if (candidate.any { it.isWhitespace() }) return null

        val match = FluxRoutes.matchPath(candidate) ?: return null
        if (match.route.pattern == FluxRoutes.Auth.Login.pattern) return null
        return match
    }

    /**
     * 需要登录的页面被打开时，生成登录页路由。
     *
     * @return `auth/login?next=<encoded>`；[target] 参数非法时返回 `auth/login`（无 next）。
     */
    fun loginRouteFor(target: FluxRoute, args: Map<String, String> = emptyMap()): String {
        val next = runCatching { target.buildPath(args) }.getOrNull()
        return if (next == null) {
            FluxRoutes.Auth.Login.buildPath()
        } else {
            FluxRoutes.Auth.Login.buildPath(mapOf("next" to next))
        }
    }
}
