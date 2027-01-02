package top.qiuli55.flux.mobile.ui.v2

import android.app.Application
import android.content.ClipData
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Bundle
import androidx.lifecycle.ViewModelProvider
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Robolectric
import org.robolectric.RobolectricTestRunner
import org.robolectric.RuntimeEnvironment
import org.robolectric.annotation.Config
import org.robolectric.annotation.LooperMode
import top.qiuli55.flux.mobile.MainActivity

/** Test the merged manifest and the real singleTask entry before starting any network services. */
@RunWith(RobolectricTestRunner::class)
@LooperMode(LooperMode.Mode.PAUSED)
@Config(sdk = [27, 33, 34], application = Application::class)
class AndroidEntryPointTest {
    private val app: Context get() = RuntimeEnvironment.getApplication()

    private fun share(text: String = "选中的文字", action: String = Intent.ACTION_SEND) =
        Intent(action).setType("text/plain").apply {
            putExtra(if (action == Intent.ACTION_SEND) Intent.EXTRA_TEXT else Intent.EXTRA_PROCESS_TEXT, text)
            clipData = ClipData.newPlainText("source", text)
        }

    private fun assertCleanIntent(activity: MainActivity) {
        val current = activity.intent
        assertEquals(Intent.ACTION_MAIN, current.action)
        assertNull(current.extras)
        assertNull(current.data)
        assertNull(current.clipData)
        assertEquals(0, current.flags and Intent.FLAG_GRANT_READ_URI_PERMISSION)
    }

    @Test
    fun onlyPlainTextMatchesAndAuthLinksStillResolve() {
        @Suppress("DEPRECATION")
        fun matches(intent: Intent) = app.packageManager.queryIntentActivities(
            intent.setPackage(app.packageName), PackageManager.MATCH_DEFAULT_ONLY,
        ).any { it.activityInfo.name == MainActivity::class.java.name && it.activityInfo.exported }

        assertTrue(matches(share()))
        assertTrue(matches(share(action = Intent.ACTION_PROCESS_TEXT)))
        assertFalse(matches(share().setType("image/png")))
        assertFalse(matches(share().setAction(Intent.ACTION_SEND_MULTIPLE)))
        assertTrue(matches(Intent(Intent.ACTION_VIEW, Uri.parse("flux://auth"))))
        assertTrue(matches(Intent(Intent.ACTION_VIEW, Uri.parse("flux://github-link"))))
    }

    @Test
    fun coldAndWarmLaunchUseTheSameInboxAndDoNotReplayTextOrFileGrants() {
        val first = share("文字 A").addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
        val controller = Robolectric.buildActivity(MainActivity::class.java, first)
        val activity = controller.create().get()
        try {
            val box = ViewModelProvider(activity)[DraftInbox::class.java]
            assertCleanIntent(activity)
            box.route("user", "node-a", "task")
            val early = requireNotNull(box.pending)
            assertEquals("文字 A", early.text)

            controller.newIntent(share("文字 B", Intent.ACTION_PROCESS_TEXT))
            assertCleanIntent(activity)
            assertNull(box.consume(early, "task", "已有草稿"))
            val latest = requireNotNull(box.pending)
            assertEquals("已有草稿\n文字 B", box.consume(latest, "task", "已有草稿"))
            assertNull(box.consume(latest, "task", "已有草稿"))

            controller.newIntent(share().addFlags(Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY))
            assertCleanIntent(activity)
            assertNull(box.pending)
            controller.newIntent(share().putExtra(Intent.EXTRA_STREAM, Uri.parse("content://example.invalid/file")))
            assertCleanIntent(activity)
            assertNull(box.pending)

            controller.newIntent(ChatShortcut.NEW.intent(app))
            assertCleanIntent(activity)
            assertEquals(ChatShortcut.NEW, box.takeShortcut())
            assertNull(box.takeShortcut())

            controller.newIntent(share())
            assertNotNull(box.pending)
            box.route("user", "node-b", "task")
            assertNull(box.pending)
        } finally {
            controller.destroy()
        }
    }

    @Test
    fun activityRestoredFromStateDoesNotImportAgain() {
        val controller = Robolectric.buildActivity(MainActivity::class.java, share())
        val activity = controller.create(Bundle()).get()
        try {
            assertCleanIntent(activity)
            val box = ViewModelProvider(activity)[DraftInbox::class.java]
            assertNull(box.pending)
            assertNull(box.takeShortcut())
        } finally {
            controller.destroy()
        }
    }
}
