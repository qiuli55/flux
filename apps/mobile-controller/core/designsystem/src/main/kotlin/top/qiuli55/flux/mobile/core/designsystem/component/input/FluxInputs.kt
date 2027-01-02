package top.qiuli55.flux.mobile.core.designsystem.component.input

import androidx.compose.animation.core.animateDpAsState
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsFocusedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.defaultMinSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.selected
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import top.qiuli55.flux.mobile.core.designsystem.R
import top.qiuli55.flux.mobile.core.designsystem.component.common.fluxDisabledSemantics
import top.qiuli55.flux.mobile.core.designsystem.component.common.fluxFocusRing
import top.qiuli55.flux.mobile.core.designsystem.component.common.fluxPressedOverlay
import top.qiuli55.flux.mobile.core.designsystem.icon.FluxIcons
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

// ---------------------------------------------------------------- 6.6.1 文本字段

@Composable
fun FluxTextField(
    value: String,
    onValueChange: (String) -> Unit,
    modifier: Modifier = Modifier,
    label: String? = null,
    placeholder: String = "",
    error: String? = null,
    enabled: Boolean = true,
    readOnly: Boolean = false,
    singleLine: Boolean = true,
    isPassword: Boolean = false,
    maxLines: Int = if (singleLine) 1 else 6,
    leadingIcon: ImageVector? = null,
    keyboardOptions: KeyboardOptions = KeyboardOptions(
        keyboardType = if (isPassword) KeyboardType.Password else KeyboardType.Text,
        imeAction = if (singleLine) ImeAction.Done else ImeAction.Default,
    ),
    keyboardActions: KeyboardActions = KeyboardActions.Default,
    fieldModifier: Modifier = Modifier,
    trailing: (@Composable () -> Unit)? = null,
) {
    val colors = FluxTheme.colors
    val shapes = FluxTheme.shapes
    val interaction = remember { MutableInteractionSource() }
    val focused by interaction.collectIsFocusedAsState()
    var passwordVisible by remember { mutableStateOf(false) }
    val showPassword = stringResource(R.string.ds_show_password)
    val hidePassword = stringResource(R.string.ds_hide_password)
    val borderColor = when {
        !enabled -> Color.Transparent
        error != null -> colors.error
        focused -> colors.accent
        readOnly -> Color.Transparent
        else -> colors.edge
    }
    val borderWidth = when {
        error != null || focused -> 2.dp
        else -> 1.dp
    }
    val background = when {
        !enabled -> colors.disabled
        readOnly -> colors.subtle
        else -> colors.surface
    }
    val textColor = when {
        !enabled -> colors.disabledInk
        else -> colors.ink
    }

    Column(modifier = modifier.fillMaxWidth()) {
        if (!label.isNullOrBlank()) {
            Text(text = label, style = FluxTheme.type.captionStrong, color = colors.secondary)
            Spacer(modifier = Modifier.height(6.dp))
        }
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .defaultMinSize(minHeight = 52.dp)
                .background(background, shapes.r12)
                .then(if (borderColor == Color.Transparent) Modifier else Modifier.border(borderWidth, borderColor, shapes.r12))
                .padding(horizontal = 14.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            if (leadingIcon != null) {
                Icon(
                    imageVector = leadingIcon,
                    contentDescription = null,
                    modifier = Modifier.size(20.dp),
                    tint = colors.secondary,
                )
                Spacer(modifier = Modifier.width(8.dp))
            }
            BasicTextField(
                value = value,
                onValueChange = onValueChange,
                modifier = Modifier.weight(1f).then(fieldModifier),
                enabled = enabled,
                readOnly = readOnly,
                singleLine = singleLine,
                maxLines = maxLines,
                textStyle = FluxTheme.type.body.copy(color = textColor),
                cursorBrush = SolidColor(colors.accent),
                interactionSource = interaction,
                keyboardOptions = keyboardOptions,
                keyboardActions = keyboardActions,
                visualTransformation = if (isPassword && !passwordVisible) {
                    PasswordVisualTransformation()
                } else {
                    VisualTransformation.None
                },
                decorationBox = { inner ->
                    Box {
                        if (value.isEmpty() && placeholder.isNotEmpty()) {
                            Text(
                                text = placeholder,
                                style = FluxTheme.type.body,
                                color = colors.muted,
                            )
                        }
                        inner()
                    }
                },
            )
            if (isPassword) {
                Spacer(modifier = Modifier.width(6.dp))
                Box(
                    modifier = Modifier
                        .size(48.dp)
                        .clickable(
                            interactionSource = remember { MutableInteractionSource() },
                            indication = null,
                            role = Role.Button,
                            onClick = { passwordVisible = !passwordVisible },
                        )
                        .semantics {
                            contentDescription = if (passwordVisible) hidePassword else showPassword
                        },
                    contentAlignment = Alignment.Center,
                ) {
                    Icon(
                        imageVector = if (passwordVisible) FluxIcons.eyeOff else FluxIcons.eye,
                        contentDescription = null,
                        modifier = Modifier.size(20.dp),
                        tint = colors.secondary,
                    )
                }
            }
            trailing?.invoke()
        }
        if (error != null) {
            Spacer(modifier = Modifier.height(6.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(
                    imageVector = FluxIcons.alert,
                    contentDescription = null,
                    modifier = Modifier.size(14.dp),
                    tint = colors.error,
                )
                Spacer(modifier = Modifier.width(4.dp))
                Text(text = error, style = FluxTheme.type.caption, color = colors.error)
            }
        }
    }
}

/** 6.6.2 选择器：外观同文本字段，右侧 down 18。 */
@Composable
fun FluxSelect(
    label: String,
    value: String,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    placeholder: String = "请选择",
    enabled: Boolean = true,
) {
    val colors = FluxTheme.colors
    val shapes = FluxTheme.shapes
    val interaction = remember { MutableInteractionSource() }
    Column(modifier = modifier.fillMaxWidth()) {
        Text(text = label, style = FluxTheme.type.captionStrong, color = colors.secondary)
        Spacer(modifier = Modifier.height(6.dp))
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(min = 52.dp)
                .background(if (enabled) colors.surface else colors.disabled, shapes.r12)
                .border(1.dp, if (enabled) colors.edge else Color.Transparent, shapes.r12)
                .clickable(
                    interactionSource = interaction,
                    indication = null,
                    enabled = enabled,
                    role = Role.Button,
                    onClick = onClick,
                )
                .fluxPressedOverlay(interaction, filled = false, shape = shapes.r12)
                .fluxFocusRing(interaction, shapes.r12, cornerRadiusDp = 12)
                .fluxDisabledSemantics(enabled, reason = "不可用")
                .padding(horizontal = 14.dp, vertical = 8.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(
                text = value.ifEmpty { placeholder },
                style = FluxTheme.type.body,
                color = when {
                    !enabled -> colors.disabledInk
                    value.isEmpty() -> colors.muted
                    else -> colors.ink
                },
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f),
            )
            Icon(
                imageVector = FluxIcons.down,
                contentDescription = null,
                modifier = Modifier.size(18.dp),
                tint = colors.secondary,
            )
        }
    }
}

/** 6.6.3 搜索框：满宽 × 46、圆角 13。 */
@Composable
fun FluxSearchField(
    value: String,
    onValueChange: (String) -> Unit,
    modifier: Modifier = Modifier,
    placeholder: String = "搜索",
) {
    val colors = FluxTheme.colors
    val shapes = FluxTheme.shapes
    val interaction = remember { MutableInteractionSource() }
    val focused by interaction.collectIsFocusedAsState()
    Row(
        modifier = modifier
            .fillMaxWidth()
            .heightIn(min = 46.dp)
            .background(colors.surface, shapes.r13)
            .border(if (focused) 2.dp else 1.dp, if (focused) colors.accent else colors.line, shapes.r13)
            .padding(start = 14.dp, end = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(
            imageVector = FluxIcons.search,
            contentDescription = null,
            modifier = Modifier.size(20.dp),
            tint = colors.secondary,
        )
        Spacer(modifier = Modifier.width(10.dp))
        BasicTextField(
            value = value,
            onValueChange = onValueChange,
            modifier = Modifier.weight(1f),
            singleLine = true,
            textStyle = FluxTheme.type.bodyS.copy(color = colors.ink),
            cursorBrush = SolidColor(colors.accent),
            interactionSource = interaction,
            decorationBox = { inner ->
                Box {
                    if (value.isEmpty()) {
                        Text(text = placeholder, style = FluxTheme.type.bodyS, color = colors.secondary)
                    }
                    inner()
                }
            },
        )
        if (value.isNotEmpty()) {
            Box(
                modifier = Modifier
                    .size(48.dp)
                    .clickable(
                        interactionSource = remember { MutableInteractionSource() },
                        indication = null,
                        role = Role.Button,
                        onClick = { onValueChange("") },
                    )
                    .semantics { contentDescription = "清除搜索" },
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    imageVector = FluxIcons.close,
                    contentDescription = null,
                    modifier = Modifier.size(18.dp),
                    tint = colors.secondary,
                )
            }
        }
    }
}

/** 6.6.4 浏览器地址栏：高 45、圆角 14，加载进度 2 dp。 */
@Composable
fun FluxAddressBar(
    url: String,
    onUrlChange: (String) -> Unit,
    modifier: Modifier = Modifier,
    secure: Boolean = true,
    loading: Boolean = false,
    enabled: Boolean = true,
    placeholder: String = "输入网址",
) {
    val colors = FluxTheme.colors
    val shapes = FluxTheme.shapes
    val interaction = remember { MutableInteractionSource() }
    val focused by interaction.collectIsFocusedAsState()
    Box(
        modifier = modifier
            .heightIn(min = 45.dp)
            .background(colors.surface, shapes.r14)
            .border(if (focused) 2.dp else 1.dp, if (focused) colors.accent else colors.line, shapes.r14),
    ) {
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .heightIn(min = 45.dp)
                .padding(start = 12.dp, end = 12.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Icon(
                imageVector = if (secure) FluxIcons.lock else FluxIcons.globe,
                contentDescription = null,
                modifier = Modifier.size(17.dp),
                tint = colors.secondary,
            )
            Spacer(modifier = Modifier.width(8.dp))
            BasicTextField(
                value = url,
                onValueChange = onUrlChange,
                modifier = Modifier.weight(1f),
                enabled = enabled,
                singleLine = true,
                textStyle = FluxTheme.type.bodyS.copy(color = colors.ink),
                cursorBrush = SolidColor(colors.accent),
                interactionSource = interaction,
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = ImeAction.Go),
                decorationBox = { inner ->
                    Box {
                        if (url.isEmpty()) {
                            Text(text = placeholder, style = FluxTheme.type.bodyS, color = colors.secondary)
                        }
                        inner()
                    }
                },
            )
        }
        if (loading) {
            Box(
                modifier = Modifier
                    .align(Alignment.BottomCenter)
                    .fillMaxWidth()
                    .height(2.dp)
                    .background(colors.accent),
            )
        }
    }
}

/** 6.6.5 验证码格：单个隐藏输入 + 展示格。 */
@Composable
fun FluxOtpBoxes(
    value: String,
    length: Int,
    onValueChange: (String) -> Unit,
    modifier: Modifier = Modifier,
    error: Boolean = false,
    enabled: Boolean = true,
) {
    val colors = FluxTheme.colors
    val shapes = FluxTheme.shapes
    val interaction = remember { MutableInteractionSource() }
    val focused by interaction.collectIsFocusedAsState()
    val focusRequester = remember { FocusRequester() }
    Box(
        modifier = modifier
            .fillMaxWidth()
            .semantics {
                contentDescription = "验证码，共 $length 位，已输入 ${value.length} 位"
            },
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            repeat(length) { index ->
                val caretHere = focused && index == value.length
                Box(
                    modifier = Modifier
                        .weight(1f)
                        .height(61.dp)
                        .background(colors.surface, shapes.r11)
                        .border(
                            width = if (error || caretHere) 1.5.dp else 1.dp,
                            color = when {
                                error -> colors.error
                                caretHere -> colors.accent
                                else -> colors.line
                            },
                            shape = shapes.r11,
                        ),
                    contentAlignment = Alignment.Center,
                ) {
                    Text(
                        text = value.getOrNull(index)?.toString() ?: "",
                        fontSize = 24.sp,
                        fontWeight = FontWeight.Bold,
                        color = colors.ink,
                    )
                }
            }
        }
        BasicTextField(
            value = value,
            onValueChange = { raw ->
                onValueChange(raw.filter { it.isDigit() }.take(length))
            },
            modifier = Modifier
                .matchParentSize()
                .alpha(0.01f)
                .focusRequester(focusRequester),
            enabled = enabled,
            singleLine = true,
            interactionSource = interaction,
            keyboardOptions = KeyboardOptions(
                keyboardType = KeyboardType.NumberPassword,
                imeAction = ImeAction.Done,
            ),
            textStyle = FluxTheme.type.body.copy(color = Color.Transparent),
            cursorBrush = SolidColor(Color.Transparent),
        )
    }
}

/** 6.6.6 开关：44 × 26 轨道，整行可点击。 */
@Composable
fun FluxToggle(
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
    title: String,
    modifier: Modifier = Modifier,
    description: String? = null,
    enabled: Boolean = true,
) {
    val colors = FluxTheme.colors
    val thumbOffset by animateDpAsState(
        targetValue = if (checked) 18.dp else 0.dp,
        label = "flux-toggle-thumb",
    )
    Row(
        modifier = modifier
            .fillMaxWidth()
            .heightIn(min = 48.dp)
            .toggleable(
                value = checked,
                enabled = enabled,
                role = Role.Switch,
                onValueChange = onCheckedChange,
            )
            .semantics {
                stateDescription = if (checked) "已开启" else "已关闭"
            }
            .padding(vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(modifier = Modifier.weight(1f)) {
            Text(
                text = title,
                style = FluxTheme.type.label,
                color = if (enabled) colors.ink else colors.disabledInk,
            )
            if (!description.isNullOrBlank()) {
                Text(
                    text = description,
                    style = FluxTheme.type.caption,
                    color = if (enabled) colors.secondary else colors.disabledInk,
                )
            }
        }
        Spacer(modifier = Modifier.width(12.dp))
        Box(
            modifier = Modifier
                .size(width = 44.dp, height = 26.dp)
                .background(
                    when {
                        !enabled -> colors.disabled
                        checked -> colors.accent
                        else -> colors.subtle
                    },
                    FluxTheme.shapes.pill,
                )
                .padding(4.dp),
            contentAlignment = Alignment.CenterStart,
        ) {
            Box(
                modifier = Modifier
                    .offset(x = thumbOffset)
                    .size(18.dp)
                    .background(
                        when {
                            !enabled -> colors.disabledInk
                            checked -> colors.onAccent
                            else -> colors.secondary
                        },
                        FluxTheme.shapes.pill,
                    ),
            )
        }
    }
}

/** 6.6.7 单选圈：只作展示，热区由整卡/整行提供。 */
@Composable
fun FluxRadio(
    selected: Boolean,
    modifier: Modifier = Modifier,
    enabled: Boolean = true,
) {
    Box(
        modifier = modifier
            .size(18.dp)
            .border(
                1.5.dp,
                when {
                    !enabled -> FluxTheme.colors.disabledInk
                    selected -> FluxTheme.colors.accent
                    else -> FluxTheme.colors.edge
                },
                FluxTheme.shapes.pill,
            ),
        contentAlignment = Alignment.Center,
    ) {
        if (selected) {
            Box(
                modifier = Modifier
                    .size(8.dp)
                    .background(FluxTheme.colors.accent, FluxTheme.shapes.pill),
            )
        }
    }
}

/** 6.6.8 复选框：20 × 20、圆角 5，整行可点击。 */
@Composable
fun FluxCheckbox(
    checked: Boolean,
    onCheckedChange: (Boolean) -> Unit,
    modifier: Modifier = Modifier,
    label: String? = null,
    enabled: Boolean = true,
) {
    Row(
        modifier = modifier
            .fillMaxWidth()
            .heightIn(min = 48.dp)
            .toggleable(
                value = checked,
                enabled = enabled,
                role = Role.Checkbox,
                onValueChange = onCheckedChange,
            )
            .padding(vertical = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Box(
            modifier = Modifier
                .size(20.dp)
                .background(
                    when {
                        !enabled -> FluxTheme.colors.disabled
                        checked -> FluxTheme.colors.accent
                        else -> FluxTheme.colors.surface
                    },
                    FluxTheme.shapes.r5,
                )
                .then(
                    if (!checked) {
                        Modifier.border(1.5.dp, FluxTheme.colors.edge, FluxTheme.shapes.r5)
                    } else {
                        Modifier
                    }
                ),
            contentAlignment = Alignment.Center,
        ) {
            if (checked) {
                Icon(
                    imageVector = FluxIcons.check,
                    contentDescription = null,
                    modifier = Modifier.size(14.dp),
                    tint = FluxTheme.colors.onAccent,
                )
            }
        }
        if (label != null) {
            Spacer(modifier = Modifier.width(10.dp))
            Text(text = label, style = FluxTheme.type.body, color = FluxTheme.colors.ink)
        }
    }
}

/** 6.6.9 色块：颜色属于作者内容，不随主题改变。 */
enum class FluxSwatchVariant { Round, Rect }

@Composable
fun FluxSwatch(
    color: Color,
    selected: Boolean,
    onClick: () -> Unit,
    modifier: Modifier = Modifier,
    variant: FluxSwatchVariant = FluxSwatchVariant.Round,
    contentName: String? = null,
) {
    val shapes = FluxTheme.shapes
    val interaction = remember { MutableInteractionSource() }
    val description = contentName ?: "#%08X".format(color.toArgb())
    Box(
        modifier = modifier
            .size(48.dp)
            .clickable(
                interactionSource = interaction,
                indication = null,
                role = Role.RadioButton,
                onClick = onClick,
            )
            .fluxFocusRing(interaction, shapes.r10, cornerRadiusDp = 10)
            .semantics {
                role = Role.RadioButton
                this.selected = selected
                contentDescription = "颜色 $description"
            },
        contentAlignment = Alignment.Center,
    ) {
        val visualModifier = when (variant) {
            FluxSwatchVariant.Round -> Modifier.size(26.dp)
            FluxSwatchVariant.Rect -> Modifier.size(width = 43.dp, height = 40.dp)
        }
        Box(
            modifier = visualModifier
                .background(color, if (variant == FluxSwatchVariant.Round) shapes.pill else shapes.r10)
                .border(
                    width = if (selected) 1.5.dp else 1.dp,
                    color = if (selected) FluxTheme.colors.accent else FluxTheme.colors.edge,
                    shape = if (variant == FluxSwatchVariant.Round) shapes.pill else shapes.r10,
                ),
        )
    }
}
