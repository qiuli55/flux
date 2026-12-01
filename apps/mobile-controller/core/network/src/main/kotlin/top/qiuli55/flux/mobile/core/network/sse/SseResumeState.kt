package top.qiuli55.flux.mobile.core.network.sse

/**
 * SSE 断线续传状态（04 第 6.10 节）。
 *
 * 服务端同时支持 Query `after_seq` 与请求头 `Last-Event-ID`，两者取较大值。
 */
data class SseResumeState(
    /** 已收到的最大事件序号。 */
    val afterSeq: Long = 0,
    /** 最近一次 `id:` 原文；空字符串表示服务端要求重置。 */
    val lastEventId: String? = null,
) {

    /** 本次连接要带的 `after_seq`。 */
    val queryAfterSeq: Long get() = afterSeq

    /** 本次连接要带的 `Last-Event-ID`；没有则不带该头。 */
    val lastEventIdHeader: String? get() = lastEventId?.takeIf { it.isNotEmpty() }

    /** 收到一帧后更新状态。 */
    fun onFrame(frame: SseFrame): SseResumeState {
        val frameId = frame.id ?: return this
        if (frameId.isEmpty()) {
            // 服务端清空 last event id；已确认的 after_seq 保留。
            return copy(lastEventId = null)
        }
        val numeric = frameId.toLongOrNull()
        return copy(
            afterSeq = if (numeric != null) maxOf(afterSeq, numeric) else afterSeq,
            lastEventId = frameId,
        )
    }

    companion object {
        /** 从持久化值恢复；after_seq 与 Last-Event-ID 取较大值。 */
        fun from(lastEventId: String?, afterSeq: Long): SseResumeState {
            val numeric = lastEventId?.toLongOrNull() ?: 0
            return SseResumeState(
                afterSeq = maxOf(afterSeq, numeric),
                lastEventId = lastEventId,
            )
        }
    }
}
