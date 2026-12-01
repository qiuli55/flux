package top.qiuli55.flux.mobile.core.network.client

import okhttp3.HttpUrl
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.Request
import top.qiuli55.flux.mobile.core.network.catalog.Endpoint
import top.qiuli55.flux.mobile.core.network.catalog.EndpointCatalog
import top.qiuli55.flux.mobile.core.network.catalog.Source

/**
 * 把实际请求 URL 还原成登记表里的路径，再按来源查找端点。
 *
 * 账号服务基址只有主机；Flux 后端基址带有 `/api/devices/{id}/p`，
 * 需要先剥掉基址前缀。
 */
class EndpointMatcher(
    baseUrl: String,
    private val source: Source,
) {
    private val basePath: String = runCatching {
        baseUrl.toHttpUrlOrNull()?.encodedPath?.trimEnd('/').orEmpty()
    }.getOrDefault("")

    /** 取出相对基址的路径（以 `/` 开头）。 */
    fun pathOf(url: HttpUrl): String {
        var path = url.encodedPath
        if (basePath.isNotEmpty() && (path == basePath || path.startsWith("$basePath/"))) {
            path = path.removePrefix(basePath).ifEmpty { "/" }
        }
        return if (path.startsWith("/")) path else "/$path"
    }

    /** 查找请求对应的登记端点；未登记返回 null。 */
    fun resolve(request: Request): Endpoint? =
        EndpointCatalog.find(source, request.method, pathOf(request.url))
}
