package top.qiuli55.flux.mobile.ui.v2

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.outlined.ArrowBack
import androidx.compose.material.icons.outlined.KeyboardArrowDown
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import top.qiuli55.flux.mobile.data.AssistantPreferences

@Composable
fun V2AssistantPreferencesScreen(
    state: V2AssistantSettingsState,
    extraTop: Dp,
    onBack: () -> Unit,
    onReload: () -> Unit,
    onSave: (AssistantPreferences) -> Unit,
) {
    val document = state.data
    Column(
        Modifier.fillMaxSize().background(V2Colors.surface).verticalScroll(rememberScrollState())
            .padding(start = 22.dp, top = extraTop + 12.dp, end = 22.dp, bottom = 28.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            RoundIconButton(Icons.AutoMirrored.Outlined.ArrowBack, onClick = onBack, contentDescription = "返回")
            Label("助理设置", 23f, weight = FontWeight.SemiBold)
        }
        state.error?.let { Label(it, 13f, V2Colors.rose) }
        if (document == null) {
            if (state.busy) CircularProgressIndicator(color = V2Colors.accent)
            else OutlinedButton(onClick = onReload) { Label("重新加载", 14f) }
            return@Column
        }

        val saved = document.preferences
        var source by rememberSaveable(saved.source) { mutableStateOf(saved.source) }
        var model by rememberSaveable(saved.model) { mutableStateOf(saved.model) }
        var agentId by rememberSaveable(saved.taskAgentId) { mutableStateOf(saved.taskAgentId) }
        var taskModel by rememberSaveable(saved.taskModel) { mutableStateOf(saved.taskModel) }
        var taskKey by rememberSaveable(saved.taskKeyId) { mutableStateOf(saved.taskKeyId) }
        val selectedSource = document.models.firstOrNull { it.source == source }
        val agentChoices = document.taskRoutes.distinctBy { it.agentId }
        val modelChoices = document.taskRoutes.filter {
            !it.model.isNullOrBlank() && (agentId == null || it.agentId == agentId)
        }.distinctBy { it.model to it.keyId }
        val selectedTaskModel = modelChoices.firstOrNull { it.model == taskModel && it.keyId == taskKey }

        Label("助理对话", 17f, weight = FontWeight.SemiBold)
        ChoiceMenu(
            "模型来源",
            selectedSource?.label ?: if (source.isEmpty()) "工作节点默认" else "原来源不可用",
            state.busy,
            listOf("工作节点默认" to "") + document.models.map { it.label to it.source },
        ) { next ->
            source = next
            model = document.models.firstOrNull { it.source == next }?.models?.firstOrNull().orEmpty()
        }
        selectedSource?.let { option ->
            ChoiceMenu("对话模型", model.ifEmpty { "请选择模型" }, state.busy, option.models.map { it to it }) {
                model = it
            }
        }
        if (document.models.none { it.kind == "chatgpt_plan" }) {
            Label("工作节点授权 ChatGPT 订阅后会显示在这里。Claude 对话模型可通过密钥库添加。",
                12f, V2Colors.ink(.56f))
        }

        Label("任务委派", 17f, weight = FontWeight.SemiBold)
        ChoiceMenu(
            "默认执行 Agent",
            agentChoices.firstOrNull { it.agentId == agentId }?.name
                ?: if (agentId == null) "由助理选择" else "原 Agent 不可用",
            state.busy,
            listOf("由助理选择" to null) + agentChoices.map { it.name to it.agentId },
        ) { next ->
            agentId = next
            taskModel = ""
            taskKey = null
        }
        ChoiceMenu(
            "默认执行模型",
            selectedTaskModel?.let { modelChoiceLabel(it.model.orEmpty(), it.source) }
                ?: if (taskModel.isEmpty()) "由助理选择" else "原模型不可用",
            state.busy,
            listOf("由助理选择" to ("" to null)) +
                modelChoices.map { modelChoiceLabel(it.model.orEmpty(), it.source) to (it.model.orEmpty() to it.keyId) },
        ) { (nextModel, nextKey) ->
            taskModel = nextModel
            taskKey = nextKey
        }
        val valid = (source.isEmpty() || selectedSource?.models?.contains(model) == true) &&
            (agentId == null || agentChoices.any { it.agentId == agentId }) &&
            (taskModel.isEmpty() || selectedTaskModel != null)
        Button(
            onClick = {
                onSave(
                    saved.copy(
                        source = source,
                        model = model,
                        taskAgentId = agentId,
                        taskModel = taskModel,
                        taskKeyId = taskKey,
                    ),
                )
            },
            enabled = valid && !state.busy,
            colors = ButtonDefaults.buttonColors(containerColor = V2Colors.accent),
            modifier = Modifier.fillMaxWidth(),
        ) {
            Label(if (state.busy) "正在保存…" else "保存", 14f, V2Colors.surface)
        }
    }
}

private fun modelChoiceLabel(model: String, source: String): String =
    if (source.isEmpty()) model else "$model · $source"

@Composable
private fun <T> ChoiceMenu(
    label: String,
    current: String,
    busy: Boolean,
    options: List<Pair<String, T>>,
    onPick: (T) -> Unit,
) {
    var open by remember { mutableStateOf(false) }
    Column(verticalArrangement = Arrangement.spacedBy(5.dp)) {
        Label(label, 13f, V2Colors.ink(.65f))
        Box {
            OutlinedButton(onClick = { open = true }, enabled = !busy, modifier = Modifier.fillMaxWidth()) {
                Label(current, 14f, modifier = Modifier.weight(1f), maxLines = 2)
                Icon(Icons.Outlined.KeyboardArrowDown, contentDescription = null, tint = V2Colors.ink(.70f))
            }
            DropdownMenu(
                expanded = open && !busy,
                onDismissRequest = { open = false },
                modifier = Modifier.background(V2Colors.surface),
            ) {
                options.forEach { (title, value) ->
                    DropdownMenuItem(text = { Label(title, 14f) }, onClick = {
                        open = false
                        onPick(value)
                    })
                }
            }
        }
    }
}
