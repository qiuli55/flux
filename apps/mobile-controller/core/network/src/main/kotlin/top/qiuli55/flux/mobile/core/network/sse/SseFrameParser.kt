package top.qiuli55.flux.mobile.core.network.sse

/**
 * 一帧 SSE 事件（04 第 6.10 节）：
 *
 * ```
 * id: 12
 * event: task.event
 * data: {"seq":12,...}
 * ```
 */
data class SseFrame(
    /** `id:` 字段；缺省为 null，空字符串表示服务端要求重置 last event id。 */
    val id: String? = null,
    /** `event:` 字段。 */
    val event: String? = null,
    /** `data:` 字段，多行用 `\n` 连接。 */
    val data: String = "",
    /** `retry:` 字段（毫秒）。 */
    val retryMillis: Long? = null,
)

/**
 * SSE 组帧解析器（纯函数，便于单测）。
 *
 * 规则遵循 SSE 规范：
 * * 空行派发上一帧；
 * * `:` 开头是注释（心跳 `: keep-alive`）；
 * * 多行 `data` 用 `\n` 连接；
 * * `id`、`event`、`retry` 逐字段累积；
 * * 没有 `data` 的空帧不派发。
 */
class SseFrameParser {

    private val data = StringBuilder()
    private var event: String? = null
    private var id: String? = null
    private var retryMillis: Long? = null
    private var hasData = false

    /** 喂入一行（不含换行符）；凑满一帧时返回该帧。 */
    fun accept(line: String): SseFrame? {
        if (line.isEmpty()) return dispatch()
        if (line.startsWith(":")) return null

        val colon = line.indexOf(':')
        val field = if (colon < 0) line else line.substring(0, colon)
        var value = if (colon < 0) "" else line.substring(colon + 1)
        if (value.startsWith(" ")) value = value.substring(1)

        when (field) {
            "data" -> {
                if (hasData) data.append('\n')
                data.append(value)
                hasData = true
            }
            "event" -> event = value
            "id" -> id = value
            "retry" -> value.toLongOrNull()?.takeIf { it >= 0 }?.let { retryMillis = it }
            // 未知字段按规范忽略。
        }
        return null
    }

    /** 主动派发当前帧（流结束时调用，容忍最后一帧没有空行）。 */
    fun dispatch(): SseFrame? {
        if (!hasData) {
            resetEvent()
            return null
        }
        val frame = SseFrame(id = id, event = event, data = data.toString(), retryMillis = retryMillis)
        resetEvent()
        return frame
    }

    private fun resetEvent() {
        data.clear()
        event = null
        id = null
        retryMillis = null
        hasData = false
    }

    companion object {
        private val LINE_BREAK = Regex("\r\n|\r|\n")

        /** 一次性解析整段 SSE 文本。 */
        fun parse(text: String): List<SseFrame> {
            val parser = SseFrameParser()
            val frames = mutableListOf<SseFrame>()
            val body = text.removePrefix("\uFEFF")
            body.split(LINE_BREAK).forEach { line ->
                parser.accept(line)?.let(frames::add)
            }
            parser.dispatch()?.let(frames::add)
            return frames
        }
    }
}
