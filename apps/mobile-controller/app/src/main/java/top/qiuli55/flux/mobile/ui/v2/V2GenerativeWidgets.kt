package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.AutoAwesome
import androidx.compose.material.icons.outlined.CheckBox
import androidx.compose.material.icons.outlined.CheckBoxOutlineBlank
import androidx.compose.material3.Icon
import androidx.compose.runtime.Composable
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlin.math.abs
import kotlin.math.roundToInt

/**
 * 原生生成式 UI 组件模型与卡片渲染（Android 端与 Web / 桌面端对齐）：
 * 支持指标卡（metrics）、柱状对比图（bar_chart）、数据表格（table）、
 * 可勾选清单（checklist）与规格确认网格（kv_grid）。
 */
data class V2MetricItem(
    val label: String,
    val value: String,
    val delta: String = "",
    val trend: String = "flat",
)

data class V2BarItem(
    val label: String,
    val value: Double,
    val unit: String = "",
)

data class V2ChecklistStep(
    val text: String,
    val done: Boolean = false,
)

data class V2KvEntry(
    val label: String,
    val value: String,
)

data class V2GenerativeWidgetCard(
    val widgetType: String,
    val title: String,
    val metrics: List<V2MetricItem> = emptyList(),
    val bars: List<V2BarItem> = emptyList(),
    val columns: List<String> = emptyList(),
    val rows: List<List<String>> = emptyList(),
    val steps: List<V2ChecklistStep> = emptyList(),
    val files: List<String> = emptyList(),
    val kvItems: List<V2KvEntry> = emptyList(),
)

private fun JsonObject.str(key: String): String =
    (get(key) as? JsonPrimitive)?.contentOrNull?.trim().orEmpty()

/** 解析对话中的 `widget_card` / `generative_card` 载荷。 */
internal fun parseGenerativeWidgetCard(payload: JsonElement?): V2GenerativeWidgetCard? {
    val obj = payload as? JsonObject ?: return null
    val widgetType = obj.str("widget_type")
        .ifBlank { obj.str("widgetType") }
        .ifBlank { obj.str("component") }
    if (widgetType.isBlank()) return null
    val title = obj.str("title").ifBlank { "生成式组件" }

    return when (widgetType) {
        "metrics" -> {
            val arr = obj["items"] as? JsonArray ?: return null
            val items = arr.mapNotNull { el ->
                val o = el as? JsonObject ?: return@mapNotNull null
                val label = o.str("label")
                val value = o.str("value")
                if (label.isBlank() || value.isBlank()) null
                else V2MetricItem(
                    label = label,
                    value = value,
                    delta = o.str("delta"),
                    trend = o.str("trend").ifBlank { "flat" },
                )
            }
            if (items.isEmpty()) null else V2GenerativeWidgetCard("metrics", title, metrics = items)
        }
        "bar_chart" -> {
            val arr = obj["items"] as? JsonArray ?: return null
            val items = arr.mapNotNull { el ->
                val o = el as? JsonObject ?: return@mapNotNull null
                val label = o.str("label")
                val value = (o["value"] as? JsonPrimitive)?.doubleOrNull ?: return@mapNotNull null
                if (label.isBlank()) null
                else V2BarItem(label = label, value = value, unit = o.str("unit"))
            }
            if (items.isEmpty()) null else V2GenerativeWidgetCard("bar_chart", title, bars = items)
        }
        "table" -> {
            val cols = (obj["columns"] as? JsonArray)?.mapNotNull {
                (it as? JsonPrimitive)?.contentOrNull?.trim()?.takeIf(String::isNotBlank)
            }.orEmpty()
            if (cols.isEmpty()) return null
            val rows = (obj["rows"] as? JsonArray)?.mapNotNull { rowEl ->
                val rowArr = rowEl as? JsonArray ?: return@mapNotNull null
                rowArr.map { cell -> (cell as? JsonPrimitive)?.contentOrNull.orEmpty() }
            }.orEmpty()
            V2GenerativeWidgetCard("table", title, columns = cols, rows = rows)
        }
        "checklist" -> {
            val steps = (obj["steps"] as? JsonArray)?.mapNotNull { el ->
                when (el) {
                    is JsonPrimitive -> el.contentOrNull?.trim()?.takeIf(String::isNotBlank)
                        ?.let { V2ChecklistStep(it) }
                    is JsonObject -> {
                        val txt = el.str("text").ifBlank { el.str("title") }
                        val done = (el["done"] as? JsonPrimitive)?.booleanOrNull ?: false
                        if (txt.isBlank()) null else V2ChecklistStep(txt, done)
                    }
                    else -> null
                }
            }.orEmpty()
            if (steps.isEmpty()) return null
            val files = (obj["files"] as? JsonArray)?.mapNotNull {
                (it as? JsonPrimitive)?.contentOrNull?.trim()?.takeIf(String::isNotBlank)
            }.orEmpty()
            V2GenerativeWidgetCard("checklist", title, steps = steps, files = files)
        }
        "kv_grid" -> {
            val items = (obj["items"] as? JsonArray)?.mapNotNull { el ->
                val o = el as? JsonObject ?: return@mapNotNull null
                val label = o.str("label").ifBlank { o.str("key") }
                val value = o.str("value")
                if (label.isBlank() || value.isBlank()) null else V2KvEntry(label, value)
            }.orEmpty()
            if (items.isEmpty()) null else V2GenerativeWidgetCard("kv_grid", title, kvItems = items)
        }
        else -> null
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun GenerativeWidgetCardMessage(card: V2GenerativeWidgetCard, time: String) {
    Column(
        Modifier
            .fillMaxWidth()
            .clip(RoundedCornerShape(18.dp))
            .background(V2Colors.surface(.85f))
            .border(1.dp, V2Colors.ink(.08f), RoundedCornerShape(18.dp))
            .padding(14.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(
                Modifier
                    .size(30.dp)
                    .clip(RoundedCornerShape(10.dp))
                    .background(V2Colors.accent.copy(alpha = .12f)),
                contentAlignment = Alignment.Center,
            ) {
                Icon(
                    Icons.Outlined.AutoAwesome,
                    contentDescription = null,
                    tint = V2Colors.accent,
                    modifier = Modifier.size(16.dp),
                )
            }
            Spacer(Modifier.width(10.dp))
            Column(Modifier.weight(1f)) {
                Label(card.title, 13f, V2Colors.ink(.92f), FontWeight.SemiBold, maxLines = 1)
                Label("生成式组件", 9.5f, V2Colors.ink(.42f))
            }
            if (time.isNotBlank()) {
                Label(time, 8.5f, V2Colors.ink(.28f), mono = true)
            }
        }
        Spacer(Modifier.height(12.dp))

        when (card.widgetType) {
            "metrics" -> {
                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    card.metrics.forEach { item ->
                        Column(
                            Modifier
                                .clip(RoundedCornerShape(12.dp))
                                .background(V2Colors.ink(.035f))
                                .border(1.dp, V2Colors.ink(.06f), RoundedCornerShape(12.dp))
                                .padding(horizontal = 12.dp, vertical = 10.dp),
                        ) {
                            Label(item.label, 10f, V2Colors.ink(.48f))
                            Spacer(Modifier.height(3.dp))
                            Label(item.value, 16f, V2Colors.ink(.94f), FontWeight.Bold)
                            if (item.delta.isNotBlank()) {
                                Spacer(Modifier.height(2.dp))
                                val deltaColor = when (item.trend) {
                                    "up" -> V2Colors.emerald700
                                    "down" -> V2Colors.rose
                                    else -> V2Colors.ink(.50f)
                                }
                                Label(item.delta, 10f, deltaColor, FontWeight.Medium)
                            }
                        }
                    }
                }
            }
            "bar_chart" -> {
                val maxVal = (card.bars.maxOfOrNull { abs(it.value) } ?: 1.0).coerceAtLeast(1.0)
                Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                    card.bars.forEach { bar ->
                        val ratio = (abs(bar.value) / maxVal).toFloat().coerceIn(0.05f, 1f)
                        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                                Label(bar.label, 11.5f, V2Colors.ink(.76f), modifier = Modifier.weight(1f))
                                val formatted = if (bar.value % 1.0 == 0.0) {
                                    bar.value.toLong().toString()
                                } else {
                                    bar.value.toString()
                                }
                                Label(
                                    "$formatted${bar.unit}",
                                    11.5f,
                                    V2Colors.ink(.90f),
                                    FontWeight.SemiBold,
                                    mono = true,
                                )
                            }
                            Box(
                                Modifier
                                    .fillMaxWidth()
                                    .height(7.dp)
                                    .clip(RoundedCornerShape(999.dp))
                                    .background(V2Colors.ink(.07f)),
                            ) {
                                Box(
                                    Modifier
                                        .fillMaxWidth(ratio)
                                        .fillMaxHeight()
                                        .clip(RoundedCornerShape(999.dp))
                                        .background(V2Colors.accent),
                                )
                            }
                        }
                    }
                }
            }
            "table" -> {
                Column(
                    Modifier
                        .fillMaxWidth()
                        .horizontalScroll(rememberScrollState())
                        .clip(RoundedCornerShape(10.dp))
                        .border(1.dp, V2Colors.ink(.08f), RoundedCornerShape(10.dp)),
                ) {
                    Row(
                        Modifier
                            .background(V2Colors.ink(.05f))
                            .padding(horizontal = 10.dp, vertical = 7.dp),
                        horizontalArrangement = Arrangement.spacedBy(14.dp),
                    ) {
                        card.columns.forEach { col ->
                            Label(col, 11f, V2Colors.ink(.82f), FontWeight.SemiBold, modifier = Modifier.width(88.dp))
                        }
                    }
                    card.rows.forEach { row ->
                        Row(
                            Modifier
                                .border(0.5.dp, V2Colors.ink(.06f))
                                .padding(horizontal = 10.dp, vertical = 7.dp),
                            horizontalArrangement = Arrangement.spacedBy(14.dp),
                        ) {
                            card.columns.indices.forEach { idx ->
                                Label(
                                    row.getOrNull(idx).orEmpty().ifBlank { "—" },
                                    11f,
                                    V2Colors.ink(.72f),
                                    modifier = Modifier.width(88.dp),
                                )
                            }
                        }
                    }
                }
            }
            "checklist" -> {
                val checked = remember(card) {
                    mutableStateMapOf<Int, Boolean>().apply {
                        card.steps.forEachIndexed { idx, s -> this[idx] = s.done }
                    }
                }
                val doneCount = card.steps.indices.count { checked[it] == true }
                val pct = ((doneCount.toFloat() / card.steps.size.coerceAtLeast(1)) * 100f).roundToInt()
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        Label("进度 $doneCount/${card.steps.size}（$pct%）", 10.5f, V2Colors.ink(.56f))
                        Box(
                            Modifier
                                .weight(1f)
                                .height(6.dp)
                                .clip(RoundedCornerShape(999.dp))
                                .background(V2Colors.ink(.07f)),
                        ) {
                            Box(
                                Modifier
                                    .fillMaxWidth((doneCount.toFloat() / card.steps.size.coerceAtLeast(1)).coerceIn(0f, 1f))
                                    .fillMaxHeight()
                                    .clip(RoundedCornerShape(999.dp))
                                    .background(V2Colors.emerald700),
                            )
                        }
                    }
                    card.steps.forEachIndexed { idx, step ->
                        val isDone = checked[idx] == true
                        Row(
                            Modifier
                                .fillMaxWidth()
                                .clip(RoundedCornerShape(8.dp))
                                .clickable { checked[idx] = !isDone }
                                .padding(vertical = 3.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Icon(
                                if (isDone) Icons.Outlined.CheckBox else Icons.Outlined.CheckBoxOutlineBlank,
                                contentDescription = null,
                                tint = if (isDone) V2Colors.emerald700 else V2Colors.ink(.45f),
                                modifier = Modifier.size(16.dp),
                            )
                            Spacer(Modifier.width(8.dp))
                            Label(
                                "${idx + 1}. ${step.text}",
                                12f,
                                if (isDone) V2Colors.ink(.42f) else V2Colors.ink(.86f),
                            )
                        }
                    }
                    if (card.files.isNotEmpty()) {
                        FlowRow(
                            horizontalArrangement = Arrangement.spacedBy(6.dp),
                            verticalArrangement = Arrangement.spacedBy(6.dp),
                        ) {
                            card.files.forEach { file ->
                                Box(
                                    Modifier
                                        .clip(RoundedCornerShape(999.dp))
                                        .background(V2Colors.ink(.05f))
                                        .padding(horizontal = 8.dp, vertical = 3.dp),
                                ) {
                                    Label(file, 9.5f, V2Colors.ink(.58f), mono = true)
                                }
                            }
                        }
                    }
                }
            }
            "kv_grid" -> {
                FlowRow(
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                    verticalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    card.kvItems.forEach { entry ->
                        Column(
                            Modifier
                                .clip(RoundedCornerShape(10.dp))
                                .background(V2Colors.ink(.035f))
                                .border(1.dp, V2Colors.ink(.06f), RoundedCornerShape(10.dp))
                                .padding(horizontal = 10.dp, vertical = 8.dp),
                        ) {
                            Label(entry.label, 9.5f, V2Colors.ink(.46f))
                            Spacer(Modifier.height(2.dp))
                            Label(entry.value, 12f, V2Colors.ink(.88f), FontWeight.Medium)
                        }
                    }
                }
            }
        }
    }
}
