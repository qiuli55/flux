package top.qiuli55.flux.mobile.ui.v2

import kotlinx.coroutines.CancellationException
import top.qiuli55.flux.mobile.data.GeminiLoginSession

/**
 * Gemini 企业登录轮询的纯逻辑（不依赖 ViewModel / 协程调度，便于单测）。
 *
 * 与桌面 `PollGeminiAsync`、Web `pollGemini` 对齐：瞬时网络错误忽略并继续下一轮，
 * 只有终态（success / failed）才停止；协程取消不能当作网络错误吞掉。
 */
internal object GeminiLoginPolling {

    enum class Next {
        /** 仍在等待，或本次是瞬时错误：继续轮询。 */
        CONTINUE,

        /** 拿到非 pending 的终态：停止轮询。 */
        STOP,

        /** 协程被取消：结束轮询。 */
        CANCELLED,
    }

    /**
     * 归类一次轮询结果。
     *
     * @param session 成功拿到的会话；本次出错时为 null。
     * @param error 本次抛出的异常；成功时为 null。
     */
    fun classify(session: GeminiLoginSession?, error: Throwable? = null): Next = when {
        error is CancellationException -> Next.CANCELLED
        error != null -> Next.CONTINUE
        session == null -> Next.CONTINUE
        session.isPending -> Next.CONTINUE
        else -> Next.STOP
    }
}
