package top.qiuli55.flux.mobile

import android.content.Intent
import android.graphics.Color
import android.os.Bundle
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.viewModels
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.Modifier
import androidx.compose.runtime.getValue
import androidx.compose.runtime.remember
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.lifecycleScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import top.qiuli55.flux.mobile.core.datastore.FluxDataStores
import top.qiuli55.flux.mobile.core.datastore.InteractionPreferences
import top.qiuli55.flux.mobile.core.datastore.ThemeMode as SavedThemeMode
import top.qiuli55.flux.mobile.core.designsystem.theme.ThemeMode
import top.qiuli55.flux.mobile.data.CloudAuthBus
import top.qiuli55.flux.mobile.data.GitHubLinkBus
import top.qiuli55.flux.mobile.data.FluxWorkLinkBus
import top.qiuli55.flux.mobile.ui.v2.ChatShortcut
import top.qiuli55.flux.mobile.ui.v2.publishChatShortcuts
import top.qiuli55.flux.mobile.ui.v2.DraftInbox
import top.qiuli55.flux.mobile.ui.v2.FluxV2Root
import top.qiuli55.flux.mobile.ui.v2.LocalDraftInbox
import top.qiuli55.flux.mobile.ui.v2.isDraftShare
import top.qiuli55.flux.mobile.ui.v2.FluxV2Theme
import top.qiuli55.flux.mobile.ui.v2.LocalSoftQueueInterrupt
import top.qiuli55.flux.mobile.ui.v2.V2Colors

/** Flux 纸间移动端入口。 */
class MainActivity : ComponentActivity() {
    private val inbox by viewModels<DraftInbox>()

    private fun mark(phase: LocalCrash.Phase) {
        (application as? FluxApp)?.recorder?.phase = phase
    }

    override fun onResume() {
        mark(LocalCrash.Phase.RESUMING)
        super.onResume()
    }

    override fun onPostResume() {
        super.onPostResume()
        mark(LocalCrash.Phase.ACTIVE)
    }

    override fun onPause() {
        mark(LocalCrash.Phase.PAUSED)
        super.onPause()
    }

    override fun onStop() {
        mark(LocalCrash.Phase.BACKGROUND)
        super.onStop()
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        mark(if (savedInstanceState == null) LocalCrash.Phase.CREATING else LocalCrash.Phase.RESTORING)
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        window.statusBarColor = Color.TRANSPARENT
        window.navigationBarColor = Color.TRANSPARENT
        handleEntry(intent, restored = savedInstanceState != null)
        lifecycleScope.launch(Dispatchers.IO) { publishChatShortcuts(applicationContext) }
        setContent {
            val preferences = remember { FluxDataStores.app(applicationContext) }
            val mode by preferences.themeMode.collectAsStateWithLifecycle(SavedThemeMode.SYSTEM)
            val interaction by preferences.interaction.collectAsStateWithLifecycle(InteractionPreferences())
            FluxV2Theme(mode = ThemeMode.valueOf(mode.name), reduceMotion = interaction.reduceMotion) {
                Box(Modifier.fillMaxSize().background(V2Colors.bg)) {
                    CompositionLocalProvider(
                        LocalDraftInbox provides inbox,
                        LocalSoftQueueInterrupt provides interaction.softQueueInterrupt,
                    ) {
                        FluxV2Root(interaction)
                    }
                }
            }
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleEntry(intent, restored = false)
    }

    private fun handleEntry(entry: Intent, restored: Boolean) {
        val shortcut = ChatShortcut.from(this, entry)
        if (shortcut != null) {
            setIntent(Intent(this, MainActivity::class.java).setAction(Intent.ACTION_MAIN))
            if (!restored) inbox.requestShortcut(shortcut)
        } else if (entry.isDraftShare()) {
            // Do not keep incoming text, ClipData or grants in the task's activity intent.
            setIntent(Intent(this, MainActivity::class.java).setAction(Intent.ACTION_MAIN))
            if (!restored && !inbox.offer(entry)) {
                Toast.makeText(this, "仅支持分享 1 至 8000 个字符的纯文字或链接", Toast.LENGTH_LONG).show()
            }
        } else {
            setIntent(entry)
            if (entry.action == Intent.ACTION_VIEW) handleAuthRedirect(entry)
        }
    }

    /**
     * OAuth 回跳分流：
     * - `flux://auth?code=...`：Flux 云账号登录（复用 B 机账号服务，保持原样）；
     * - `flux://github-link?code=&state=`：给 Agent 链接 GitHub 仓库权限，交给设置页换票。
     */
    private fun handleAuthRedirect(intent: Intent?) {
        val data = intent?.data ?: return
        if (data.scheme != "flux") return
        when (data.host) {
            "auth" -> CloudAuthBus.publish(data.getQueryParameter("code").orEmpty())
            "github-link" -> GitHubLinkBus.publish(
                code = data.getQueryParameter("code").orEmpty(),
                state = data.getQueryParameter("state").orEmpty(),
            )
            "work" -> FluxWorkLinkBus.publish(data)
            else -> return
        }
        intent.data = null
    }
}
