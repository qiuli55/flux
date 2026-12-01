package top.qiuli55.flux.mobile.core.datastore

import android.content.Context
import androidx.datastore.core.DataStore
import androidx.datastore.preferences.core.PreferenceDataStoreFactory
import androidx.datastore.preferences.core.Preferences
import androidx.datastore.preferences.preferencesDataStoreFile
import java.util.concurrent.ConcurrentHashMap

/**
 * 三个 DataStore 文件的统一入口。
 *
 * 同一个文件只能有一个 DataStore 实例（否则 DataStore 会抛
 * `IllegalStateException: There are multiple DataStores active for the same file`），
 * 因此这里按文件路径缓存实例。
 */
object FluxDataStores {

    const val FILE_APP = "flux_app"
    const val FILE_SESSION = "flux_session"
    const val ACCOUNT_FILE_PREFIX = "flux_account_"

    fun accountFileName(accountHash: String): String = "$ACCOUNT_FILE_PREFIX$accountHash"

    fun app(context: Context): AppPreferencesStore =
        AppPreferencesStore(instance(context, FILE_APP))

    fun session(context: Context): SessionPreferencesStore =
        SessionPreferencesStore(instance(context, FILE_SESSION))

    fun account(context: Context, accountHash: String): AccountPreferencesStore =
        AccountPreferencesStore(instance(context, accountFileName(accountHash)), accountHash)

    private val stores = ConcurrentHashMap<String, DataStore<Preferences>>()

    private fun instance(context: Context, fileName: String): DataStore<Preferences> {
        val appContext = context.applicationContext
        return stores.getOrPut(appContext.preferencesDataStoreFile(fileName).absolutePath) {
            PreferenceDataStoreFactory.create(
                produceFile = { appContext.preferencesDataStoreFile(fileName) },
            )
        }
    }
}
