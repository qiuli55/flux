package top.qiuli55.flux.mobile.test

import android.os.Handler
import android.os.Looper
import androidx.compose.runtime.snapshots.Snapshot
import org.robolectric.pluginapi.TestEnvironmentLifecyclePlugin

/**
 * Robolectric resets the looper between tests. Compose 1.6 can retain its global
 * "already scheduled" flag after that callback disappears. Repost writes onto
 * the active looper, so the actual observers and recompositions still run.
 * Installed once per sandbox, with no Activity or test retained.
 */
class ComposeSnapshotDispatch : TestEnvironmentLifecyclePlugin {
    override fun onSetupApplicationState() {
        // Flush pending state from the old queue before a new test owns the looper.
        Snapshot.sendApplyNotifications()
    }

    companion object {
        init {
            Snapshot.registerGlobalWriteObserver {
                Looper.getMainLooper()?.let { main ->
                    Handler(main).post { Snapshot.sendApplyNotifications() }
                }
            }
        }
    }
}
