package top.qiuli55.flux.mobile.ui.v2

import android.annotation.SuppressLint
import android.content.Intent
import android.view.ViewGroup
import android.webkit.CookieManager
import android.webkit.WebSettings
import android.webkit.WebView
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Add
import androidx.compose.material.icons.outlined.ArrowBack
import androidx.compose.material.icons.outlined.Chat
import androidx.compose.material.icons.outlined.Delete
import androidx.compose.material.icons.outlined.Description
import androidx.compose.material.icons.outlined.DesignServices
import androidx.compose.material.icons.outlined.KeyboardArrowRight
import androidx.compose.material.icons.outlined.Language
import androidx.compose.material.icons.outlined.Layers
import androidx.compose.material.icons.outlined.Save
import androidx.compose.material.icons.outlined.Share
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.CornerRadius
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import top.qiuli55.flux.mobile.core.designsystem.component.button.FluxButton
import top.qiuli55.flux.mobile.core.designsystem.component.button.FluxButtonVariant
import top.qiuli55.flux.mobile.core.designsystem.component.button.FluxTextButton
import top.qiuli55.flux.mobile.core.designsystem.component.card.FluxEmptyIllustration
import top.qiuli55.flux.mobile.core.designsystem.component.card.FluxEmptyIllustrationVariant
import top.qiuli55.flux.mobile.core.designsystem.component.card.FluxNote
import top.qiuli55.flux.mobile.core.designsystem.component.card.FluxWorkCardDoc
import top.qiuli55.flux.mobile.core.designsystem.component.card.FluxWorkCardThumbnail
import top.qiuli55.flux.mobile.core.designsystem.component.chip.FluxChipTone
import top.qiuli55.flux.mobile.core.designsystem.component.chip.FluxSegmentedFilter
import top.qiuli55.flux.mobile.core.designsystem.component.feedback.FluxSkeletonBlock
import top.qiuli55.flux.mobile.core.designsystem.component.header.FluxRootHeader
import top.qiuli55.flux.mobile.core.designsystem.component.input.FluxTextField
import top.qiuli55.flux.mobile.core.designsystem.icon.FluxIcons
import top.qiuli55.flux.mobile.core.designsystem.theme.FluxTheme
import top.qiuli55.flux.mobile.data.Artifact

private const val FILTER_ALL = ""
private const val FILTER_DESIGN = "design"
private const val FILTER_PAGE = "page"
private const val FILTER_DOC = "doc"

private fun artifactTypeLabel(type: String): String = when (type) {
    "design" -> "设计稿 / 画布"
    "doc" -> "文档"
    "page" -> "交互页面"
    // 后端将来新增类型时不要崩，也不要误标成「页面」：用通用标签兜底。
    else -> "创作"
}

private fun artifactTypeIcon(type: String): ImageVector = when (type) {
    "design" -> Icons.Outlined.Layers
    "doc" -> Icons.Outlined.Description
    else -> Icons.Outlined.Language
}

/** ISO 时间串只展示到分钟；不认识的格式原样返回。 */
private fun prettyTime(raw: String): String {
    if (raw.isBlank()) return ""
    return raw.replace('T', ' ').take(16)
}

/** 对话生成和手动建立的作品使用同一个后端列表。 */
@Composable
fun ArtifactsScreen(
    state: ArtifactsState,
    extraTop: Dp,
    showBack: Boolean,
    onBack: () -> Unit,
    onReload: () -> Unit,
    onFilter: (String) -> Unit,
    onOpenArtifact: (String) -> Unit,
    onOpenDesign: (String) -> Unit,
    onCreate: (String, String) -> Unit,
    onOpenDesignStudio: () -> Unit,
    onDismissMessages: () -> Unit,
) {
    var newOpen by remember { mutableStateOf(false) }
    var query by androidx.compose.runtime.saveable.rememberSaveable { mutableStateOf("") }
    val matching = remember(state.artifacts, query) { searchCreations(state.artifacts, query) }
    val visible = if (state.filter.isBlank()) matching else matching.filter { it.type == state.filter }
    val colors = FluxTheme.colors
    val filters = listOf(FILTER_ALL, FILTER_PAGE, FILTER_DESIGN, FILTER_DOC)
    val pageCount = matching.count { it.type == FILTER_PAGE }
    val designCount = matching.count { it.type == FILTER_DESIGN }
    val docCount = matching.count { it.type == FILTER_DOC }

    V2PullRefresh(
        modifier = Modifier.fillMaxSize().padding(top = extraTop),
        onRefresh = {
            onReload()
            kotlinx.coroutines.delay(500)
        },
    ) {
        LazyVerticalGrid(
            columns = GridCells.Fixed(2),
            modifier = Modifier.fillMaxSize(),
            contentPadding = PaddingValues(start = 20.dp, end = 20.dp, bottom = 24.dp),
            horizontalArrangement = Arrangement.spacedBy(14.dp),
            verticalArrangement = Arrangement.spacedBy(18.dp),
        ) {
            if (showBack) {
                item(span = { GridItemSpan(maxLineSpan) }) { FluxTextButton("返回", onBack) }
            }
            item(span = { GridItemSpan(maxLineSpan) }) {
                // RootHeader supplies its own side gutters. The grid owns the remaining ones.
                FluxRootHeader(
                    title = "创作",
                    subtitle = if (visible.isEmpty()) "让一段对话，有一个落点。" else "把片刻灵感，留成作品。",
                    actionIcon = FluxIcons.plus,
                    actionDescription = "新建创作",
                    onAction = {
                        onDismissMessages()
                        newOpen = true
                    },
                    horizontalPadding = 0.dp,
                )
            }
            item(span = { GridItemSpan(maxLineSpan) }) {
                FluxSegmentedFilter(
                    items = listOf(
                        "全部",
                        "交互页面 $pageCount",
                        "设计稿 $designCount",
                        "文档 $docCount",
                    ),
                    selectedIndex = filters.indexOf(state.filter).coerceAtLeast(0),
                    onSelected = { onFilter(filters[it]) },
                )
            }
            item(span = { GridItemSpan(maxLineSpan) }) {
                CreationSearch(query) { query = it }
                if (query.isBlank() && state.artifacts.isEmpty()) ZoneResponsibilityBanner(state.filter)
            }

            if (state.error != null || state.notice != null) {
                item(span = { GridItemSpan(maxLineSpan) }) {
                    ArtifactFlash(state.error ?: state.notice, state.error != null, onDismissMessages)
                }
            }
            if (state.filter == FILTER_DESIGN) {
                item(span = { GridItemSpan(maxLineSpan) }) { DesignStudioEntry(onOpenDesignStudio) }
            }
            when {
                state.loading && visible.isEmpty() -> item(span = { GridItemSpan(maxLineSpan) }) {
                    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                        FluxSkeletonBlock(.85f, height = 20.dp)
                        FluxSkeletonBlock(.6f, height = 16.dp)
                    }
                }
                visible.isEmpty() -> item(span = { GridItemSpan(maxLineSpan) }) {
                    Column(
                        Modifier.fillMaxWidth().padding(vertical = 26.dp),
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(14.dp),
                    ) {
                        if (state.error == null) {
                            FluxEmptyIllustration(FluxEmptyIllustrationVariant.Paper)
                            Text(if (query.isBlank()) "这里还没有创作" else "没有匹配的作品", style = FluxTheme.type.serifHeadline, color = colors.ink)
                            Text(if (query.isBlank()) "从对话整理内容，或在这里新建。" else "换个关键词，或切换到全部。", style = FluxTheme.type.caption, color = colors.secondary)
                        }
                        if (state.error != null) {
                            FluxButton("重新加载", onReload, variant = FluxButtonVariant.Secondary)
                        }
                    }
                }
                state.filter == FILTER_ALL -> {
                    val zoneOrder = listOf(
                        Triple(FILTER_PAGE, "交互页面", "可运行 HTML / 3D / WebGL / 交互组件"),
                        Triple(FILTER_DESIGN, "设计稿 / 画布", "静态视觉稿与多屏画板"),
                        Triple(FILTER_DOC, "文档", "Markdown 报告与方案"),
                    )
                    zoneOrder.forEach { (zoneType, zoneTitle, zoneDesc) ->
                        val group = visible.filter { it.type == zoneType }
                        if (group.isNotEmpty()) {
                            item(
                                key = "header:$zoneType",
                                span = { GridItemSpan(maxLineSpan) },
                            ) {
                                ZoneSectionHeader(
                                    title = "$zoneTitle（${group.size}）",
                                    subtitle = zoneDesc,
                                )
                            }
                            items(
                                group,
                                key = { it.id },
                                span = { item -> GridItemSpan(if (item.type == FILTER_DOC) maxLineSpan else 1) },
                            ) { artifact ->
                                PaperWorkCard(artifact) {
                                    val designId = artifact.designId
                                    if (designId != null) onOpenDesign(designId) else onOpenArtifact(artifact.id)
                                }
                            }
                        }
                    }
                }
                else -> items(
                    visible,
                    key = { it.id },
                    span = { item -> GridItemSpan(if (item.type == FILTER_DOC) maxLineSpan else 1) },
                ) { artifact ->
                    PaperWorkCard(artifact) {
                        val designId = artifact.designId
                        if (designId != null) onOpenDesign(designId) else onOpenArtifact(artifact.id)
                    }
                }
            }
        }
    }
    if (newOpen) {
        ArtifactCreateSheet(
            creating = state.creating,
            error = state.error,
            onDismiss = { newOpen = false },
            onCreate = onCreate,
            onOpenDesignStudio = {
                newOpen = false
                onOpenDesignStudio()
            },
        )
    }
}

@Composable
private fun ZoneResponsibilityBanner(filter: String) {
    val (title, body) = when (filter) {
        FILTER_PAGE -> "交互页面区 · 可运行" to
            "存放可运行的单文件网页、3D / WebGL / Three.js / Canvas、动画与生成式交互组件（点开直接运行）。"
        FILTER_DESIGN -> "设计稿 / 画布区 · 静态视觉稿" to
            "存放 Luma 设计工作室的静态 UI 视觉稿、线框图与多屏画板，不与可运行网页混放。"
        FILTER_DOC -> "文档区 · Markdown" to
            "存放技术方案、分析报告、规格说明与复盘笔记，专注长文结构化阅读。"
        else -> "创作三分区 · 各司其职" to
            "交互页面（可运行 HTML / 3D）、设计稿 / 画布（静态视觉稿）、文档（Markdown）按区分组展示，互不串区。"
    }
    Column(
        Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(14.dp))
            .background(V2Colors.ink(.035f))
            .border(1.dp, V2Colors.ink(.07f), RoundedCornerShape(14.dp))
            .padding(horizontal = 12.dp, vertical = 10.dp),
    ) {
        Label(title, 11.5f, V2Colors.ink(.86f), FontWeight.SemiBold)
        Spacer(Modifier.height(3.dp))
        Label(body, 10f, V2Colors.ink(.50f), maxLines = 3)
    }
}

@Composable
private fun ZoneSectionHeader(title: String, subtitle: String) {
    Row(
        Modifier
            .fillMaxWidth()
            .padding(top = 4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Label(title, 12.5f, V2Colors.ink(.88f), FontWeight.SemiBold)
        Spacer(Modifier.width(8.dp))
        Label(subtitle, 10f, V2Colors.ink(.42f), maxLines = 1)
    }
}

@Composable
private fun PaperWorkCard(artifact: Artifact, onClick: () -> Unit) {
    val title = artifact.title.ifBlank { "未命名创作" }
    val type = (if (artifact.pinned) "置顶 · " else "") + artifactTypeLabel(artifact.type) +
        if (artifact.type == FILTER_DESIGN) " · ${artifact.screenCount} 屏" else if (artifact.version > 0) " · v${artifact.version}" else ""
    if (artifact.type == FILTER_DOC) {
        FluxWorkCardDoc(
            typeLabel = type,
            title = title,
            summary = artifactCoverText(artifact).joinToString(" ").ifBlank { artifact.description },
            meta = listOfNotNull(prettyTime(artifact.updatedAt).takeIf { it.isNotBlank() },
                "来自对话".takeIf { artifact.sourceTaskId != null }).joinToString(" · "),
            onClick = onClick,
        )
    } else {
        FluxWorkCardThumbnail(type, title, onClick) {
            ArtifactCover(artifact)
        }
    }
}

/**
 * 卡片封面走哪条渲染分支：设计稿画布 / 文本预览 / 占位图标。
 *
 * 判定独立成纯函数，列表只管画，单测也能直接覆盖「有预览 / 无预览 / 空节点」。
 */
internal enum class ArtifactCoverMode { DESIGN_CANVAS, TEXT_PREVIEW, PLACEHOLDER }

internal fun artifactCoverMode(artifact: Artifact): ArtifactCoverMode = when {
    artifact.type == "design" ->
        if (artifact.preview?.nodes?.isNotEmpty() == true) {
            ArtifactCoverMode.DESIGN_CANVAS
        } else {
            ArtifactCoverMode.PLACEHOLDER
        }
    // page / doc 列表只有 summary：能抽出可读文字就做轻量文本预览，否则退回占位图标。
    artifactCoverText(artifact).isNotEmpty() -> ArtifactCoverMode.TEXT_PREVIEW
    else -> ArtifactCoverMode.PLACEHOLDER
}

/** 封面文本预览的行：page 先去 HTML 标签，doc 去掉 Markdown 标记，最多四行。 */
internal fun artifactCoverText(artifact: Artifact): List<String> =
    artifactCoverText(artifact.type, artifact.summary)

internal fun artifactCoverText(type: String, summary: String): List<String> {
    val plain = if (type == "page") htmlToPlainText(summary) else summary
    return plain
        .split('\n')
        .map { plainMarkdownLine(it) }
        .filter { it.isNotBlank() }
        .take(4)
}

private val htmlBlockBreak = Regex(
    "(?i)<\\s*(br|/p|/div|/h[1-6]|/li|/tr|/section|/article)\\s*/?>",
)
private val htmlTag = Regex("(?s)<[^>]+>")

/** 页面摘要是 HTML 片段：去标签、还原常用实体，保留段落换行。 */
internal fun htmlToPlainText(html: String): String {
    if (html.isBlank()) return ""
    return html
        .replace(htmlBlockBreak, "\n")
        .replace(htmlTag, " ")
        .replace("&nbsp;", " ")
        .replace("&amp;", "&")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", "\"")
        .replace("&#39;", "'")
        .split('\n')
        .map { it.replace(Regex("\\s+"), " ").trim() }
        .filter { it.isNotEmpty() }
        .joinToString("\n")
}

private val headingMarker = Regex("^#{1,6}\\s+")
private val listMarker = Regex("^([-*+]|\\d+[.)])\\s+")
private val quoteMarker = Regex("^>\\s?")
private val inlineImage = Regex("!\\[([^\\]]*)\\]\\([^)]*\\)")
private val inlineLink = Regex("\\[([^\\]]+)\\]\\([^)]*\\)")
private val inlineCode = Regex("`([^`]*)`")
private val inlineBold = Regex("\\*\\*(.+?)\\*\\*")
private val inlineItalicStar = Regex("(?<!\\*)\\*(?!\\*)(.+?)(?<!\\*)\\*(?!\\*)")
private val inlineItalicUnder = Regex("(?<![\\w])_([^_]+)_(?![\\w])")

/** 单行 Markdown → 纯文本：去掉标题 / 列表 / 引用记号与行内标记，只留可读文字。 */
internal fun plainMarkdownLine(raw: String): String {
    var line = raw.trim()
    line = line.replace(headingMarker, "")
    line = line.replace(listMarker, "")
    line = line.replace(quoteMarker, "")
    line = line
        .replace(inlineImage, "$1")
        .replace(inlineLink, "$1")
        .replace(inlineCode, "$1")
        .replace(inlineBold, "$1")
        .replace(inlineItalicStar, "$1")
        .replace(inlineItalicUnder, "$1")
    return line.trim()
}

@Composable
private fun ArtifactCover(artifact: Artifact) {
    val type = artifact.type
    Box(
        Modifier
            .fillMaxSize()
            .background(
                Brush.linearGradient(
                    listOf(
                        V2Colors.ink(.055f),
                        V2Colors.ink(.015f),
                    ),
                ),
            ),
    ) {
        when (artifactCoverMode(artifact)) {
            ArtifactCoverMode.DESIGN_CANVAS -> {
                val preview = artifact.preview
                if (preview != null) {
                    DesignCoverPreview(
                        modifier = Modifier.fillMaxSize(),
                        preview = preview,
                        bg = null,
                    )
                } else {
                    ArtifactCoverPlaceholder(type, Modifier.fillMaxSize())
                }
            }
            ArtifactCoverMode.TEXT_PREVIEW -> ArtifactTextCoverPreview(
                type = type,
                lines = artifactCoverText(artifact),
                modifier = Modifier.fillMaxSize(),
            )
            ArtifactCoverMode.PLACEHOLDER ->
                ArtifactCoverPlaceholder(type, Modifier.fillMaxSize())
        }
        ArtifactCoverTypeBadge(
            type,
            Modifier.align(Alignment.BottomStart).padding(8.dp),
        )
        Label(
            if (type == "design") "${artifact.screenCount} 屏" else artifactTypeLabel(type),
            9f,
            V2Colors.ink(.62f),
            modifier = Modifier
                .align(Alignment.BottomEnd)
                .padding(8.dp)
                .clip(RoundedCornerShape(999.dp))
                .background(V2Colors.surface.copy(alpha = .82f))
                .padding(horizontal = 6.dp, vertical = 2.dp),
        )
    }
}

/** 占位图标：两张略微错开的圆角页面轮廓，对齐参考图的「空白文档」视觉。 */
@Composable
internal fun ArtifactCoverPlaceholder(type: String, modifier: Modifier = Modifier) {
    val outline = V2Colors.ink(.22f)
    val pageFill = V2Colors.surface
    Canvas(modifier) {
        val pageHeight = size.height * .46f
        val pageWidth = pageHeight * .74f
        val overlap = pageWidth * .20f
        val radius = CornerRadius(pageWidth * .10f)
        val stroke = Stroke(width = 1.1.dp.toPx())
        val centerX = size.width / 2f
        val centerY = size.height / 2f

        // 后面那张偏右上。
        val back = Offset(
            centerX - pageWidth / 2f + overlap,
            centerY - pageHeight / 2f - overlap * .55f,
        )
        drawRoundRect(
            color = pageFill,
            topLeft = back,
            size = Size(pageWidth, pageHeight),
            cornerRadius = radius,
        )
        drawRoundRect(
            color = outline,
            topLeft = back,
            size = Size(pageWidth, pageHeight),
            cornerRadius = radius,
            style = stroke,
        )

        // 前面那张偏左下，用实底盖住后面的轮廓交叠处。
        val front = Offset(
            centerX - pageWidth / 2f - overlap,
            centerY - pageHeight / 2f + overlap * .55f,
        )
        drawRoundRect(
            color = pageFill,
            topLeft = front,
            size = Size(pageWidth, pageHeight),
            cornerRadius = radius,
        )
        drawRoundRect(
            color = outline,
            topLeft = front,
            size = Size(pageWidth, pageHeight),
            cornerRadius = radius,
            style = stroke,
        )

        // 类型细节：文档偏文字行，页面偏浏览器地址条，设计偏版式块。
        val detail = outline.copy(alpha = outline.alpha * .62f)
        val left = front.x + pageWidth * .16f
        val contentWidth = pageWidth * .68f
        val lineHeight = (pageHeight * .045f).coerceAtLeast(1.2.dp.toPx())
        when (type) {
            "page" -> {
                drawRoundRect(
                    color = detail,
                    topLeft = Offset(left, front.y + pageHeight * .14f),
                    size = Size(contentWidth, lineHeight * 1.4f),
                    cornerRadius = CornerRadius(lineHeight),
                )
                repeat(2) { index ->
                    drawRoundRect(
                        color = detail.copy(alpha = detail.alpha * .72f),
                        topLeft = Offset(left, front.y + pageHeight * (.34f + index * .16f)),
                        size = Size(contentWidth * if (index == 0) .9f else .64f, lineHeight),
                        cornerRadius = CornerRadius(lineHeight / 2f),
                    )
                }
            }
            "doc" -> {
                repeat(3) { index ->
                    drawRoundRect(
                        color = detail.copy(alpha = detail.alpha * if (index == 0) 1f else .7f),
                        topLeft = Offset(left, front.y + pageHeight * (.26f + index * .15f)),
                        size = Size(contentWidth * (1f - index * .14f), lineHeight),
                        cornerRadius = CornerRadius(lineHeight / 2f),
                    )
                }
            }
            else -> {
                drawRoundRect(
                    color = detail,
                    topLeft = Offset(left, front.y + pageHeight * .24f),
                    size = Size(pageWidth * .30f, pageHeight * .26f),
                    cornerRadius = CornerRadius(pageWidth * .05f),
                )
                repeat(2) { index ->
                    drawRoundRect(
                        color = detail.copy(alpha = detail.alpha * .68f),
                        topLeft = Offset(left, front.y + pageHeight * (.58f + index * .13f)),
                        size = Size(contentWidth * if (index == 0) .82f else .55f, lineHeight),
                        cornerRadius = CornerRadius(lineHeight / 2f),
                    )
                }
            }
        }
    }
}

/** doc / page 的轻量文本封面：一页纸 + 真实摘要文字，不挂 WebView。 */
@Composable
private fun ArtifactTextCoverPreview(
    type: String,
    lines: List<String>,
    modifier: Modifier = Modifier,
) {
    if (lines.isEmpty()) {
        ArtifactCoverPlaceholder(type, modifier)
        return
    }
    Box(modifier.padding(10.dp)) {
        Column(
            Modifier
                .fillMaxSize()
                .clip(RoundedCornerShape(8.dp))
                .background(V2Colors.surface.copy(alpha = .92f))
                .border(1.dp, V2Colors.lineSoft, RoundedCornerShape(8.dp))
                .padding(horizontal = 9.dp, vertical = 7.dp),
        ) {
            if (type == "page") {
                Row(
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(3.dp),
                ) {
                    repeat(3) {
                        Box(
                            Modifier
                                .size(3.dp)
                                .clip(CircleShape)
                                .background(V2Colors.ink(.20f)),
                        )
                    }
                    Spacer(Modifier.weight(1f))
                    Box(
                        Modifier
                            .fillMaxWidth(.42f)
                            .height(4.dp)
                            .clip(RoundedCornerShape(2.dp))
                            .background(V2Colors.ink(.06f)),
                    )
                }
                Spacer(Modifier.height(5.dp))
            }
            Text(
                text = lines.joinToString("\n"),
                color = V2Colors.ink(.72f),
                fontSize = 9.sp,
                lineHeight = 12.sp,
                maxLines = if (type == "page") 5 else 6,
                overflow = TextOverflow.Clip,
            )
        }
    }
}

@Composable
private fun ArtifactCoverTypeBadge(type: String, modifier: Modifier = Modifier) {
    Box(
        modifier
            .size(22.dp)
            .clip(CircleShape)
            .background(V2Colors.surface.copy(alpha = .82f)),
        contentAlignment = Alignment.Center,
    ) {
        Icon(
            artifactTypeIcon(type),
            contentDescription = null,
            tint = V2Colors.ink(.62f),
            modifier = Modifier.size(13.dp),
        )
    }
}

@Composable
private fun ArtifactEmpty(text: String) {
    Box(Modifier.fillMaxSize().padding(32.dp), contentAlignment = Alignment.Center) {
        Text(text, style = FluxTheme.type.body, color = FluxTheme.colors.secondary)
    }
}

@Composable
private fun DesignStudioEntry(onClick: () -> Unit) {
    Row(
        Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(16.dp))
            .background(V2Colors.surface)
            .border(1.dp, V2Colors.lineSoft, RoundedCornerShape(16.dp))
            .clickable(onClick = onClick)
            .padding(horizontal = 14.dp, vertical = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(Icons.Outlined.DesignServices, null, tint = V2Colors.ink(.62f), modifier = Modifier.size(18.dp))
        Spacer(Modifier.width(12.dp))
        Column(Modifier.weight(1f)) {
            Label("设计工作室", 12.5f, V2Colors.ink(.88f), FontWeight.Medium)
            Spacer(Modifier.height(2.dp))
            Label("新建、导入、导出与 AI 改稿", 9.5f, V2Colors.ink(.38f), maxLines = 1)
        }
        Icon(Icons.Outlined.Add, null, tint = V2Colors.ink(.32f), modifier = Modifier.size(16.dp))
    }
}

@Composable
private fun ArtifactCreateSheet(
    creating: Boolean,
    error: String?,
    onDismiss: () -> Unit,
    onCreate: (String, String) -> Unit,
    onOpenDesignStudio: () -> Unit,
) {
    var type by remember { mutableStateOf("page") }
    var title by remember { mutableStateOf("") }
    SheetFrame(onDismiss = onDismiss, maxHeightFraction = .58f) {
        SheetHeader(
            "新建创作",
            "按分区选择产物类型：交互页面放可运行网页 / 3D；设计稿走设计工作室；文档放 Markdown。",
            onClose = onDismiss,
        )
        Column(Modifier.padding(horizontal = 20.dp).imePadding()) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                ArtifactTypeOption(
                    "交互页面", Icons.Outlined.Language, type == "page", Modifier.weight(1f),
                ) { type = "page" }
                ArtifactTypeOption(
                    "文档", Icons.Outlined.Description, type == "doc", Modifier.weight(1f),
                ) { type = "doc" }
            }
            Spacer(Modifier.height(6.dp))
            Label(
                if (type == "page") {
                    "交互页面区：适合可运行 HTML、3D / WebGL / Canvas、交互演示与生成式组件。"
                } else {
                    "文档区：适合 Markdown 方案、技术报告、规格说明与复盘笔记。"
                },
                10f,
                V2Colors.ink(.45f),
            )
            Spacer(Modifier.height(14.dp))
            FluxTextField(
                value = title,
                onValueChange = { if (it.length <= 60) title = it },
                label = "标题",
                placeholder = "输入作品标题",
                enabled = !creating,
            )
            if (error != null) FluxNote(FluxChipTone.Error, "创建失败", error, Modifier.padding(top = 8.dp))
            FluxTextButton("前往设计工作室（新建静态设计稿 / 画布）", onOpenDesignStudio, enabled = !creating)
            Spacer(Modifier.height(16.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                GhostButton("取消", onDismiss, Modifier.weight(1f))
                Box(Modifier.weight(1f)) {
                    AccentButton(
                        text = if (creating) "正在创建…" else "创建",
                        enabled = !creating && title.isNotBlank(),
                        onClick = { onCreate(type, title.trim()) },
                    )
                }
            }
            Spacer(Modifier.height(22.dp))
        }
    }
}

@Composable
private fun ArtifactTypeOption(
    text: String,
    icon: ImageVector,
    active: Boolean,
    modifier: Modifier = Modifier,
    onClick: () -> Unit,
) {
    val shape = RoundedCornerShape(12.dp)
    Row(
        modifier
            .clip(shape)
            .background(if (active) V2Colors.ink(.07f) else V2Colors.ink(.03f))
            .border(1.dp, if (active) V2Colors.ink(.22f) else Color.Transparent, shape)
            .clickable(onClick = onClick)
            .padding(horizontal = 12.dp, vertical = 11.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(icon, null, tint = V2Colors.ink(if (active) .82f else .48f), modifier = Modifier.size(16.dp))
        Spacer(Modifier.width(8.dp))
        Label(text, 12f, V2Colors.ink(if (active) .88f else .56f), FontWeight.Medium)
    }
}

/**
 * 产物详情：页面用 WebView 预览 HTML，文档用简易 Markdown 渲染，源码模式可直接改。
 *
 * 设计稿不会进这里——点设计卡直接进原生画布。
 */
@SuppressLint("SetJavaScriptEnabled")
@Composable
fun ArtifactDetailScreen(
    artifactId: String,
    state: ArtifactsState,
    extraTop: Dp,
    showBack: Boolean,
    onBack: () -> Unit,
    onSave: (String, String) -> Unit,
    onDelete: (String) -> Unit,
    onOpenSourceTask: (String) -> Unit = {},
    onDismissMessages: () -> Unit,
) {
    val artifact = state.detail?.takeIf { it.id == artifactId }
    var title by remember(artifactId) { mutableStateOf("") }
    var content by remember(artifactId) { mutableStateOf("") }
    var editing by remember(artifactId) { mutableStateOf(false) }
    var deleteOpen by remember(artifactId) { mutableStateOf(false) }
    val context = LocalContext.current

    // 只按产物 id 初始化本地草稿：保存冲突后刷新版本号不能把用户正在改的内容冲掉。
    LaunchedEffect(artifact?.id) {
        val loaded = artifact ?: return@LaunchedEffect
        title = loaded.title
        content = loaded.content.orEmpty()
    }

    var confirmDiscard by remember(artifactId) { mutableStateOf(false) }
    var confirmReplace by remember(artifactId) { mutableStateOf(false) }
    val dirty = artifact != null && (title != artifact.title || content != artifact.content.orEmpty())
    fun goBack() { if (dirty || state.saving) confirmDiscard = true else onBack() }
    fun saveDraft() {
        if (!state.saving) {
            if (state.conflictVersion != null && dirty) confirmReplace = true else onSave(title, content)
        }
    }
    androidx.activity.compose.BackHandler(enabled = dirty || state.saving) { goBack() }
    if (confirmDiscard || confirmReplace) {
        val replace = confirmReplace
        fun dismiss() { confirmDiscard = false; confirmReplace = false }
        androidx.compose.material3.AlertDialog(
            onDismissRequest = { dismiss() },
            title = { Text(if (replace) "服务器已有更新" else "尚未保存") },
            text = { Text(if (replace) "当前草稿与 v${state.conflictVersion} 不同。覆盖会替换服务器的标题和正文，使用新版会放弃当前草稿。" else "离开会丢失尚未保存的修改。") },
            confirmButton = {
                androidx.compose.material3.TextButton(enabled = !state.saving, onClick = {
                    dismiss()
                    if (replace) onSave(title, content) else onBack()
                }) { Text(if (replace) "用草稿覆盖" else "放弃修改") }
            },
            dismissButton = {
                Row {
                    if (replace && artifact != null) androidx.compose.material3.TextButton(onClick = {
                        title = artifact.title
                        content = artifact.content.orEmpty()
                        onDismissMessages()
                        dismiss()
                    }) { Text("使用新版") }
                    androidx.compose.material3.TextButton(onClick = { dismiss() }) { Text("继续编辑") }
                }
            },
        )
    }

    fun shareArtifact() {
        val current = artifact ?: return
        val doc = current.type == "doc"
        val intent = Intent(Intent.ACTION_SEND).apply {
            type = if (doc) "text/markdown" else "text/html"
            putExtra(Intent.EXTRA_SUBJECT, title.ifBlank { current.title })
            putExtra(Intent.EXTRA_TEXT, content)
        }
        context.startActivity(
            Intent.createChooser(intent, if (doc) "导出 Markdown" else "导出 HTML"),
        )
    }

    Box(Modifier.fillMaxSize()) {
        Column(Modifier.fillMaxSize()) {
            V2PageTitle(
                title = artifact?.title?.ifBlank { "未命名创作" } ?: "产物详情",
                modifier = Modifier.padding(top = extraTop),
                subtitle = artifact?.let {
                    if (it.summary.isBlank() && it.description.isNotBlank()) {
                        it.description
                    } else {
                        "${artifactTypeLabel(it.type)} · v${it.version}"
                    }
                } ?: "正在读取…",
                trailing = {
                    if (showBack) {
                        RoundIconButton(
                            Icons.Outlined.ArrowBack,
                            { goBack() },
                            size = 34.dp,
                            iconSize = 16.dp,
                            contentDescription = "返回",
                        )
                        Spacer(Modifier.width(8.dp))
                    }
                    if (artifact != null) {
                        RoundIconButton(
                            Icons.Outlined.Share,
                            onClick = { shareArtifact() },
                            size = 34.dp,
                            iconSize = 16.dp,
                            contentDescription = if (artifact.type == "doc") {
                                "导出 Markdown"
                            } else {
                                "导出 HTML"
                            },
                        )
                        Spacer(Modifier.width(8.dp))
                        RoundIconButton(
                            Icons.Outlined.Delete,
                            onClick = { deleteOpen = true },
                            size = 34.dp,
                            iconSize = 16.dp,
                            contentDescription = "删除",
                        )
                        Spacer(Modifier.width(8.dp))
                        RoundIconButton(
                            Icons.Outlined.Save,
                            onClick = { saveDraft() },
                            size = 34.dp,
                            iconSize = 16.dp,
                            contentDescription = if (state.saving) "正在保存" else "保存",
                        )
                    }
                },
            )

            ArtifactFlash(state.error ?: state.notice, state.error != null, onDismissMessages)

            when {
                artifact == null && state.detailLoading ->
                    ArtifactEmpty("正在读取创作…")
                artifact == null -> ArtifactEmpty("创作不存在或已被删除")
                else -> Column(Modifier.fillMaxSize().padding(horizontal = 16.dp)) {
                    ArtifactModeSwitch(
                        typeLabel = (if (artifact.type == "doc") "文档 · ${content.length} 字符" else "页面 · v${artifact.version}") + if (dirty) " · 未保存" else "",
                        editing = editing,
                        onToggle = { editing = !editing },
                    )
                    if (state.error != null) {
                        // 保存失败 / 版本冲突后保留本地草稿，给一个明确的“再试一次”入口。
                        Spacer(Modifier.height(8.dp))
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Label("这次修改还没有保存", 10.5f, V2Colors.rose, FontWeight.Medium)
                            Spacer(Modifier.weight(1f))
                            GhostButton(
                                if (state.saving) "正在重试…" else "重试保存",
                                onClick = { saveDraft() },
                            )
                        }
                    }
                    artifact.sourceTaskId?.let { taskId ->
                        Spacer(Modifier.height(8.dp))
                        SourceConversationRow(
                            taskId = taskId,
                            onOpen = { onOpenSourceTask(taskId) },
                        )
                    }
                    Spacer(Modifier.height(10.dp))
                    if (editing) {
                        ArtifactEditor(
                            title = title,
                            content = content,
                            onTitleChange = { title = it.take(60) },
                            onContentChange = { content = it },
                            modifier = Modifier.weight(1f).imePadding(),
                        )
                    } else if (artifact.type == "page") {
                        ArtifactHtmlPreview(
                            html = content,
                            versionKey = "${artifact.id}:${artifact.version}",
                            modifier = Modifier.weight(1f),
                        )
                    } else {
                        ArtifactDocPreview(content, Modifier.weight(1f))
                    }
                    Spacer(Modifier.height(14.dp))
                }
            }
        }

        if (deleteOpen && artifact != null) {
            SheetFrame(onDismiss = { deleteOpen = false }, maxHeightFraction = .44f) {
                SheetHeader(
                    "删除「${artifact.title}」？",
                    "删除后无法恢复，设计稿的删除仍在设计工作室里。",
                    onClose = { deleteOpen = false },
                )
                Column(Modifier.padding(horizontal = 20.dp)) {
                    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        GhostButton("取消", { deleteOpen = false }, Modifier.weight(1f))
                        Box(Modifier.weight(1f)) {
                            AccentButton(
                                text = "删除",
                                enabled = state.deletingId == null,
                                onClick = {
                                    deleteOpen = false
                                    onDelete(artifact.id)
                                },
                            )
                        }
                    }
                    Spacer(Modifier.height(22.dp))
                }
            }
        }
    }
}

@Composable
private fun ArtifactModeSwitch(typeLabel: String, editing: Boolean, onToggle: () -> Unit) {
    Row(
        Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(12.dp))
            .background(V2Colors.ink(.04f))
            .padding(4.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Label(typeLabel, 10f, V2Colors.ink(.36f), modifier = Modifier.padding(horizontal = 8.dp))
        Spacer(Modifier.weight(1f))
        ArtifactModeButton("预览", !editing) { if (editing) onToggle() }
        Spacer(Modifier.width(4.dp))
        ArtifactModeButton("源码", editing) { if (!editing) onToggle() }
    }
}

@Composable
private fun ArtifactModeButton(text: String, active: Boolean, onClick: () -> Unit) {
    Box(
        Modifier
            .clip(RoundedCornerShape(9.dp))
            .background(if (active) V2Colors.surface else Color.Transparent)
            .clickable(onClick = onClick)
            .padding(horizontal = 12.dp, vertical = 6.dp),
    ) {
        Label(
            text,
            10.5f,
            if (active) V2Colors.ink(.88f) else V2Colors.ink(.44f),
            if (active) FontWeight.SemiBold else FontWeight.Medium,
        )
    }
}

@Composable
private fun ArtifactHtmlPreview(html: String, versionKey: String, modifier: Modifier = Modifier) {
    var attempt by remember(versionKey) { mutableStateOf(0) }
    var problem by remember(versionKey) { mutableStateOf<String?>(null) }
    Box(
        modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(16.dp))
            .background(V2Colors.surface)
            .border(1.dp, V2Colors.lineSoft, RoundedCornerShape(16.dp)),
    ) {
        AndroidView(
            modifier = Modifier.fillMaxSize(),
            factory = { context ->
                WebView(context).apply {
                    layoutParams = ViewGroup.LayoutParams(
                        ViewGroup.LayoutParams.MATCH_PARENT,
                        ViewGroup.LayoutParams.MATCH_PARENT,
                    )
                    settings.apply {
                        javaScriptEnabled = true
                        domStorageEnabled = true
                        loadWithOverviewMode = true
                        useWideViewPort = true
                        setSupportZoom(true)
                        builtInZoomControls = true
                        displayZoomControls = false
                        mediaPlaybackRequiresUserGesture = false
                        javaScriptCanOpenWindowsAutomatically = false
                        mixedContentMode = WebSettings.MIXED_CONTENT_COMPATIBILITY_MODE
                        allowFileAccess = false
                        allowContentAccess = false
                    }
                    webChromeClient = object : android.webkit.WebChromeClient() {
                        override fun onConsoleMessage(message: android.webkit.ConsoleMessage): Boolean {
                            if (message.messageLevel() == android.webkit.ConsoleMessage.MessageLevel.ERROR && problem == null) {
                                problem = "第 ${message.lineNumber()} 行 · ${message.message().take(180)}"
                            }
                            return true
                        }
                    }
                    // 成品预览是同机离线渲染：使用独立的 flux-artifact.local origin，
                    // 且不带第三方 cookie，避免读到内置浏览器里的站点登录态。
                    runCatching {
                        CookieManager.getInstance().setAcceptThirdPartyCookies(this, false)
                    }
                }
            },
            update = { web ->
                if (web.tag != (versionKey to attempt)) {
                    web.tag = versionKey to attempt
                    web.loadDataWithBaseURL(
                        "https://flux-artifact.local/",
                        html.ifBlank { "<html><body></body></html>" },
                        "text/html",
                        "utf-8",
                        null,
                    )
                }
            },
        )
        problem?.let { detail ->
            Column(Modifier.align(Alignment.BottomCenter).fillMaxWidth().background(V2Colors.surface).padding(12.dp)) {
                Text(detail, color = V2Colors.rose, maxLines = 4)
                Row {
                    GhostButton("重新运行", onClick = { problem = null; attempt++ })
                    GhostButton("收起", onClick = { problem = null })
                }
            }
        }
    }
}

/**
 * 文档预览：覆盖标题、有序 / 无序列表、代码块、引用、链接与粗体 / 斜体。
 *
 * 不引入第三方 Markdown 渲染器；解析器只做常用语法的只读展示，源码模式仍可编辑。
 */
@Composable
private fun ArtifactDocPreview(content: String, modifier: Modifier = Modifier) {
    Column(
        modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(16.dp))
            .background(V2Colors.surface)
            .border(1.dp, V2Colors.lineSoft, RoundedCornerShape(16.dp))
            .verticalScroll(rememberScrollState())
            .padding(horizontal = 16.dp, vertical = 14.dp),
    ) {
        val lines = content.split('\n')
        var index = 0
        while (index < lines.size) {
            val raw = lines[index].trimEnd()
            val trimmed = raw.trimStart()
            if (trimmed.startsWith("```")) {
                val code = mutableListOf<String>()
                index += 1
                while (index < lines.size && !lines[index].trimStart().startsWith("```")) {
                    code.add(lines[index])
                    index += 1
                }
                if (index < lines.size) index += 1 // 跳过收尾的 ```
                CodeBlock(code.joinToString("\n"))
                continue
            }
            when {
                raw.isBlank() -> Spacer(Modifier.height(8.dp))
                Regex("^#{1,6}\\s+").containsMatchIn(trimmed) -> {
                    val level = trimmed.takeWhile { it == '#' }.length
                    val size = when (level) {
                        1 -> 19f
                        2 -> 16f
                        3 -> 14f
                        4 -> 13f
                        else -> 12f
                    }
                    MarkdownInlineText(
                        text = trimmed.drop(level).trimStart(),
                        size = size,
                        color = V2Colors.ink(.95f),
                        weight = if (level <= 2) FontWeight.Bold else FontWeight.SemiBold,
                    )
                    Spacer(Modifier.height(5.dp))
                }
                trimmed.take(6).lowercase() in listOf("- [ ] ", "- [x] ", "* [ ] ", "* [x] ") -> {
                    MarkdownListRow(if (trimmed[3] == ' ') "☐" else "☑", trimmed.drop(6))
                }
                Regex("^[-*+]\\s+").containsMatchIn(trimmed) -> {
                    MarkdownListRow(
                        marker = "•",
                        text = trimmed.drop(2),
                    )
                }
                Regex("^\\d+[.)]\\s+").containsMatchIn(trimmed) -> {
                    val marker = trimmed.substringBefore(' ').trimEnd('.', ')')
                    MarkdownListRow(marker = "$marker.", text = trimmed.substringAfter(' ').trimStart())
                }
                trimmed.startsWith("> ") || trimmed == ">" -> {
                    Row(Modifier.fillMaxWidth()) {
                        Box(
                            Modifier
                                .width(2.dp)
                                .heightIn(min = 18.dp)
                                .background(V2Colors.ink(.18f)),
                        )
                        Spacer(Modifier.width(10.dp))
                        MarkdownInlineText(
                            text = trimmed.removePrefix(">").trimStart(),
                            size = 12.5f,
                            color = V2Colors.ink(.55f),
                            modifier = Modifier.weight(1f),
                        )
                    }
                    Spacer(Modifier.height(4.dp))
                }
                Regex("^-{3,}$").matches(trimmed) -> {
                    Box(
                        Modifier
                            .fillMaxWidth()
                            .padding(vertical = 8.dp)
                            .height(1.dp)
                            .background(V2Colors.ink(.08f)),
                    )
                }
                else -> {
                    MarkdownInlineText(raw, 12.5f, V2Colors.ink(.78f))
                    Spacer(Modifier.height(3.dp))
                }
            }
            index += 1
        }
        if (content.isBlank()) {
            Label("还没有内容，切到「源码」写点什么。", 12f, V2Colors.ink(.35f))
        }
    }
}

@Composable
private fun MarkdownListRow(marker: String, text: String) {
    Row(Modifier.fillMaxWidth().padding(vertical = 1.dp)) {
        Label(marker, 12f, V2Colors.ink(.5f), modifier = Modifier.width(20.dp))
        MarkdownInlineText(text, 12.5f, V2Colors.ink(.78f), modifier = Modifier.weight(1f))
    }
}

@Composable
private fun CodeBlock(code: String) {
    Box(
        Modifier
            .fillMaxWidth()
            .padding(vertical = 4.dp)
            .clip(RoundedCornerShape(10.dp))
            .background(V2Colors.ink(.05f))
            .border(1.dp, V2Colors.ink(.06f), RoundedCornerShape(10.dp))
            .padding(horizontal = 12.dp, vertical = 10.dp),
    ) {
        Label(code.ifBlank { " " }, 11f, V2Colors.ink(.82f), mono = true)
    }
}

@Composable
private fun MarkdownInlineText(
    text: String,
    size: Float,
    color: Color,
    weight: FontWeight = FontWeight.Normal,
    modifier: Modifier = Modifier,
) {
    Text(
        text = inlineMarkdown(text),
        modifier = modifier,
        color = color,
        fontSize = size.sp,
        fontWeight = weight,
        lineHeight = (size * 1.55f).sp,
    )
}

/**
 * 行内 Markdown：`**粗体**`、`*斜体*`、`_斜体_`、`` `代码` ``、`[文字](链接)`。
 *
 * 链接以「文字 (URL)」展示，保证在不能跳转的预览里也能读到地址。
 */
internal fun inlineMarkdown(text: String): AnnotatedString = buildAnnotatedString {
    val pattern = Regex(
        """\*\*(.+?)\*\*|(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)|(?<![\w])_(.+?)_(?![\w])|`(.+?)`|\[([^\]]+)\]\(([^)]+)\)""",
    )
    var last = 0
    for (match in pattern.findAll(text)) {
        if (match.range.first > last) append(text.substring(last, match.range.first))
        val values = match.groupValues
        when {
            values[1].isNotEmpty() ->
                withStyle(SpanStyle(fontWeight = FontWeight.Bold)) { append(values[1]) }
            values[2].isNotEmpty() ->
                withStyle(SpanStyle(fontStyle = FontStyle.Italic)) { append(values[2]) }
            values[3].isNotEmpty() ->
                withStyle(SpanStyle(fontStyle = FontStyle.Italic)) { append(values[3]) }
            values[4].isNotEmpty() ->
                withStyle(
                    SpanStyle(
                        fontFamily = FontFamily.Monospace,
                        background = V2Colors.ink(.06f),
                    ),
                ) { append(values[4]) }
            values[5].isNotEmpty() -> {
                withStyle(
                    SpanStyle(
                        textDecoration = TextDecoration.Underline,
                        fontWeight = FontWeight.Medium,
                    ),
                ) { append(values[5]) }
                withStyle(SpanStyle(color = V2Colors.ink(.42f))) {
                    append(" (${values[6]})")
                }
            }
            else -> append(match.value)
        }
        last = match.range.last + 1
    }
    if (last < text.length) append(text.substring(last))
}

@Composable
private fun SourceConversationRow(taskId: String, onOpen: () -> Unit) {
    Row(
        Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(12.dp))
            .background(V2Colors.ink(.04f))
            .border(1.dp, V2Colors.ink(.06f), RoundedCornerShape(12.dp))
            .clickable(onClick = onOpen)
            .padding(horizontal = 12.dp, vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(
            Icons.Outlined.Chat,
            contentDescription = null,
            tint = V2Colors.ink(.55f),
            modifier = Modifier.size(16.dp),
        )
        Spacer(Modifier.width(10.dp))
        Column(Modifier.weight(1f)) {
            Label("打开来源对话", 12f, V2Colors.ink(.82f), FontWeight.Medium)
            Spacer(Modifier.height(2.dp))
            Label("这段产物由对话发布 · ${taskId.take(8)}", 9.5f, V2Colors.ink(.38f), maxLines = 1)
        }
        Icon(
            Icons.Outlined.KeyboardArrowRight,
            contentDescription = null,
            tint = V2Colors.ink(.32f),
            modifier = Modifier.size(16.dp),
        )
    }
}

@Composable
private fun ArtifactEditor(
    title: String,
    content: String,
    onTitleChange: (String) -> Unit,
    onContentChange: (String) -> Unit,
    modifier: Modifier = Modifier,
) {
    Column(modifier.fillMaxWidth()) {
        Box(
            Modifier
                .fillMaxWidth()
                .clip(RoundedCornerShape(12.dp))
                .background(V2Colors.ink(.045f))
                .padding(horizontal = 12.dp, vertical = 11.dp),
        ) {
            BasicTextField(
                value = title,
                onValueChange = onTitleChange,
                singleLine = true,
                textStyle = TextStyle(color = V2Colors.ink(.92f), fontSize = 13.sp),
                cursorBrush = SolidColor(V2Colors.ink(.72f)),
                modifier = Modifier.fillMaxWidth(),
                decorationBox = { inner ->
                    if (title.isEmpty()) Label("标题", 12.5f, V2Colors.ink(.28f))
                    inner()
                },
            )
        }
        Spacer(Modifier.height(10.dp))
        Box(
            Modifier
                .fillMaxWidth()
                .weight(1f)
                .clip(RoundedCornerShape(16.dp))
                .background(V2Colors.surface)
                .border(1.dp, V2Colors.lineSoft, RoundedCornerShape(16.dp))
                .padding(12.dp),
        ) {
            BasicTextField(
                value = content,
                onValueChange = onContentChange,
                textStyle = TextStyle(
                    color = V2Colors.ink(.80f),
                    fontSize = 11.5.sp,
                    fontFamily = FontFamily.Monospace,
                    lineHeight = 17.sp,
                ),
                cursorBrush = SolidColor(V2Colors.ink(.72f)),
                modifier = Modifier.fillMaxSize(),
                decorationBox = { inner ->
                    if (content.isEmpty()) {
                        Label("在这里粘贴 HTML 或 Markdown", 11.5f, V2Colors.ink(.28f), mono = true)
                    }
                    inner()
                },
            )
        }
    }
}

/** 页面提示条：错误红、提示绿，与全局 flash 的语义一致。 */
@Composable
private fun ArtifactFlash(message: String?, isError: Boolean, onDismiss: () -> Unit) {
    if (message.isNullOrBlank()) return
    Box(
        Modifier
            .fillMaxWidth()
            .padding(horizontal = 16.dp, vertical = 4.dp)
            .clip(RoundedCornerShape(10.dp))
            .background((if (isError) V2Colors.rose else V2Colors.emerald).copy(alpha = .10f))
            .clickable(onClick = onDismiss)
            .padding(horizontal = 12.dp, vertical = 8.dp),
    ) {
        Label(
            message,
            10.5f,
            if (isError) V2Colors.rose else V2Colors.emerald700,
            FontWeight.Medium,
            maxLines = 2,
        )
    }
}

@Composable
private fun AccentButton(text: String, enabled: Boolean, onClick: () -> Unit) {
    Box(
        Modifier
            .fillMaxWidth()
            .height(44.dp)
            .clip(RoundedCornerShape(12.dp))
            .background(if (enabled) V2Colors.accent else V2Colors.ink(.12f))
            .clickable(enabled = enabled, onClick = onClick),
        contentAlignment = Alignment.Center,
    ) {
        Label(
            text,
            12.5f,
            if (enabled) V2Colors.actionInk else V2Colors.ink(.38f),
            FontWeight.SemiBold,
        )
    }
}

@Composable
internal fun CreationSearch(query: String, change: (String) -> Unit) {
    androidx.compose.material3.OutlinedTextField(
        value = query,
        onValueChange = change,
        singleLine = true,
        modifier = Modifier.fillMaxWidth(),
        shape = RoundedCornerShape(16.dp),
        placeholder = { Text("搜索标题、摘要或标签", color = V2Colors.ink(.48f)) },
        trailingIcon = {
            if (query.isNotEmpty()) androidx.compose.material3.TextButton(onClick = { change("") }) { Text("清空") }
        },
    )
}
