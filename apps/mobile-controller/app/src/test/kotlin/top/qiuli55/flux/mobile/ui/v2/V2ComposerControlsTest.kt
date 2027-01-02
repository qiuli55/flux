package top.qiuli55.flux.mobile.ui.v2

import androidx.activity.compose.LocalOnBackPressedDispatcherOwner
import androidx.compose.runtime.SideEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.assertIsNotFocused
import androidx.compose.ui.test.assertTextContains
import androidx.compose.ui.test.getUnclippedBoundsInRoot
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.annotation.Config
import top.qiuli55.flux.mobile.data.BuiltinOffer
import top.qiuli55.flux.mobile.data.ConversationQueue
import top.qiuli55.flux.mobile.data.TaskContextUsage

/**
 * 输入栏新控件与权限模式视觉的回归测试。
 *
 * 覆盖：
 *  - runtime → 官方图标的匹配（claude-code / codex / opencode，未知回落占位）；
 *  - 切换 Agent 后模型清单跟着换（不会沿用旧 Agent 的模型）；
 *  - 上下文占用改到输入栏环形指示：点开仍有具体数字，顶部不再有整行进度条；
 *  - 四个权限模式仍有各自的图标与标题色，完全访问不与免审核撞红。
 */
@RunWith(AndroidJUnit4::class)
@Config(sdk = [33], qualifiers = "w400dp-h800dp-mdpi")
class V2ComposerControlsTest {

    @get:Rule
    val rule = createComposeRule()

    private val agentA = V2Agent(
        id = "a",
        name = "claude-code-agent",
        role = "编码 Agent",
        load = 0,
        running = 0,
        tint = Color.Black,
        runtime = "claude-code",
    )
    private val agentB = V2Agent(
        id = "b",
        name = "codex-agent",
        role = "编码 Agent",
        load = 0,
        running = 0,
        tint = Color.Black,
        runtime = "codex",
    )

    private fun usage(percent: Int, level: String = "normal") = TaskContextUsage(
        limit = 20,
        messageCount = 8,
        usedMessages = 8,
        usedChars = 12_300,
        budgetChars = 30_000,
        ratio = percent / 100.0,
        percent = percent,
        level = level,
    )

    @Test
    fun `known runtimes resolve to distinct official icons and unknown falls back`() {
        val claude = agentRuntimeIconRes("claude-code")
        val codex = agentRuntimeIconRes("codex")
        val opencode = agentRuntimeIconRes("opencode")
        assertNotNull(claude)
        assertNotNull(codex)
        assertNotNull(opencode)
        assertEquals(3, setOf(claude, codex, opencode).size)
        // 大小写 / 下划线兼容
        assertEquals(claude, agentRuntimeIconRes("Claude_Code"))
        assertNull(agentRuntimeIconRes("dsh"))
        assertNull(agentRuntimeIconRes(""))
    }

    @Test
    fun `models follow the selected agent`() {
        val options = listOf(
            V2AgentOption(agentA, listOf(V2ModelOption("claude-native"))),
            V2AgentOption(
                agentB,
                listOf(V2ModelOption("gpt-native"), V2ModelOption("vault-model", keyId = "k1")),
            ),
        )
        assertEquals(listOf("claude-native"), modelsForAgent(options, "a").map { it.model })
        assertEquals(listOf("gpt-native", "vault-model"), modelsForAgent(options, "b").map { it.model })
        // 找不到 Agent 时返回空，模型入口禁用，而不是沿用旧列表
        assertEquals(emptyList<V2ModelOption>(), modelsForAgent(options, "missing"))
    }

    @Test
    fun `permission modes keep four semantics with distinct icons and colors`() {
        val plan = permissionModeMeta("plan")
        val normal = permissionModeMeta("normal")
        val full = permissionModeMeta("full")
        val unattended = permissionModeMeta("unattended")

        assertEquals(
            listOf("Plan 模式", "正常模式", "完全访问", "免审核"),
            listOf(plan.name, normal.name, full.name, unattended.name),
        )
        assertEquals(4, setOf(plan.icon, normal.icon, full.icon, unattended.icon).size)
        // 完全访问与免审核不能撞色：一个是明确放行（蓝），一个是警示红。
        assertNotEquals(full.color, unattended.color)
        assertEquals(V2Colors.rose, unattended.color)
        assertEquals(V2Colors.amber700, normal.color)
    }

    @Test
    fun `agent trigger shows only the runtime icon and keeps the name in the menu`() {
        rule.setContent {
            AgentPill(
                agent = agentB,
                pendingAgentLabel = null,
                enabled = true,
                onClick = {},
            )
        }

        rule.onNodeWithTag(V2ComposerTags.AGENT_BUTTON).assertIsDisplayed()
        // 名称藏在 contentDescription 里，触发器表面不再有文本。
        rule.onNodeWithContentDescription("切换 Agent：codex-agent").assertIsDisplayed()
        rule.onNodeWithTag(V2ComposerTags.AGENT_ICON, useUnmergedTree = true).assertIsDisplayed()
        rule.onNodeWithText("codex-agent").assertDoesNotExist()
    }

    @Test
    fun `high privilege modes no longer show the notice above the composer`() {
        var mode by mutableStateOf("full")
        rule.setContent {
            V2ChatScreen(
                chat = V2ChatState(
                    conversationId = "task-1",
                    title = "构建失败排查",
                    device = "本机",
                    agentId = agentA.id,
                    model = "claude-native",
                    permissionMode = mode,
                ),
                messages = emptyList(),
                extraTop = 0.dp,
                showBack = false,
                onBack = {},
                onDelete = {},
                onOpenAgentPicker = {},
                onSend = {},
                suggestions = emptyList(),
                showHandoff = false,
            )
        }

        // 完全访问 / 免审核的红色提示条已从输入区上方去掉。
        rule.onNodeWithText("完全访问 · 高风险命令", substring = true).assertDoesNotExist()
        rule.runOnIdle { mode = "unattended" }
        rule.onNodeWithText("免审核 · 高风险命令", substring = true).assertDoesNotExist()
        // 盾牌仍然随模式变化。
        rule.onNodeWithContentDescription("对话权限模式：免审核").assertIsDisplayed()
    }

    @Test
    fun `running composer switches from stop to send and back as the draft changes`() {
        val queued = mutableListOf<String>()
        rule.setContent {
            V2ChatScreen(
                chat = V2ChatState(
                    conversationId = "task-running",
                    title = "运行中的对话",
                    device = "本机",
                    agentId = agentA.id,
                    model = "claude-native",
                ),
                messages = emptyList(),
                extraTop = 0.dp,
                onBack = {},
                onDelete = {},
                onOpenAgentPicker = {},
                onSend = {},
                onEnqueue = { text, _ -> queued += text },
                queue = ConversationQueue(supported = true),
                taskRunning = true,
                suggestions = emptyList(),
                showHandoff = false,
            )
        }

        rule.onNodeWithContentDescription("发送").assertDoesNotExist()
        rule.onNodeWithTag(V2ComposerTags.INPUT).performTextInput("补充要求")
        rule.onNodeWithContentDescription("发送").assertIsDisplayed()
        rule.onNodeWithTag(V2ComposerTags.SEND).performClick()
        rule.runOnIdle { assertEquals(listOf("补充要求"), queued) }
        rule.onNodeWithTag(V2ComposerTags.INPUT).assertTextContains("")
        rule.onNodeWithContentDescription("发送").assertDoesNotExist()

        rule.onNodeWithTag(V2ComposerTags.INPUT).performTextInput("   ")
        rule.onNodeWithContentDescription("发送").assertDoesNotExist()
    }

    @Test
    fun `context hint and ring color reflect usage level`() {
        assertNotEquals(contextRingColor(usage(20, "normal")), contextRingColor(usage(85, "warning")))
        assertNotEquals(contextRingColor(usage(85, "warning")), contextRingColor(usage(100, "full")))
        assertEquals(V2Colors.rose, contextRingColor(usage(100, "full")))
        assertEquals(V2Colors.amber, contextRingColor(usage(85, "warning")))
        assertNotEquals(contextUsageHint("normal"), contextUsageHint("warning"))
        assertNotEquals(contextUsageHint("warning"), contextUsageHint("full"))
    }

    @Test
    fun `composer permission icon follows the selected mode`() {
        var mode by mutableStateOf("normal")
        rule.setContent {
            V2ChatScreen(
                chat = V2ChatState(
                    conversationId = "task-1",
                    title = "构建失败排查",
                    device = "本机",
                    agentId = agentA.id,
                    model = "claude-native",
                    permissionMode = mode,
                ),
                messages = emptyList(),
                extraTop = 0.dp,
                showBack = false,
                onBack = {},
                onDelete = {},
                onOpenAgentPicker = {},
                onSend = {},
                agentOptions = listOf(V2AgentOption(agentA, listOf(V2ModelOption("claude-native")))),
                modelOptions = listOf(V2ModelOption("claude-native")),
                suggestions = emptyList(),
                showHandoff = false,
            )
        }

        rule.onNodeWithContentDescription("对话权限模式：正常模式").assertIsDisplayed()
        rule.runOnIdle { mode = "plan" }
        rule.onNodeWithContentDescription("对话权限模式：Plan 模式").assertIsDisplayed()
        rule.runOnIdle { mode = "full" }
        rule.onNodeWithContentDescription("对话权限模式：完全访问").assertIsDisplayed()
        rule.runOnIdle { mode = "unattended" }
        rule.onNodeWithContentDescription("对话权限模式：免审核").assertIsDisplayed()
    }

    @Test
    fun `context ring replaces top strip and still exposes numbers on tap`() {
        rule.setContent {
            V2ChatScreen(
                chat = V2ChatState(
                    conversationId = "task-1",
                    title = "构建失败排查",
                    device = "本机",
                    agentId = agentA.id,
                    model = "claude-native",
                ),
                messages = emptyList(),
                extraTop = 0.dp,
                showBack = false,
                onBack = {},
                onDelete = {},
                onOpenAgentPicker = {},
                onSend = {},
                agentOptions = listOf(V2AgentOption(agentA, listOf(V2ModelOption("claude-native")))),
                modelOptions = listOf(V2ModelOption("claude-native")),
                contextUsage = usage(42),
                suggestions = emptyList(),
                showHandoff = false,
            )
        }

        // 顶部整行进度条已去掉；占用信息只在输入栏旁的环里。
        rule.onNodeWithText("上下文").assertDoesNotExist()
        rule.onNodeWithTag(V2ComposerTags.CONTEXT_RING).assertIsDisplayed()
        rule.onNodeWithTag(V2ComposerTags.MODEL_BUTTON).assertIsDisplayed()
        rule.onNodeWithTag(V2ComposerTags.AGENT_BUTTON).assertIsDisplayed()

        rule.onNodeWithTag(V2ComposerTags.CONTEXT_RING).performClick()
        rule.onNodeWithTag(V2ComposerTags.CONTEXT_INFO).assertIsDisplayed()
        rule.onNodeWithText("42%").assertIsDisplayed()
        rule.onNodeWithText("发送预算 ·", substring = true).assertIsDisplayed()
        rule.onNodeWithText("字符", substring = true).assertIsDisplayed()
        rule.onNodeWithText("可参考的历史 ·", substring = true).assertIsDisplayed()
    }

    @Test
    fun `agent popup shows readable model subtitle instead of role`() {
        val vault = V2ModelOption("deepseek-v4.1-flash", "DeepSeek V4.1 Flash", keyId = "k1")
        val options = listOf(
            V2AgentOption(
                agentA,
                listOf(V2ModelOption("claude-native", "Claude Sonnet 4.6"), vault),
            ),
            V2AgentOption(agentB, listOf(V2ModelOption("gpt-native", "GPT-5.6 Luna"))),
        )
        rule.setContent {
            V2ChatScreen(
                chat = V2ChatState(
                    conversationId = "task-1",
                    title = "构建失败排查",
                    device = "本机",
                    agentId = agentA.id,
                    model = vault.model,
                    modelKeyId = vault.keyId,
                ),
                messages = emptyList(),
                extraTop = 0.dp,
                showBack = false,
                onBack = {},
                onDelete = {},
                onOpenAgentPicker = {},
                onSend = {},
                agentOptions = options,
                modelOptions = modelsForAgent(options, agentA.id),
                suggestions = emptyList(),
                showHandoff = false,
            )
        }

        rule.onNodeWithTag(V2ComposerTags.AGENT_BUTTON).performClick()
        rule.onNodeWithTag(V2ComposerTags.AGENT_MENU).assertIsDisplayed()
        // 当前 Agent：跟正在用的模型走；未选中 Agent：显示切过去会用的模型。
        rule.onNodeWithText("DeepSeek V4.1 Flash").assertIsDisplayed()
        rule.onNodeWithText("GPT-5.6 Luna").assertIsDisplayed()
        // 不再出现旧的「role · 模型」内部写法。
        rule.onNodeWithText("developer", substring = true).assertDoesNotExist()
    }

    @Test
    fun `queued agent switch keeps pending hint and target model`() {
        val options = listOf(
            V2AgentOption(agentA, listOf(V2ModelOption("claude-native", "Claude Sonnet 4.6"))),
            V2AgentOption(agentB, listOf(V2ModelOption("gpt-native", "GPT-5.6 Luna"))),
        )
        rule.setContent {
            V2ChatScreen(
                chat = V2ChatState(
                    conversationId = "task-1",
                    title = "构建失败排查",
                    device = "本机",
                    agentId = agentA.id,
                    model = "claude-native",
                ),
                messages = emptyList(),
                extraTop = 0.dp,
                showBack = false,
                onBack = {},
                onDelete = {},
                onOpenAgentPicker = {},
                onSend = {},
                agentOptions = options,
                modelOptions = modelsForAgent(options, agentA.id),
                pendingAgentId = agentB.id,
                pendingAgentLabel = agentB.name,
                suggestions = emptyList(),
                showHandoff = false,
            )
        }

        rule.onNodeWithTag(V2ComposerTags.AGENT_BUTTON).performClick()
        rule.onNodeWithText("本轮结束后切换").assertIsDisplayed()
        // 副行显示排队生效后会用到的模型，而不是当前 Agent 的模型。
        rule.onNodeWithTag(V2ComposerTags.AGENT_MENU_ROW_PREFIX + agentB.id)
            .assertIsDisplayed()
        rule.onNodeWithText("GPT-5.6 Luna").assertIsDisplayed()
    }

    @Test
    fun `key form shows the compatible endpoint and guards incomplete saves`() {
        var saved = false
        rule.setContent {
            KeyVaultSheet(
                keys = emptyList(),
                loading = false,
                onRefresh = {},
                onSave = { _, _ -> saved = true },
                onToggle = { _, _, _ -> },
                onDelete = { _, _ -> },
                onDismiss = {},
            )
        }
        rule.onNodeWithText("添加密钥").performClick()
        rule.onNodeWithText("OpenAI 端点").assertDoesNotExist()
        rule.onNodeWithText("AC 端点").assertDoesNotExist()
        rule.onNodeWithText("兼容", useUnmergedTree = true).performClick()
        rule.onNodeWithText("OpenAI 端点").assertIsDisplayed()
        rule.onNodeWithText("AC 端点").assertIsDisplayed()
        rule.onNodeWithText("保存并校验").performClick()
        rule.onNodeWithText("请填写名称。").assertIsDisplayed()
        rule.runOnIdle { assertEquals(false, saved) }
    }

    @Test
    fun `builtin model card has no token binding recharge or refresh controls`() {
        rule.setContent {
            KeyVaultSheet(
                keys = emptyList(),
                loading = false,
                onRefresh = {},
                onSave = { _, _ -> },
                onToggle = { _, _, _ -> },
                onDelete = { _, _ -> },
                onDismiss = {},
            )
        }

        rule.onNodeWithText("Flux 内置模型").assertIsDisplayed()
        rule.onNodeWithText("自动配置").assertIsDisplayed()
        rule.onNodeWithText("New API", substring = true).assertDoesNotExist()
        rule.onNodeWithText("绑定", substring = true).assertDoesNotExist()
        rule.onNodeWithText("更换", substring = true).assertDoesNotExist()
        rule.onNodeWithText("解绑", substring = true).assertDoesNotExist()
        rule.onNodeWithText("充值", substring = true).assertDoesNotExist()
        rule.onNodeWithText("刷新账号").assertDoesNotExist()
        rule.onNodeWithText("刷新绑定").assertDoesNotExist()
        rule.onNodeWithText("添加密钥").assertIsDisplayed()
    }

    @Test
    fun `model sheet spans chat and filters same-model options without stretching the composer`() {
        val vault = V2ModelOption(
            "shared-model", "共享模型", keyId = "k1", sourceLabel = "个人密钥池", sourceKind = "密钥库",
        )
        val subscription = vault.copy(keyId = "p1", sourceLabel = "工作账号", sourceKind = "订阅")
        val options = listOf(subscription, vault, vault.copy(label = "重复项"), vault.copy(model = ""))
        var picked: V2ModelOption? = null
        rule.setContent {
            V2ChatScreen(
                chat = V2ChatState(
                    conversationId = "task-1",
                    title = "构建失败排查",
                    device = "本机",
                    agentId = agentA.id,
                    model = "shared-model",
                    modelKeyId = "p1",
                ),
                messages = emptyList(),
                extraTop = 0.dp,
                showBack = false,
                onBack = {},
                onDelete = {},
                onOpenAgentPicker = {},
                onSend = {},
                agentOptions = listOf(V2AgentOption(agentA, options)),
                modelOptions = options,
                onSwitchModel = { picked = it },
                suggestions = emptyList(),
                showHandoff = false,
            )
        }

        val input = rule.onNodeWithTag(V2ComposerTags.INPUT)
        input.performTextInput("要保留的草稿")
        val root = rule.onNodeWithTag(V2ChatTags.MESSAGE_LIST)
        val composer = rule.onNodeWithTag(V2ComposerTags.ROOT)
        val before = composer.getUnclippedBoundsInRoot().let { it.bottom - it.top }
        rule.onNodeWithTag(V2ComposerTags.MODEL_BUTTON).performClick()
        val sheet = rule.onNodeWithTag(V2ComposerTags.MODEL_MENU)
        sheet.assertIsDisplayed()
        val listBounds = root.getUnclippedBoundsInRoot()
        val sheetBounds = sheet.getUnclippedBoundsInRoot()
        assertTrue(sheetBounds.right - sheetBounds.left >= listBounds.right - listBounds.left - 2.dp)
        assertEquals(listBounds.left.value, sheetBounds.left.value, 1f)
        assertEquals(before.value, composer.getUnclippedBoundsInRoot().let { (it.bottom - it.top).value }, 1f)
        input.assertIsNotFocused()
        rule.onNodeWithText("工作账号 · 订阅 · 当前在用").assertIsDisplayed()
        rule.onNodeWithText("个人密钥池").performClick()
        rule.onNodeWithTag(V2ComposerTags.MODEL_MENU_ROW_PREFIX + "shared-model|p1").assertDoesNotExist()
        rule.onNodeWithTag(V2ComposerTags.MODEL_MENU_ROW_PREFIX + "shared-model|k1").performClick()
        rule.runOnIdle { assertEquals("k1", picked?.keyId) }
        input.assertTextContains("要保留的草稿")
    }

    @Test
    fun `builtin model stays selectable outside normal mode after explicit confirmation`() {
        val offer = BuiltinOffer("builtin-vision", "na_vision", "v1", "内置多模态模型")
        val option = V2ModelOption(
            offer.model, offer.label, keyId = offer.selector,
            sourceLabel = "内置网关", sourceKind = "消耗个人网关额度", builtin = offer,
        )
        var state by mutableStateOf(
            V2ChatState("task", "模型选择", "本机", agentA.id, "native", permissionMode = "unattended"),
        )
        var ordinaryPick: V2ModelOption? = null
        var confirmedPick: V2ModelOption? = null
        rule.setContent {
            V2ChatScreen(
                chat = state,
                messages = emptyList(),
                extraTop = 0.dp,
                onBack = {},
                onDelete = {},
                onOpenAgentPicker = {},
                onSend = {},
                modelOptions = listOf(option),
                onSwitchModel = { ordinaryPick = it },
                onSwitchBuiltinModel = {
                    confirmedPick = it
                    state = state.copy(
                        permissionMode = "normal", model = it.model,
                        modelKeyId = it.keyId, builtin = it.builtin,
                    )
                },
                showHandoff = false,
            )
        }

        val row = V2ComposerTags.MODEL_MENU_ROW_PREFIX + "builtin-vision|flux:newapi"
        rule.onNodeWithTag(V2ComposerTags.MODEL_BUTTON).performClick()
        rule.onNodeWithTag(row).performClick()
        rule.onNodeWithText("切换到正常模式？").assertIsDisplayed()
        rule.runOnIdle {
            assertNull(ordinaryPick)
            assertNull(confirmedPick)
        }
        rule.onNodeWithTag(FluxConfirmTags.DISMISS).performClick()
        rule.onNodeWithTag(V2ComposerTags.MODEL_BUTTON).performClick()
        rule.onNodeWithTag(row).performClick()
        rule.onNodeWithTag(FluxConfirmTags.CONFIRM).performClick()
        rule.runOnIdle {
            assertNull(ordinaryPick)
            assertEquals(offer, confirmedPick?.builtin)
            assertEquals("normal", state.permissionMode)
            assertEquals(offer, state.builtin)
        }
    }

    @Test
    @Config(qualifiers = "w320dp-h568dp-mdpi")
    fun `small screen model search closes on back or when sources become unavailable`() {
        val model = V2ModelOption("model-a", "可读的长模型名称", sourceLabel = "个人来源")
        var options by mutableStateOf(listOf(model))
        var back: (() -> Unit)? = null
        rule.setContent {
            val dispatcher = LocalOnBackPressedDispatcherOwner.current
            SideEffect { back = { checkNotNull(dispatcher).onBackPressedDispatcher.onBackPressed() } }
            V2ChatScreen(
                chat = V2ChatState("task", "模型选择", "本机", agentA.id, "model-a"),
                messages = emptyList(),
                extraTop = 0.dp,
                onBack = {},
                onDelete = {},
                onOpenAgentPicker = {},
                onSend = {},
                modelOptions = options,
                showHandoff = false,
            )
        }
        val modelButton = rule.onNodeWithTag(V2ComposerTags.MODEL_BUTTON)
        val sheet = rule.onNodeWithTag(V2ComposerTags.MODEL_MENU)
        modelButton.performClick()
        sheet.assertIsDisplayed()
        rule.runOnIdle { checkNotNull(back).invoke() }
        sheet.assertDoesNotExist()

        modelButton.performClick()
        rule.onNodeWithTag(V2ComposerTags.MODEL_SEARCH).performTextInput("不存在的名称")
        rule.onNodeWithText("没有符合条件的模型").assertIsDisplayed()
        rule.runOnIdle { options = emptyList() }
        sheet.assertDoesNotExist()
        modelButton.assertIsNotEnabled()
        rule.runOnIdle { options = listOf(model) }
        sheet.assertDoesNotExist()
    }

    @Test
    fun `switching agent swaps the model list in the composer`() {
        var state by mutableStateOf(
            V2ChatState(
                conversationId = "task-1",
                title = "构建失败排查",
                device = "本机",
                agentId = agentA.id,
                model = "claude-native",
            ),
        )
        val options = listOf(
            V2AgentOption(agentA, listOf(V2ModelOption("claude-native"))),
            V2AgentOption(agentB, listOf(V2ModelOption("gpt-native"), V2ModelOption("gpt-mini"))),
        )
        rule.setContent {
            V2ChatScreen(
                chat = state,
                messages = emptyList(),
                extraTop = 0.dp,
                showBack = false,
                onBack = {},
                onDelete = {},
                onOpenAgentPicker = {},
                onSend = {},
                agentOptions = options,
                modelOptions = modelsForAgent(options, state.agentId),
                onSwitchAgent = { agentId ->
                    val next = modelsForAgent(options, agentId).firstOrNull()
                    state = state.copy(
                        agentId = agentId,
                        model = next?.model.orEmpty(),
                        modelKeyId = next?.keyId,
                    )
                },
                onSwitchModel = { option ->
                    state = state.copy(model = option.model, modelKeyId = option.keyId)
                },
                suggestions = emptyList(),
                showHandoff = false,
            )
        }

        // 先看旧 Agent 的模型（点当前项关闭菜单，不改状态）
        rule.onNodeWithTag(V2ComposerTags.MODEL_BUTTON).performClick()
        rule.onNodeWithText("claude-native").assertIsDisplayed()
        rule.onNodeWithText("claude-native").performClick()

        // 切到 codex-agent
        rule.onNodeWithTag(V2ComposerTags.AGENT_BUTTON).performClick()
        rule.onNodeWithText("codex-agent").performClick()
        rule.waitForIdle()

        rule.onNodeWithTag(V2ComposerTags.MODEL_BUTTON).performClick()
        rule.onNodeWithText("gpt-native").assertIsDisplayed()
        rule.onNodeWithText("gpt-mini").assertIsDisplayed()
        rule.onNodeWithText("claude-native").assertDoesNotExist()
    }

    @Test
    fun `assistant sends its opening message once without execution controls`() {
        var opening by mutableStateOf<String?>("帮我看看昨天的任务")
        var sends = 0
        var openedTask: String? = null
        rule.setContent {
            V2ChatScreen(
                chat = V2ChatState(
                    conversationId = "assistant-chat",
                    title = "助理",
                    device = "本机",
                    agentId = agentA.id,
                    model = "legacy-model",
                    isAssistant = true,
                ),
                messages = listOf(V2Message(
                    V2MessageRole.AGENT, "已整理任务", "09:10",
                    delegatedTaskId = "pending-task",
                )),
                extraTop = 0.dp,
                onBack = {},
                onDelete = {},
                onOpenAgentPicker = { error("助理打开了 Agent 选择器") },
                onSend = { text ->
                    assertEquals("帮我看看昨天的任务", text)
                    sends += 1
                },
                initialMessage = opening,
                onInitialMessageSent = { opening = null },
                agentOptions = listOf(V2AgentOption(agentA, emptyList())),
                modelOptions = listOf(V2ModelOption("legacy-model")),
                taskRunning = true,
                onOpenDelegatedTask = { openedTask = it },
                suggestions = emptyList(),
                showHandoff = false,
            )
        }
        rule.onNodeWithTag(V2ComposerTags.PERMISSION).assertDoesNotExist()
        rule.onNodeWithTag(V2ComposerTags.MODEL_CHIP).assertDoesNotExist()
        rule.onNodeWithTag(V2ComposerTags.MODEL_BUTTON).assertDoesNotExist()
        rule.onNodeWithText("查看已创建的任务").performClick()
        rule.runOnIdle {
            assertEquals(1, sends)
            assertEquals("pending-task", openedTask)
        }
    }

}
