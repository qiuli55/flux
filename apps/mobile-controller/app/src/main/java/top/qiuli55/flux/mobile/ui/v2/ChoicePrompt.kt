package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.selection.selectableGroup
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.RadioButton
import androidx.compose.material3.RadioButtonDefaults
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import top.qiuli55.flux.mobile.data.Decision
import top.qiuli55.flux.mobile.data.Task

/** Only plain questions use this picker. Tool permissions keep their own single-use review. */
internal fun Task?.currentChoice(taskId: String): Decision? {
    val task = this ?: return null
    val request = task.pendingDecision ?: return null
    val id = request.id ?: return null
    if (!task.canAnswerDecision(taskId, id) || !request.kind.isNullOrBlank()) return null
    if (task.decisions.any { it.id == id && !it.kind.isNullOrBlank() }) return null
    // Match the server's parse_options contract. Never turn a malformed request into consent.
    if (request.question.isNullOrBlank() || request.options.size !in 2..6) return null
    val labels = request.options.map { it.label }
    if (labels.any { it.isBlank() || it.trim() != it } || labels.distinct().size != labels.size) return null
    // Older nodes sometimes omit kind from the task snapshot.
    if (labels.toSet() == setOf("允许", "拒绝") || "拒绝全部" in labels) return null
    return request
}

internal fun Task?.canSubmitChoice(taskId: String, reviewed: Decision, label: String?): Boolean =
    currentChoice(taskId) == reviewed &&
        (label == null || reviewed.options.count { it.label == label } == 1)

@Composable
internal fun ChoicePrompt(request: Decision, busy: Boolean, onOpen: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp)
            .clip(RoundedCornerShape(14.dp))
            .background(V2Colors.accent.copy(alpha = .08f))
            .clickable(enabled = !busy, role = Role.Button, onClick = onOpen)
            .heightIn(min = 48.dp).padding(horizontal = 14.dp, vertical = 8.dp),
        horizontalArrangement = Arrangement.spacedBy(10.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Label(request.question.orEmpty(), 13f, V2Colors.ink, FontWeight.Medium, Modifier.weight(1f), maxLines = 1)
        Label("查看方案", 12.5f, V2Colors.accent, FontWeight.SemiBold)
    }
}

/** Selecting a row is reversible. Only the separate confirmation button may submit. */
@Composable
internal fun ChoiceSheet(
    request: Decision,
    busy: Boolean,
    onDismiss: () -> Unit,
    onSubmit: (Decision, String?) -> Unit,
) {
    val question = request.question.orEmpty()
    var selected by remember(request) { mutableStateOf<Int?>(null) }
    var submitted by remember(request) { mutableStateOf(false) }
    val reject = selected == request.options.size
    SheetFrame(onDismiss = onDismiss, wrapContent = true) {
        SheetHeader(title = "选择方案", onClose = onDismiss)
        Column(
            Modifier.weight(1f, fill = false).fillMaxWidth().verticalScroll(rememberScrollState())
                .padding(horizontal = 18.dp, vertical = 6.dp).selectableGroup(),
            verticalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Label(question, 16f, V2Colors.ink, FontWeight.SemiBold)
            request.context?.takeIf(String::isNotBlank)?.let { Label(it, 13f, V2Colors.ink(.75f)) }
            request.recommendation?.takeIf(String::isNotBlank)?.let { Label("建议　$it", 12f, V2Colors.ink(.7f)) }
            request.options.forEachIndexed { index, option ->
                ChoiceRow(
                    label = option.label, description = option.description, impact = option.impact,
                    recommended = option.recommended, checked = selected == index, enabled = !busy,
                    onSelect = { selected = index },
                )
            }
            ChoiceRow(
                label = "拒绝全部", description = "请 Agent 重新提出方案。",
                checked = reject, enabled = !busy, onSelect = { selected = request.options.size },
            )
            Spacer(Modifier.height(2.dp))
        }
        Row(
            Modifier.fillMaxWidth().padding(horizontal = 18.dp, vertical = 12.dp),
            horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            GhostButton(text = "取消", onClick = onDismiss, modifier = Modifier.weight(.75f))
            PrimaryButton(
                text = if (reject) "确认拒绝" else "确认选择",
                enabled = !busy && !submitted && selected != null,
                modifier = Modifier.weight(1.25f),
                onClick = confirm@{
                    val index = selected ?: return@confirm
                    if (submitted || busy) return@confirm
                    val choice = if (index == request.options.size) null else request.options[index].label
                    submitted = true
                    onSubmit(request, choice)
                },
            )
        }
    }
}

@Composable
private fun ChoiceRow(
    label: String,
    description: String?,
    impact: String? = null,
    recommended: Boolean = false,
    checked: Boolean,
    enabled: Boolean,
    onSelect: () -> Unit,
) {
    val shape = RoundedCornerShape(16.dp)
    Row(
        Modifier.fillMaxWidth().clip(shape)
            .background(if (checked) V2Colors.accent.copy(alpha = .07f) else V2Colors.surface)
            .border(1.dp, if (checked) V2Colors.accent else V2Colors.ink(.12f), shape)
            .selectable(checked, enabled = enabled, role = Role.RadioButton, onClick = onSelect)
            .heightIn(min = 52.dp).padding(14.dp),
        horizontalArrangement = Arrangement.spacedBy(12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(3.dp)) {
            if (recommended) Label("推荐", 11f, V2Colors.accent, FontWeight.Medium)
            Label(label, 14f, V2Colors.ink, FontWeight.SemiBold)
            description?.takeIf(String::isNotBlank)?.let { Label(it, 12.5f, V2Colors.ink(.74f)) }
            impact?.takeIf(String::isNotBlank)?.let { Label("影响　$it", 12f, V2Colors.ink(.68f)) }
        }
        RadioButton(
            selected = checked, onClick = null, enabled = enabled,
            colors = RadioButtonDefaults.colors(selectedColor = V2Colors.accent, unselectedColor = V2Colors.ink(.38f)),
        )
    }
}
