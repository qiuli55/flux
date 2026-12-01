package top.qiuli55.flux.mobile.core.network.client

import java.net.URI

/** 账号云默认地址（04 第 1.1 节）。 */
const val DEFAULT_CLOUD_URL: String = "https://flux.qiuli55.top"

/** 账号云中转的设备地址标记。 */
const val DEVICE_RELAY_MARKER: String = "/api/devices/"

/**
 * 地址拼接与中转判断（04 第 1.1 节）。
 *
 * * 账号服务客户端：`{cloud}`；
 * * Flux 后端客户端：`{base}` = `{cloud}/api/devices/{device_id}/p`；
 * * 业务接口前缀：`{base}/api/v1`。
 */
object FluxUrls {

    /** 规范化账号云地址：去空白、去末尾 `/`，只接受 http(s)。 */
    fun normalizeCloudUrl(raw: String): String {
        val value = raw.trim()
        require(value.isNotEmpty()) { "账号云地址不能为空" }
        val candidate = if (value.contains("://")) value else "https://$value"
        val uri = runCatching { URI(candidate) }.getOrNull()
            ?: throw IllegalArgumentException("账号云地址格式不正确")
        require(uri.scheme.equals("https", ignoreCase = true) || uri.scheme.equals("http", ignoreCase = true)) {
            "账号云地址只支持 HTTP / HTTPS"
        }
        require(!uri.host.isNullOrBlank()) { "账号云地址缺少主机名" }
        require(uri.query == null && uri.fragment == null) { "账号云地址不能包含查询参数或片段" }
        return candidate.trimEnd('/')
    }

    /** 拼接中转基址：`{cloud}/api/devices/{deviceId}/p`。 */
    fun relayBase(cloudBaseUrl: String, deviceId: String): String {
        val cloud = normalizeCloudUrl(cloudBaseUrl)
        val device = deviceId.trim()
        require(device.isNotEmpty()) { "deviceId 不能为空" }
        require(!device.contains('/') && !device.contains('?') && !device.contains('#')) {
            "deviceId 含非法字符：$deviceId"
        }
        return "$cloud$DEVICE_RELAY_MARKER$device/p"
    }

    /** 拼接基址与路径，避免重复 `/`。 */
    fun join(baseUrl: String, path: String): String =
        baseUrl.trimEnd('/') + "/" + path.trimStart('/')

    /** 地址是否为账号云中转。 */
    fun isRelay(url: String): Boolean {
        val markerIndex = url.indexOf(DEVICE_RELAY_MARKER)
        if (markerIndex < 0) return false
        val tail = url.substring(markerIndex + DEVICE_RELAY_MARKER.length)
        val deviceId = tail.substringBefore('/')
        if (deviceId.isBlank()) return false
        val afterDevice = tail.removePrefix(deviceId)
        return afterDevice == "/p" ||
            afterDevice.startsWith("/p/") ||
            afterDevice.startsWith("/p?") ||
            afterDevice.startsWith("/p#")
    }
}
