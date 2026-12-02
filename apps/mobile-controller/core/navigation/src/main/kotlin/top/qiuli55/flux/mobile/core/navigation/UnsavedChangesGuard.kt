package top.qiuli55.flux.mobile.core.navigation

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue

/** 页面向导航层声明「是否有未保存修改」。 */
fun interface UnsavedChangesSource {
    fun hasUnsavedChanges(): Boolean
}

/** 离开确认状态机。 */
sealed interface UnsavedChangesState {
    /** 没有待确认的离开动作。 */
    data object Idle : UnsavedChangesState

    /** 当前页有未保存修改，等待用户选择「放弃 / 继续编辑」。 */
    data object AwaitingConfirmation : UnsavedChangesState
}

/** 一次返回请求的处理结果。 */
enum class LeaveDecision {
    /** 可以直接离开；回调已经执行。 */
    LEAVE_NOW,

    /** 需要先显示确认对话框；用户确认后再调用 [UnsavedChangesGuard.confirmDiscard]。 */
    SHOW_CONFIRMATION,
}

/**
 * 离开前确认的统一状态机（00 第 5.5 节）。
 *
 * 页面在进入时注册 [UnsavedChangesSource]，离开时统一走 [requestLeave]：
 *  - 没有未保存修改：立即执行离开动作；
 *  - 有未保存修改：进入 [UnsavedChangesState.AwaitingConfirmation]，由 UI 弹确认；
 *    [confirmDiscard] 执行离开动作且只执行一次，[keepEditing] 丢弃这次离开请求。
 *
 * 读取来源时抛异常按「有未保存修改」处理，避免因为页面状态异常而静默丢数据。
 */
class UnsavedChangesGuard {

    private val sources = linkedMapOf<String, UnsavedChangesSource>()
    private var pendingLeave: (() -> Unit)? = null

    var state: UnsavedChangesState by mutableStateOf(UnsavedChangesState.Idle)
        private set

    /**
     * 注册某个路由的未保存修改来源。
     *
     * @return 注销函数；页面销毁时调用。
     */
    fun register(routeName: String, source: UnsavedChangesSource): () -> Unit {
        sources[routeName] = source
        return { sources.remove(routeName, source) }
    }

    fun unregister(routeName: String) {
        sources.remove(routeName)
    }

    fun hasUnsavedChanges(routeName: String): Boolean = try {
        sources[routeName]?.hasUnsavedChanges() ?: false
    } catch (_: Exception) {
        true
    }

    /**
     * 请求离开 [routeName]。
     *
     * @param onLeave 真正执行离开的动作（`navigateUp`、切换 Tab 等）。
     */
    fun requestLeave(routeName: String, onLeave: () -> Unit): LeaveDecision {
        if (state == UnsavedChangesState.AwaitingConfirmation) {
            // 已经有一次待确认的离开；忽略重复返回，避免覆盖原动作。
            return LeaveDecision.SHOW_CONFIRMATION
        }
        if (!hasUnsavedChanges(routeName)) {
            onLeave()
            return LeaveDecision.LEAVE_NOW
        }
        pendingLeave = onLeave
        state = UnsavedChangesState.AwaitingConfirmation
        return LeaveDecision.SHOW_CONFIRMATION
    }

    /**
     * 用户选择「放弃修改」：执行待处理的离开动作。
     *
     * @return 是否确实执行了动作；不在确认态时返回 false。
     */
    fun confirmDiscard(): Boolean {
        if (state != UnsavedChangesState.AwaitingConfirmation) return false
        val action = pendingLeave
        pendingLeave = null
        state = UnsavedChangesState.Idle
        action?.invoke()
        return action != null
    }

    /** 用户选择「继续编辑」：丢弃这次离开请求。 */
    fun keepEditing() {
        pendingLeave = null
        state = UnsavedChangesState.Idle
    }
}
