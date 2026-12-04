package top.qiuli55.flux.mobile.core.designsystem.haptics

import android.os.Build
import android.view.HapticFeedbackConstants
import android.view.View
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.platform.LocalView

/**
 * 触感反馈常量（02 第 9 节）。
 *
 * 统一走 `View.performHapticFeedback`，跟随系统触感设置；不使用 `Vibrator`，
 * 也不提供 App 内开关。API 26–29 没有 CONFIRM / REJECT，按规格回退。
 */
object FluxHapticFeedback {
    const val LONG_PRESS: Int = HapticFeedbackConstants.LONG_PRESS
    const val CLOCK_TICK: Int = HapticFeedbackConstants.CLOCK_TICK

    /** 检查通过、发送成功、提取完成等。 */
    val CONFIRM: Int
        get() = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            HapticFeedbackConstants.CONFIRM
        } else {
            HapticFeedbackConstants.VIRTUAL_KEY
        }

    /** 检查失败、发送失败、被阻止的操作。 */
    val REJECT: Int
        get() = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            HapticFeedbackConstants.REJECT
        } else {
            HapticFeedbackConstants.LONG_PRESS
        }
}

/** 把规格里的触感时机包装成方法，避免组件里到处写常量与版本判断。 */
class FluxHaptics internal constructor(private val view: View) {

    fun longPress() = perform(FluxHapticFeedback.LONG_PRESS)

    /** 分段、芯片、思考档位、单选项、开关、下拉刷新阈值、开始录音。 */
    fun tick() = perform(FluxHapticFeedback.CLOCK_TICK)

    /** 密钥/连接器/GitHub 检查通过、提取完成、整理完成、大文本转文件。 */
    fun confirm() = perform(FluxHapticFeedback.CONFIRM)

    /** 检查失败、授权未完成、发送/保存失败、被阻止的操作。 */
    fun reject() = perform(FluxHapticFeedback.REJECT)

    private fun perform(constant: Int) {
        view.performHapticFeedback(constant)
    }
}

/** 在 Composable 中取得触感入口；内部绑定当前 View。 */
@Composable
fun rememberFluxHaptics(): FluxHaptics {
    val view = LocalView.current
    return remember(view) { FluxHaptics(view) }
}
