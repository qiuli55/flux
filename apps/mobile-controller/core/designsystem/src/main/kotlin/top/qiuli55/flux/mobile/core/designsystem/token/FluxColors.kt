package top.qiuli55.flux.mobile.core.designsystem.token

import androidx.compose.runtime.Immutable
import androidx.compose.ui.graphics.Color

/**
 * 纸间主题的全部颜色令牌（FE-01）。
 *
 * 浅色与深色各一份实例（[LightFluxColors] / [DarkFluxColors]，由
 * `generateFluxTokens` 从 `tokens/design-tokens.json` 生成），结构完全相同，
 * 切换主题只更换实例。业务组件只能通过 `FluxTheme.colors` 取色。
 *
 * 各令牌的用途与「不能用于」以 01 第 3 节表格为准：
 *   * [canvas] 页面背景 / 未选中分段筛选底 / 文档编辑字段底；不能用于卡片底。
 *   * [surface] 卡片、输入区、底部 Tab、图标按钮底、次按钮底；不能用于浮层底。
 *   * [raised] 浮层、确认面板、下拉菜单、对话框；不能用于普通卡片。
 *   * [subtle] 图标承托块、中性芯片底、骨架屏、头像底；不能用于文字。
 *   * [line] 卡片描边、分隔线、次按钮描边；不能用于输入框描边。
 *   * [edge] 输入框默认描边、浮层描边、单选圈、复选框描边。
 *   * [ink] 正文、标题、图标默认色。
 *   * [secondary] 次级说明、字段标签、未选中 Tab、占位文字；不能用于主动作。
 *   * [muted] 时间、来源、不可用服务名、列表箭头；不能用于必读信息。
 *   * [accent] 主按钮底、选中态文字与描边、链接、发送、焦点环；不能用于大面积背景。
 *   * [accentBg] 用户消息气泡、选中底、强调提示条底；不能用于正文背景。
 *   * [onAccent] 主按钮、悬浮按钮、发送按钮上的文字与图标。
 *   * [success] / [successBg] 成功与信息状态（同时配图标与文字）。
 *   * [warn] / [warnBg] 需要确认、受限、可能已停住、停止中。
 *   * [error] / [errorBg] 失败、授权失效、危险动作；不能用于普通提示。
 *   * [disabled] / [disabledInk] 真正不可操作的按钮底与文字。
 *   * [scrim] 浮层遮罩（01 第 3.1 节补充令牌）。
 */
@Immutable
data class FluxColors(
    val canvas: Color,
    val surface: Color,
    val raised: Color,
    val subtle: Color,
    val line: Color,
    val edge: Color,
    val ink: Color,
    val secondary: Color,
    val muted: Color,
    val accent: Color,
    val accentBg: Color,
    val onAccent: Color,
    val success: Color,
    val successBg: Color,
    val warn: Color,
    val warnBg: Color,
    val error: Color,
    val errorBg: Color,
    val disabled: Color,
    val disabledInk: Color,
    val scrim: Color,
    val isDark: Boolean,
)
