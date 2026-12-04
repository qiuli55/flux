package top.qiuli55.flux.mobile.core.navigation

import java.net.URI

/** 分享入口的动作类型。 */
enum class ShareAction {
    SEND,
    SEND_MULTIPLE,
    VIEW,
}

/**
 * Activity 解析后的分享快照。
 *
 * URI 只保留 Intent 授予的 `content://`；文本不在这里上传或复制。
 */
data class ShareIntentSnapshot(
    val action: ShareAction = ShareAction.SEND,
    val mimeTypes: List<String> = emptyList(),
    val text: String? = null,
    val uris: List<String> = emptyList(),
)

/** 交给 `organize/receive` 页面的内容；尚未上传、尚未发送。 */
data class SharePayload(
    val uris: List<String>,
    val text: String?,
    /** 文本超过 10,000 字，页面按大文本规则转为 `.txt` 文件。 */
    val textAsFile: Boolean,
    /** 文本恰好是单个 http(s) 链接时，页面额外显示「在内置浏览器中打开」。 */
    val browserUrl: String?,
    /** 超过 5 个时被丢弃的数量，页面提示「一次最多 5 个，已选前 5 个」。 */
    val droppedUriCount: Int,
)

/** 分享入口的转交结果（00 第 7.3 节）。 */
sealed interface ShareIntakeRoute {

    data class OrganizeReceive(
        val target: FluxRoute = FluxRoutes.Organize.Receive,
        val payload: SharePayload,
    ) : ShareIntakeRoute

    /** 没有可接收的内容。 */
    data object Ignore : ShareIntakeRoute
}

/**
 * 系统分享入口转交接口（docs/ENGINEERING.md 5.2.4）。
 *
 * FE-02 只负责把 Intent 快照变成「目标路由 + 内容」；页面与上传由 FE-14 实现。
 */
interface ShareIntakeRouter {

    /** 单次接收上限，与服务端单条消息附件上限一致。 */
    val maxItems: Int

    fun route(intent: ShareIntentSnapshot): ShareIntakeRoute
}

/**
 * FE-14 接入前的假实现：只做纯路由与上限裁剪，不复制、不上传任何内容。
 */
class FakeShareIntakeRouter(
    override val maxItems: Int = MAX_ITEMS,
) : ShareIntakeRouter {

    override fun route(intent: ShareIntentSnapshot): ShareIntakeRoute {
        val contentUris = intent.uris.filter(::isContentUri)
        val text = intent.text?.takeIf { it.isNotBlank() }
        if (contentUris.isEmpty() && text == null) return ShareIntakeRoute.Ignore

        val keptUris = contentUris.take(maxItems)
        val dropped = (contentUris.size - keptUris.size).coerceAtLeast(0)
        val textAsFile = text != null && text.length > LARGE_TEXT_THRESHOLD
        val browserUrl = text
            ?.trim()
            ?.takeIf { candidate -> candidate.none { it.isWhitespace() } && RouteParamType.URL.isValid(candidate) }

        return ShareIntakeRoute.OrganizeReceive(
            payload = SharePayload(
                uris = keptUris,
                text = text,
                textAsFile = textAsFile,
                browserUrl = browserUrl,
                droppedUriCount = dropped,
            ),
        )
    }

    private fun isContentUri(value: String): Boolean = try {
        URI(value).scheme?.lowercase() == "content"
    } catch (_: Exception) {
        false
    }

    companion object {
        const val MAX_ITEMS = 5
        const val LARGE_TEXT_THRESHOLD = 10_000
    }
}
