package top.qiuli55.flux.mobile.ui.research

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.LinearEasing
import androidx.compose.animation.core.RepeatMode
import androidx.compose.animation.core.StartOffset
import androidx.compose.animation.core.animateFloat
import androidx.compose.animation.core.animateFloatAsState
import androidx.compose.animation.core.infiniteRepeatable
import androidx.compose.animation.core.rememberInfiniteTransition
import androidx.compose.animation.core.snap
import androidx.compose.animation.core.tween
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.interaction.collectIsPressedAsState
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.CallSplit
import androidx.compose.material.icons.outlined.Check
import androidx.compose.material.icons.outlined.Description
import androidx.compose.material.icons.outlined.KeyboardArrowRight
import androidx.compose.material.icons.outlined.LocalOffer
import androidx.compose.material.icons.outlined.ManageSearch
import androidx.compose.material.icons.outlined.Schedule
import androidx.compose.material.icons.outlined.Search
import androidx.compose.material.icons.outlined.Shield
import androidx.compose.material.icons.outlined.TableChart
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.withFrameNanos
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.layout.LayoutCoordinates
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlin.random.Random
import kotlinx.coroutines.delay
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme

object ResearchRunTestTags {
    const val CARD = "research-run-card"
    const val ENTRY = "research-run-entry"
    const val BACK = "research-run-back"
    const val ACTION = "research-run-action"

    fun task(id: String): String = "research-run-task-$id"
}

// 树的几何：主干中心 9 / 任务环中心 38 / 子步骤图标中心 70。
private val TrunkX = 9.dp
private val TaskRingCenterX = 38.dp
private val StepIconCenterX = 70.dp
private val QuestionTextStart = 26.dp
private val TaskTextStart = 54.dp
private val StepTextStart = 84.dp

/**
 * 并行研究任务树卡片。
 *
 * 只读取 [ResearchRunState]；任务展开、Stop / Restart 通过回调交回调用方。
 * 颜色全部来自 [FluxTheme.colors]，动效只做 alpha / scale / rotation / translation。
 */
@Composable
fun ResearchRunCard(
    state: ResearchRunState,
    onToggleTask: (String) -> Unit,
    onStopRestart: () -> Unit,
    modifier: Modifier = Modifier,
) {
    val colors = FluxTheme.colors
    val shape = FluxTheme.shapes.r20
    val reduceMotion = FluxTheme.reduceMotion
    val enter = remember { Animatable(if (reduceMotion) 1f else 0f) }
    LaunchedEffect(reduceMotion) {
        if (reduceMotion) {
            enter.snapTo(1f)
        } else {
            enter.animateTo(1f, tween(300, easing = FastOutSlowInEasing))
        }
    }
    val breatheScale = if (reduceMotion) {
        1f
    } else {
        val transition = rememberInfiniteTransition(label = "research-breathe")
        val value by transition.animateFloat(
            initialValue = 0.998f,
            targetValue = 1.002f,
            animationSpec = infiniteRepeatable(
                animation = tween(1_500, easing = FastOutSlowInEasing),
                repeatMode = RepeatMode.Reverse,
                initialStartOffset = StartOffset(1_100),
            ),
            label = "research-breathe-scale",
        )
        value
    }

    Box(
        modifier
            .fillMaxWidth()
            .testTag(ResearchRunTestTags.CARD)
            .graphicsLayer {
                alpha = enter.value
                translationY = (1f - enter.value) * 16.dp.toPx()
            },
    ) {
        Column(
            Modifier
                .fillMaxWidth()
                .shadow(2.dp, shape)
                .clip(shape)
                .background(colors.surface)
                .border(1.dp, colors.line, shape)
                .padding(18.dp),
        ) {
            Column(
                Modifier
                    .fillMaxWidth()
                    .graphicsLayer {
                        scaleX = breatheScale
                        scaleY = breatheScale
                    },
            ) {
                ResearchHeader(state)
                Spacer(Modifier.height(14.dp))
                ResearchBody(state, onToggleTask)
                ResearchFooter(state, onStopRestart)
            }
        }
    }
}

// ------------------------------------------------------------------ 顶部

@Composable
private fun ResearchHeader(state: ResearchRunState) {
    val colors = FluxTheme.colors
    val agents = state.totalAgents
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Box(
            Modifier
                .size(40.dp)
                .clip(FluxTheme.shapes.r11)
                .background(colors.ink),
            contentAlignment = Alignment.Center,
        ) {
            Icon(
                Icons.Outlined.ManageSearch,
                contentDescription = null,
                tint = colors.canvas,
                modifier = Modifier.size(20.dp),
            )
        }
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Text(
                text = "Research run",
                style = FluxTheme.type.titleS.copy(fontSize = 17.sp, lineHeight = 22.sp),
                color = colors.ink,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
            Text(
                text = if (agents == 1) "1 agent in parallel" else "$agents agents in parallel",
                style = FluxTheme.type.bodyS.copy(fontSize = 13.sp, lineHeight = 18.sp),
                color = colors.secondary,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
        Spacer(Modifier.width(8.dp))
        ResearchStatusPill(state)
    }
}

@Composable
private fun ResearchStatusPill(state: ResearchRunState) {
    val colors = FluxTheme.colors
    val foreground = when (state.phase) {
        ResearchRunPhase.RUNNING -> colors.accent
        ResearchRunPhase.DONE -> colors.success
        ResearchRunPhase.STOPPED -> colors.secondary
    }
    val background = when (state.phase) {
        ResearchRunPhase.RUNNING -> colors.accentBg
        ResearchRunPhase.DONE -> colors.successBg
        ResearchRunPhase.STOPPED -> colors.subtle
    }
    val border = when (state.phase) {
        ResearchRunPhase.RUNNING -> colors.accent.copy(alpha = .36f)
        ResearchRunPhase.DONE -> colors.success.copy(alpha = .42f)
        ResearchRunPhase.STOPPED -> colors.line
    }
    Row(
        Modifier
            .heightIn(min = 26.dp)
            .clip(FluxTheme.shapes.pill)
            .background(background)
            .border(1.dp, border, FluxTheme.shapes.pill)
            .padding(start = 10.dp, end = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (state.phase == ResearchRunPhase.DONE) {
            Icon(
                Icons.Outlined.Check,
                contentDescription = null,
                tint = foreground,
                modifier = Modifier.size(13.dp),
            )
        } else {
            ResearchPulseDot(
                color = foreground,
                active = state.phase == ResearchRunPhase.RUNNING,
            )
        }
        Spacer(Modifier.width(6.dp))
        Text(
            text = state.statusLabel,
            style = FluxTheme.type.labelXs.copy(fontSize = 12.5.sp, lineHeight = 18.sp),
            color = foreground,
            maxLines = 1,
        )
    }
}

@Composable
private fun ResearchPulseDot(color: Color, active: Boolean) {
    val reduceMotion = FluxTheme.reduceMotion
    val scale = if (!active || reduceMotion) {
        1f
    } else {
        val transition = rememberInfiniteTransition(label = "research-pill")
        val value by transition.animateFloat(
            initialValue = .8f,
            targetValue = 1.2f,
            animationSpec = infiniteRepeatable(
                animation = tween(750, easing = FastOutSlowInEasing),
                repeatMode = RepeatMode.Reverse,
            ),
            label = "research-pill-scale",
        )
        value
    }
    Box(
        Modifier
            .size(7.dp)
            .graphicsLayer {
                scaleX = scale
                scaleY = scale
            }
            .background(color, CircleShape),
    )
}

// ------------------------------------------------------------------ 主体

@Composable
private fun ResearchBody(state: ResearchRunState, onToggleTask: (String) -> Unit) {
    Box(
        Modifier
            .fillMaxWidth()
            .clip(FluxTheme.shapes.r16)
            .background(FluxTheme.colors.subtle)
            .padding(horizontal = 16.dp, vertical = 18.dp),
    ) {
        ResearchFlow(state, onToggleTask)
    }
}

@Composable
private fun ResearchFlow(state: ResearchRunState, onToggleTask: (String) -> Unit) {
    val colors = FluxTheme.colors
    val reduceMotion = FluxTheme.reduceMotion
    var flowCoordinates by remember { mutableStateOf<LayoutCoordinates?>(null) }
    var lastRowCoordinates by remember { mutableStateOf<LayoutCoordinates?>(null) }
    var answerRowCoordinates by remember { mutableStateOf<LayoutCoordinates?>(null) }
    var lastTaskCenter by remember { mutableFloatStateOf(0f) }
    var answerCenter by remember { mutableFloatStateOf(0f) }
    val draw = remember { Animatable(if (reduceMotion) 1f else 0f) }

    LaunchedEffect(reduceMotion) {
        if (reduceMotion) {
            draw.snapTo(1f)
        } else {
            draw.snapTo(0f)
            delay(320)
            draw.animateTo(1f, tween(800, easing = LinearEasing))
        }
    }
    // 父容器和子行的测量回调顺序不稳定：拿到任一侧坐标后重新算一次相对位置。
    LaunchedEffect(flowCoordinates, lastRowCoordinates, answerRowCoordinates) {
        val flow = flowCoordinates ?: return@LaunchedEffect
        lastRowCoordinates?.let { lastTaskCenter = centerInFlow(flow, it) }
        answerRowCoordinates?.let { answerCenter = centerInFlow(flow, it) }
    }

    Box(
        Modifier
            .fillMaxWidth()
            .onGloballyPositioned { coordinates ->
                if (flowCoordinates !== coordinates) flowCoordinates = coordinates
            },
    ) {
        Canvas(Modifier.matchParentSize()) {
            val dotY = 11.dp.toPx()
            val targetY = if (state.answer != null) answerCenter else lastTaskCenter
            val endY = dotY + (targetY - dotY) * draw.value
            if (endY > dotY + .5f) {
                drawLine(
                    color = colors.edge.copy(alpha = .38f),
                    start = Offset(TrunkX.toPx(), dotY),
                    end = Offset(TrunkX.toPx(), endY),
                    strokeWidth = 2.dp.toPx(),
                    pathEffect = PathEffect.dashPathEffect(
                        intervals = floatArrayOf(3.dp.toPx(), 4.dp.toPx()),
                    ),
                )
            }
            drawCircle(
                color = colors.ink,
                radius = 4.dp.toPx(),
                center = Offset(TrunkX.toPx(), dotY),
            )
        }

        Column(Modifier.fillMaxWidth()) {
            ResearchQuestionRow(state.question)
            ResearchSplitRow(state.splitLabel)
            Column(
                Modifier
                    .fillMaxWidth()
                    .padding(top = 12.dp),
                verticalArrangement = Arrangement.spacedBy(10.dp),
            ) {
                state.tasks.forEachIndexed { index, task ->
                    key(task.id) {
                        val isLast = index == state.tasks.lastIndex
                        ResearchTaskBlock(
                            task = task,
                            isLast = isLast,
                            spinning = state.phase == ResearchRunPhase.RUNNING,
                            onLastRowPositioned = { coordinates ->
                                if (lastRowCoordinates !== coordinates) {
                                    lastRowCoordinates = coordinates
                                }
                                flowCoordinates?.let {
                                    lastTaskCenter = centerInFlow(it, coordinates)
                                }
                            },
                            onToggle = { onToggleTask(task.id) },
                        )
                    }
                }
            }
            if (state.answer != null) {
                ResearchAnswerBlock(
                    answer = state.answer,
                    onRowPositioned = { coordinates ->
                        if (answerRowCoordinates !== coordinates) {
                            answerRowCoordinates = coordinates
                        }
                        flowCoordinates?.let {
                            answerCenter = centerInFlow(it, coordinates)
                        }
                    },
                )
            }
        }
    }
}

private fun centerInFlow(flow: LayoutCoordinates, row: LayoutCoordinates): Float {
    val top = flow.localPositionOf(row, Offset.Zero).y
    return top + row.size.height / 2f
}

@Composable
private fun ResearchQuestionRow(text: String) {
    Row(
        Modifier
            .fillMaxWidth()
            .heightIn(min = 22.dp)
            .padding(start = QuestionTextStart),
    ) {
        DecodedText(
            text = text,
            style = FluxTheme.type.body.copy(
                fontSize = 15.sp,
                lineHeight = 22.sp,
                fontWeight = FontWeight.Medium,
            ),
            color = FluxTheme.colors.ink,
            durationMillis = 700,
            modifier = Modifier.fillMaxWidth(),
            maxLines = 4,
        )
    }
}

@Composable
private fun ResearchSplitRow(text: String) {
    val colors = FluxTheme.colors
    ResearchFadeIn(startDelayMillis = 240, durationMillis = 260) {
        Box(
            Modifier
                .fillMaxWidth()
                .padding(top = 14.dp),
        ) {
            Icon(
                Icons.Outlined.CallSplit,
                contentDescription = null,
                tint = colors.secondary,
                modifier = Modifier
                    .offset(x = 1.dp, y = 2.dp)
                    .size(16.dp),
            )
            DecodedText(
                text = text,
                style = FluxTheme.type.bodyS.copy(fontSize = 13.5.sp, lineHeight = 20.sp),
                color = colors.secondary,
                durationMillis = 520,
                startDelayMillis = 260,
                modifier = Modifier.padding(start = QuestionTextStart),
                maxLines = 3,
            )
        }
    }
}

// ------------------------------------------------------------------ 任务

@Composable
private fun ResearchTaskBlock(
    task: ResearchTaskState,
    isLast: Boolean,
    spinning: Boolean,
    onLastRowPositioned: (LayoutCoordinates) -> Unit,
    onToggle: () -> Unit,
) {
    ResearchTaskEnter {
        Column(Modifier.fillMaxWidth()) {
            ResearchTaskRow(
                task = task,
                isLast = isLast,
                spinning = spinning,
                onRowPositioned = onLastRowPositioned,
                onToggle = onToggle,
            )
            val showSteps = task.phase == ResearchTaskPhase.RUNNING ||
                (task.phase == ResearchTaskPhase.DONE && task.expanded)
            if (showSteps) {
                ResearchSteps(task, spinning)
            }
            if (task.phase == ResearchTaskPhase.DONE && task.finding.isNotBlank()) {
                ResearchFindingRow(task.finding)
            }
        }
    }
}

@Composable
private fun ResearchTaskRow(
    task: ResearchTaskState,
    isLast: Boolean,
    spinning: Boolean,
    onRowPositioned: (LayoutCoordinates) -> Unit,
    onToggle: () -> Unit,
) {
    val colors = FluxTheme.colors
    val reduceMotion = FluxTheme.reduceMotion
    val done = task.phase == ResearchTaskPhase.DONE
    val rotation by animateFloatAsState(
        targetValue = if (task.expanded) 90f else 0f,
        animationSpec = if (reduceMotion) snap() else tween(160),
        label = "research-chevron",
    )
    Box(
        Modifier
            .fillMaxWidth()
            .heightIn(min = 36.dp)
            .testTag(ResearchRunTestTags.task(task.id))
            .then(
                if (isLast) {
                    Modifier.onGloballyPositioned { coordinates ->
                        onRowPositioned(coordinates)
                    }
                } else {
                    Modifier
                },
            )
            .then(
                if (done) {
                    Modifier
                        .clickable(
                            enabled = true,
                            onClickLabel = if (task.expanded) "Hide steps" else "Show steps",
                            role = Role.Button,
                            onClick = onToggle,
                        )
                        .semantics {
                            stateDescription = if (task.expanded) "Expanded" else "Collapsed"
                        }
                } else {
                    Modifier
                },
            ),
    ) {
        Canvas(Modifier.matchParentSize()) {
            drawTaskElbow(colors.accent)
        }
        if (done) {
            ResearchCheckIcon(
                diameter = 14.dp,
                modifier = Modifier
                    .align(Alignment.CenterStart)
                    .offset(x = 31.dp),
            )
        } else {
            ResearchSpinner(
                diameter = 14.dp,
                strokeWidth = 1.8.dp,
                spinning = spinning,
                modifier = Modifier
                    .align(Alignment.CenterStart)
                    .offset(x = 31.dp),
            )
        }
        Row(
            Modifier
                .fillMaxWidth()
                .padding(start = TaskTextStart, end = 2.dp, top = 2.dp, bottom = 2.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            DecodedText(
                text = task.title,
                style = FluxTheme.type.body.copy(
                    fontSize = 14.5.sp,
                    lineHeight = 20.sp,
                    fontWeight = FontWeight.SemiBold,
                ),
                color = colors.ink,
                durationMillis = 620,
                modifier = Modifier.weight(1f),
                maxLines = 2,
            )
            Spacer(Modifier.width(8.dp))
            Text(
                text = formatResearchDuration(task.elapsedMillis),
                style = researchMono(12.5f),
                color = colors.muted,
                maxLines = 1,
            )
            if (done) {
                Spacer(Modifier.width(4.dp))
                Icon(
                    Icons.Outlined.KeyboardArrowRight,
                    contentDescription = null,
                    tint = colors.muted,
                    modifier = Modifier
                        .size(14.dp)
                        .graphicsLayer { rotationZ = rotation },
                )
            }
        }
    }
}

@Composable
private fun ResearchSteps(task: ResearchTaskState, spinning: Boolean) {
    Column(Modifier.fillMaxWidth()) {
        task.steps.forEachIndexed { index, step ->
            val isLastStep = !task.loading && index == task.steps.lastIndex
            ResearchStepRow(step, isLast = isLastStep)
        }
        if (task.loading) {
            ResearchLoadingRow(spinning = spinning)
        }
    }
}

@Composable
private fun ResearchStepRow(step: ResearchStepState, isLast: Boolean) {
    val colors = FluxTheme.colors
    Box(
        Modifier
            .fillMaxWidth()
            .heightIn(min = 30.dp),
    ) {
        Canvas(Modifier.matchParentSize()) {
            drawStepHook(colors.accent, isLast)
        }
        Icon(
            imageVector = step.icon.vector(),
            contentDescription = null,
            tint = colors.secondary,
            modifier = Modifier
                .align(Alignment.CenterStart)
                .offset(x = 62.dp)
                .size(16.dp),
        )
        Row(
            Modifier
                .fillMaxWidth()
                .padding(start = StepTextStart, end = 2.dp, top = 5.dp, bottom = 5.dp),
        ) {
            DecodedText(
                text = step.title,
                style = FluxTheme.type.bodyS.copy(fontSize = 13.5.sp, lineHeight = 20.sp),
                color = colors.secondary,
                durationMillis = 380,
                modifier = Modifier.weight(1f),
                maxLines = 2,
            )
        }
    }
}

@Composable
private fun ResearchLoadingRow(spinning: Boolean) {
    val colors = FluxTheme.colors
    val reduceMotion = FluxTheme.reduceMotion
    val skeletonAlpha = if (reduceMotion) {
        1f
    } else {
        val transition = rememberInfiniteTransition(label = "research-skeleton")
        val value by transition.animateFloat(
            initialValue = .55f,
            targetValue = 1f,
            animationSpec = infiniteRepeatable(
                animation = tween(700, easing = FastOutSlowInEasing),
                repeatMode = RepeatMode.Reverse,
            ),
            label = "research-skeleton-alpha",
        )
        value
    }
    BoxWithConstraints(
        Modifier
            .fillMaxWidth()
            .height(30.dp),
    ) {
        val skeletonWidth = minOf(170.dp, maxWidth * .6f)
        Canvas(Modifier.matchParentSize()) {
            drawStepHook(colors.accent, isLast = true)
        }
        ResearchSpinner(
            diameter = 12.dp,
            strokeWidth = 1.6.dp,
            spinning = spinning,
            modifier = Modifier
                .align(Alignment.CenterStart)
                .offset(x = 64.dp),
        )
        Box(
            Modifier
                .align(Alignment.CenterStart)
                .offset(x = StepTextStart)
                .width(skeletonWidth)
                .height(10.dp)
                .clip(FluxTheme.shapes.pill)
                .background(colors.line)
                .graphicsLayer { alpha = skeletonAlpha },
        )
    }
}

@Composable
private fun ResearchFindingRow(finding: String) {
    val colors = FluxTheme.colors
    ResearchFadeIn(durationMillis = 260) {
        Box(
            Modifier
                .fillMaxWidth()
                .heightIn(min = 32.dp),
        ) {
            ResearchCheckIcon(
                diameter = 16.dp,
                modifier = Modifier
                    .align(Alignment.CenterStart)
                    .offset(x = 62.dp),
            )
            Row(
                Modifier
                    .fillMaxWidth()
                    .padding(start = StepTextStart, end = 2.dp, top = 4.dp, bottom = 4.dp),
            ) {
                DecodedText(
                    text = finding,
                    style = FluxTheme.type.bodyS.copy(
                        fontSize = 13.5.sp,
                        lineHeight = 20.sp,
                        fontWeight = FontWeight.SemiBold,
                    ),
                    color = colors.success,
                    durationMillis = 420,
                    modifier = Modifier.weight(1f),
                    maxLines = 2,
                )
            }
        }
    }
}

// ------------------------------------------------------------------ 答案

@Composable
private fun ResearchAnswerBlock(
    answer: ResearchAnswerState,
    onRowPositioned: (LayoutCoordinates) -> Unit,
) {
    val colors = FluxTheme.colors
    ResearchFadeIn(durationMillis = 320) {
        Column(
            Modifier
                .fillMaxWidth()
                .padding(top = 16.dp),
        ) {
            Box(
                Modifier
                    .fillMaxWidth()
                    .heightIn(min = 28.dp)
                    .onGloballyPositioned { coordinates ->
                        onRowPositioned(coordinates)
                    },
            ) {
                ResearchCheckIcon(
                    diameter = 16.dp,
                    modifier = Modifier
                        .align(Alignment.CenterStart)
                        .offset(x = 1.dp),
                )
                Text(
                    text = "Answer",
                    modifier = Modifier
                        .align(Alignment.CenterStart)
                        .padding(start = QuestionTextStart),
                    style = FluxTheme.type.label.copy(fontSize = 15.sp, lineHeight = 22.sp),
                    color = colors.ink,
                    maxLines = 1,
                )
            }
            DecodedText(
                text = answer.lead,
                style = FluxTheme.type.body.copy(fontSize = 14.sp, lineHeight = 21.sp),
                color = colors.secondary,
                durationMillis = 420,
                startDelayMillis = 140,
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(start = QuestionTextStart, top = 6.dp, bottom = 8.dp),
                maxLines = 3,
            )
            Column(
                Modifier
                    .fillMaxWidth()
                    .padding(start = QuestionTextStart),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                answer.points.forEachIndexed { index, point ->
                    ResearchFadeIn(
                        startDelayMillis = 200 + index * 150,
                        durationMillis = 280,
                    ) {
                        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.Top) {
                            Box(
                                Modifier
                                    .padding(top = 1.dp)
                                    .size(20.dp)
                                    .clip(FluxTheme.shapes.r6)
                                    .background(colors.line.copy(alpha = .65f)),
                                contentAlignment = Alignment.Center,
                            ) {
                                Text(
                                    text = "${index + 1}",
                                    style = researchMono(11f, FontWeight.SemiBold),
                                    color = colors.muted,
                                    maxLines = 1,
                                )
                            }
                            Spacer(Modifier.width(10.dp))
                            DecodedText(
                                text = point,
                                style = FluxTheme.type.body.copy(fontSize = 14.sp, lineHeight = 21.sp),
                                color = colors.secondary,
                                durationMillis = 520,
                                modifier = Modifier.weight(1f),
                                maxLines = 4,
                            )
                        }
                    }
                }
            }
        }
    }
}

// ------------------------------------------------------------------ 底部

@Composable
private fun ResearchFooter(state: ResearchRunState, onStopRestart: () -> Unit) {
    val colors = FluxTheme.colors
    Row(
        Modifier
            .fillMaxWidth()
            .padding(start = 2.dp, end = 2.dp, top = 14.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Row(Modifier.weight(1f), verticalAlignment = Alignment.CenterVertically) {
            ResearchMetric(
                label = "Time",
                value = formatResearchElapsed(state.elapsedSeconds),
                modifier = Modifier.weight(1f),
                first = true,
            )
            ResearchMetricDivider()
            ResearchMetric(
                label = "Sources",
                value = state.sources.toString(),
                modifier = Modifier.weight(1f),
            )
            ResearchMetricDivider()
            ResearchMetric(
                label = "Tokens",
                value = formatResearchTokens(state.tokens),
                modifier = Modifier.weight(1f),
            )
        }
        Spacer(Modifier.width(12.dp))
        ResearchActionButton(state.actionLabel, onStopRestart)
    }
}

@Composable
private fun ResearchMetric(
    label: String,
    value: String,
    modifier: Modifier = Modifier,
    first: Boolean = false,
) {
    val colors = FluxTheme.colors
    Column(
        modifier.padding(start = if (first) 0.dp else 12.dp),
    ) {
        Text(
            text = label,
            style = FluxTheme.type.meta.copy(fontSize = 11.5.sp, lineHeight = 16.sp),
            color = colors.muted,
            maxLines = 1,
        )
        Text(
            text = value,
            style = researchMono(15f, FontWeight.SemiBold),
            color = colors.ink,
            maxLines = 1,
            overflow = TextOverflow.Ellipsis,
        )
    }
}

@Composable
private fun ResearchMetricDivider() {
    Box(
        Modifier
            .padding(horizontal = 1.dp)
            .width(1.dp)
            .height(28.dp)
            .background(FluxTheme.colors.line),
    )
}

@Composable
private fun ResearchActionButton(label: String, onClick: () -> Unit) {
    val colors = FluxTheme.colors
    val reduceMotion = FluxTheme.reduceMotion
    val interaction = remember { MutableInteractionSource() }
    val pressed by interaction.collectIsPressedAsState()
    val scale by animateFloatAsState(
        targetValue = if (pressed && !reduceMotion) .97f else 1f,
        animationSpec = tween(120),
        label = "research-action-press",
    )
    Box(
        Modifier
            .testTag(ResearchRunTestTags.ACTION)
            .graphicsLayer {
                scaleX = scale
                scaleY = scale
            }
            .clip(FluxTheme.shapes.pill)
            .background(colors.ink)
            .clickable(
                interactionSource = interaction,
                indication = null,
                role = Role.Button,
                onClick = onClick,
            )
            .height(40.dp)
            .widthIn(min = 104.dp)
            .padding(horizontal = 22.dp),
        contentAlignment = Alignment.Center,
    ) {
        Text(
            text = label,
            style = FluxTheme.type.labelS.copy(fontSize = 14.sp, lineHeight = 20.sp),
            color = colors.canvas,
            maxLines = 1,
        )
    }
}

// ------------------------------------------------------------------ 动效 / 绘制

@Composable
private fun ResearchFadeIn(
    startDelayMillis: Int = 0,
    durationMillis: Int = 260,
    content: @Composable () -> Unit,
) {
    if (FluxTheme.reduceMotion) {
        content()
        return
    }
    val alpha = remember { Animatable(0f) }
    LaunchedEffect(Unit) {
        if (startDelayMillis > 0) delay(startDelayMillis.toLong())
        alpha.animateTo(1f, tween(durationMillis, easing = FastOutSlowInEasing))
    }
    Box(Modifier.graphicsLayer { this.alpha = alpha.value }) {
        content()
    }
}

@Composable
private fun ResearchTaskEnter(content: @Composable () -> Unit) {
    if (FluxTheme.reduceMotion) {
        content()
        return
    }
    val progress = remember { Animatable(0f) }
    LaunchedEffect(Unit) {
        progress.animateTo(1f, tween(260, easing = FastOutSlowInEasing))
    }
    Box(
        Modifier.graphicsLayer {
            alpha = progress.value
            translationY = (1f - progress.value) * 8.dp.toPx()
        },
    ) {
        content()
    }
}

@Composable
private fun DecodedText(
    text: String,
    style: TextStyle,
    color: Color,
    modifier: Modifier = Modifier,
    durationMillis: Int = 620,
    startDelayMillis: Int = 0,
    maxLines: Int = Int.MAX_VALUE,
) {
    val reduceMotion = FluxTheme.reduceMotion
    val random = remember(text) { Random.Default }
    var display by remember(text, reduceMotion) {
        mutableStateOf(
            when {
                reduceMotion || text.isEmpty() -> text
                startDelayMillis > 0 -> ""
                else -> decodeResearchText(text, 0f, random)
            },
        )
    }
    LaunchedEffect(text, reduceMotion) {
        if (reduceMotion || text.isEmpty()) {
            display = text
            return@LaunchedEffect
        }
        if (startDelayMillis > 0) delay(startDelayMillis.toLong())
        val startNanos = withFrameNanos { it }
        val durationNanos = durationMillis * 1_000_000L
        while (true) {
            val now = withFrameNanos { it }
            val progress = ((now - startNanos).toFloat() / durationNanos).coerceIn(0f, 1f)
            display = decodeResearchText(text, progress, random)
            if (progress >= 1f) break
        }
        display = text
    }
    Text(
        text = display,
        modifier = modifier,
        style = style,
        color = color,
        maxLines = maxLines,
        overflow = TextOverflow.Ellipsis,
    )
}

@Composable
private fun ResearchSpinner(
    diameter: Dp,
    strokeWidth: Dp,
    spinning: Boolean,
    modifier: Modifier = Modifier,
) {
    val colors = FluxTheme.colors
    val reduceMotion = FluxTheme.reduceMotion
    val rotation = if (!spinning || reduceMotion) {
        0f
    } else {
        val transition = rememberInfiniteTransition(label = "research-spinner")
        val value by transition.animateFloat(
            initialValue = 0f,
            targetValue = 360f,
            animationSpec = infiniteRepeatable(
                animation = tween(900, easing = LinearEasing),
            ),
            label = "research-spinner-angle",
        )
        value
    }
    Canvas(
        modifier
            .size(diameter)
            .graphicsLayer { rotationZ = rotation },
    ) {
        val stroke = strokeWidth.toPx()
        val edge = size.minDimension - stroke
        drawCircle(
            color = colors.edge.copy(alpha = .35f),
            radius = edge / 2f,
            style = Stroke(stroke),
        )
        drawArc(
            color = colors.accent,
            startAngle = -90f,
            sweepAngle = 100f,
            useCenter = false,
            topLeft = Offset(stroke / 2f, stroke / 2f),
            size = Size(edge, edge),
            style = Stroke(stroke, cap = StrokeCap.Round),
        )
    }
}

@Composable
private fun ResearchCheckIcon(diameter: Dp, modifier: Modifier = Modifier) {
    val colors = FluxTheme.colors
    Canvas(modifier.size(diameter)) {
        val canvasSize = size
        val stroke = (diameter.toPx() * .12f).coerceAtLeast(1.dp.toPx())
        drawCircle(color = colors.success, radius = canvasSize.minDimension / 2f)
        val check = Path().apply {
            moveTo(canvasSize.width * .28f, canvasSize.height * .52f)
            lineTo(canvasSize.width * .44f, canvasSize.height * .68f)
            lineTo(canvasSize.width * .73f, canvasSize.height * .35f)
        }
        drawPath(
            path = check,
            color = colors.onAccent,
            style = Stroke(stroke, cap = StrokeCap.Round, join = StrokeJoin.Round),
        )
    }
}

private fun DrawScope.drawTaskElbow(color: Color) {
    val center = size.height / 2f
    val x = TrunkX.toPx()
    val end = (TaskRingCenterX - 7.dp).toPx()
    val corner = 8.dp.toPx()
    val start = (center - 12.dp.toPx()).coerceAtLeast(0f)
    val path = Path().apply {
        moveTo(x, start)
        lineTo(x, (center - corner).coerceAtLeast(start))
        quadraticBezierTo(x, center, x + corner, center)
        lineTo(end, center)
    }
    drawPath(
        path = path,
        color = color,
        style = Stroke(
            width = 1.6.dp.toPx(),
            cap = StrokeCap.Round,
            join = StrokeJoin.Round,
        ),
    )
}

private fun DrawScope.drawStepHook(color: Color, isLast: Boolean) {
    val x = TaskRingCenterX.toPx()
    val iconLeft = (StepIconCenterX - 8.dp).toPx()
    val center = size.height / 2f
    val corner = 8.dp.toPx()
    val bottom = if (isLast) center else size.height
    drawLine(
        color = color,
        start = Offset(x, 0f),
        end = Offset(x, bottom),
        strokeWidth = 1.6.dp.toPx(),
    )
    val path = Path().apply {
        moveTo(x, (center - corner).coerceAtLeast(0f))
        quadraticBezierTo(x, center, x + corner, center)
        lineTo(iconLeft, center)
    }
    drawPath(
        path = path,
        color = color,
        style = Stroke(
            width = 1.6.dp.toPx(),
            cap = StrokeCap.Round,
            join = StrokeJoin.Round,
        ),
    )
}

private fun ResearchStepIcon.vector() = when (this) {
    ResearchStepIcon.SEARCH -> Icons.Outlined.Search
    ResearchStepIcon.REVIEWS -> Icons.Outlined.Description
    ResearchStepIcon.TABLE -> Icons.Outlined.TableChart
    ResearchStepIcon.CLOCK -> Icons.Outlined.Schedule
    ResearchStepIcon.TAG -> Icons.Outlined.LocalOffer
    ResearchStepIcon.SHIELD -> Icons.Outlined.Shield
}

private fun researchMono(size: Float, weight: FontWeight = FontWeight.Medium): TextStyle = TextStyle(
    fontFamily = FontFamily.Monospace,
    fontSize = size.sp,
    lineHeight = (size * 1.35f).sp,
    fontWeight = weight,
    fontFeatureSettings = "tnum",
)
