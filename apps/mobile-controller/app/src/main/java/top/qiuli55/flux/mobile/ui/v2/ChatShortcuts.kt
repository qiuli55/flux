package top.qiuli55.flux.mobile.ui.v2

import android.content.Context
import android.content.Intent
import android.content.pm.ShortcutInfo
import android.content.pm.ShortcutManager
import android.graphics.drawable.Icon
import top.qiuli55.flux.mobile.MainActivity
import top.qiuli55.flux.mobile.R

/** Navigates only. No account, task id, text, command, model or grant is stored in the launcher. */
internal enum class ChatShortcut(val id: String, val title: Int, val icon: Int) {
    NEW("new_chat", R.string.shortcut_new, R.drawable.ic_shortcut_new),
    ASSISTANT("assistant", R.string.shortcut_assistant, R.drawable.ic_shortcut_assistant);

    private fun action(context: Context) = "${context.packageName}.shortcut.$id"

    fun intent(context: Context): Intent =
        Intent(context, MainActivity::class.java).setAction(action(context))
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)

    companion object {
        fun from(context: Context, intent: Intent): ChatShortcut? {
            val item = entries.firstOrNull { it.action(context) == intent.action } ?: return null
            return runCatching {
                item.takeIf {
                    intent.data == null && intent.type == null && intent.clipData == null &&
                        intent.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY == 0
                }
            }.getOrNull()
        }
    }
}

// Query and publish off the main thread. Never replace unrelated or user-pinned shortcuts.
internal fun publishChatShortcuts(context: Context) {
    try {
        val service = context.getSystemService(ShortcutManager::class.java) ?: return
        val current = service.dynamicShortcuts.associateBy { it.id }
        val changes = ChatShortcut.entries.mapIndexedNotNull { rank, item ->
            val label = context.getString(item.title)
            val previous = current[item.id]
            if (previous?.shortLabel == label && previous.intent?.action == item.intent(context).action) {
                return@mapIndexedNotNull null
            }
            ShortcutInfo.Builder(context, item.id)
                .setShortLabel(label).setRank(rank)
                .setIcon(Icon.createWithResource(context, item.icon))
                .setIntent(item.intent(context)).build()
        }
        if (changes.isNotEmpty()) service.addDynamicShortcuts(changes)
    } catch (_: RuntimeException) {
        // Some launchers disable shortcuts in a locked profile. In-app navigation is unaffected.
    }
}
