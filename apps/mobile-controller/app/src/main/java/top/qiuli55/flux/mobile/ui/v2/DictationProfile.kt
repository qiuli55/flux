package top.qiuli55.flux.mobile.ui.v2

import android.content.Context
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.platform.LocalContext
import java.security.MessageDigest
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import top.qiuli55.flux.mobile.data.AccountSession

internal val LocalDictationProfile = staticCompositionLocalOf<DictationProfile?> { null }

// The same signed-in account may use a term on more than one connected computer.
// Never use the access token, device label or display name as a durable identity.
internal fun dictationOwner(account: AccountSession?): String? {
    if (account == null || !account.isSignedIn || account.username.isBlank() || account.cloudUrl.isBlank()) return null
    val identity = account.cloudUrl.trimEnd('/') + "\n" + account.username
    return MessageDigest.getInstance("SHA-256").digest(identity.toByteArray()).joinToString("") { "%02x".format(it) }
}

internal class DictationProfile(
    initial: DictationOptions = DictationOptions(),
    private val persist: ((DictationOptions) -> Unit)? = null,
) {
    val persistent get() = persist != null
    var options by mutableStateOf(initial)
        private set

    fun save(next: DictationOptions): Boolean {
        if (next.terms.size > MAX_PERSONAL_TERMS ||
            next.terms.indices.any { next.terms[it].errorWith(next.terms.take(it)) != null }
        ) return false
        return try {
            persist?.invoke(next)
            options = next
            true
        } catch (_: RuntimeException) {
            false
        }
    }

    companion object {
        private fun decode(raw: String): DictationOptions {
            require(raw.length <= 16_384)
            val json = JSONObject(raw)
            val rows = json.getJSONArray("words")
            require(rows.length() <= MAX_PERSONAL_TERMS)
            val terms = buildList {
                for (i in 0 until rows.length()) {
                    val row = rows.getJSONArray(i)
                    val term = DictationTerm(row.getString(0), row.getString(1))
                    if (term.errorWith(this) == null) add(term)
                }
            }
            return DictationOptions(terms, json.optBoolean("bilingual", false))
        }

        private fun encode(options: DictationOptions): String {
            val words = JSONArray()
            options.terms.forEach { words.put(JSONArray().put(it.spelling).put(it.heard)) }
            return JSONObject().put("words", words).put("bilingual", options.switchLanguages).toString()
        }

        fun read(context: Context, owner: String?): DictationProfile {
            if (owner == null) return DictationProfile()
            val prefs = context.applicationContext.getSharedPreferences("flux_dictation", Context.MODE_PRIVATE)
            val key = "words_v1_$owner"
            val initial = runCatching { prefs.getString(key, null)?.let { decode(it) } }.getOrNull()
            return DictationProfile(initial ?: DictationOptions()) { options ->
                val edit = prefs.edit()
                if (options == DictationOptions()) edit.remove(key) else edit.putString(key, encode(options))
                edit.apply()
            }
        }
    }
}

@Composable
internal fun rememberDictationProfile(account: AccountSession?, workspace: Any): DictationProfile? {
    val context = LocalContext.current.applicationContext
    val owner = remember(account?.cloudUrl, account?.username, account?.isSignedIn) { dictationOwner(account) }
    // A manual connection has no reliable account key. Its entries live only
    // while this workspace is open, including when two nodes have the same label.
    var profile by remember(owner, workspace) { mutableStateOf<DictationProfile?>(null) }
    LaunchedEffect(owner, workspace) {
        profile = withContext(Dispatchers.IO) {
            try {
                DictationProfile.read(context, owner)
            } catch (_: RuntimeException) {
                DictationProfile()
            }
        }
    }
    return profile
}
