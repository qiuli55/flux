package top.qiuli55.flux.mobile.ui.v2

import android.content.ClipboardManager
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.platform.LocalTextToolbar
import androidx.compose.ui.platform.TextToolbar
import androidx.compose.ui.platform.TextToolbarStatus
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.longClick
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.text.TextLayoutResult
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.unit.dp
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config

@RunWith(AndroidJUnit4::class)
// API 27 exercises platform text selection without the magnifier that needs a real rendering surface.
@Config(sdk = [27], qualifiers = "w400dp-h800dp-mdpi")
class V2ReplySelectionTest {
    @get:Rule
    val rule = createComposeRule()

    @Test
    fun `long press copies just the selected text in a reply`() {
        val body = "Prefix selectme suffix"
        var copySelection: (() -> Unit)? = null
        val toolbar = object : TextToolbar {
            override val status: TextToolbarStatus
                get() = if (copySelection == null) TextToolbarStatus.Hidden else TextToolbarStatus.Shown

            override fun showMenu(
                rect: Rect,
                onCopyRequested: (() -> Unit)?,
                onPasteRequested: (() -> Unit)?,
                onCutRequested: (() -> Unit)?,
                onSelectAllRequested: (() -> Unit)?,
            ) {
                copySelection = onCopyRequested
            }

            override fun hide() {
                copySelection = null
            }
        }
        rule.setContent {
            CompositionLocalProvider(LocalTextToolbar provides toolbar) {
                V2ChatScreen(
                    chat = V2ChatState("task", "对话", "本机", "codex", "default"),
                    messages = listOf(V2Message(role = V2MessageRole.AGENT, text = body, time = "12:00")),
                    extraTop = 0.dp,
                    onBack = {},
                    onDelete = {},
                    onOpenAgentPicker = {},
                    onSend = {},
                    showHandoff = false,
                )
            }
        }
        val layouts = mutableListOf<TextLayoutResult>()
        val text = rule.onNodeWithText(body, useUnmergedTree = true)
        text.performSemanticsAction(SemanticsActions.GetTextLayoutResult) { it(layouts) }
        val layout = layouts.single { it.layoutInput.text.text == body }
        val point = layout.getBoundingBox(2).center
        text.performTouchInput { longClick(point) }
        rule.runOnIdle {
            requireNotNull(copySelection).invoke()
            val clipboard = RuntimeEnvironment.getApplication().getSystemService(ClipboardManager::class.java)
            assertEquals("Prefix", clipboard.primaryClip?.getItemAt(0)?.text?.toString())
        }
    }
}
