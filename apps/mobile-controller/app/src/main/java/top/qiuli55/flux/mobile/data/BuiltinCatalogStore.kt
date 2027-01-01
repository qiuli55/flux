package top.qiuli55.flux.mobile.data

import kotlinx.serialization.Serializable
import kotlinx.serialization.encodeToString
import kotlinx.serialization.json.Json

/**
 * 仅供展示。scope 由调用方按账号、设备与运行时生成，读写应在 IO 线程进行。
 * 当前授权仍需由账号云状态过滤，发送前照常申请单次授权。
 */
object BuiltinCatalogStore {
    private val cache: BuiltinCatalogCache?
        get() = try {
            FluxEnv.settings.builtinCatalog
        } catch (_: UninitializedPropertyAccessException) {
            null
        }

    fun read(scope: String): List<BuiltinOffer> = cache?.read(scope).orEmpty()

    fun write(scope: String, offers: List<BuiltinOffer>) {
        cache?.write(scope, offers)
    }

    fun clearAll() {
        cache?.clearAll()
    }
}

/** 一个加密快照，按最近写入排序。读取不续期，异常时丢弃，可由目录请求重建。 */
internal class BuiltinCatalogCache(
    private val load: () -> String?,
    private val save: (String?) -> Unit,
    private val clock: () -> Long = System::currentTimeMillis,
) {
    @Serializable
    private data class Entry(val scope: String, val savedAt: Long, val offers: List<BuiltinOffer>)

    @Synchronized
    fun read(scope: String): List<BuiltinOffer> {
        if (!SCOPE.matches(scope)) return emptyList()
        return entries(clock()).firstOrNull { it.scope == scope }?.offers.orEmpty()
    }

    @Synchronized
    fun write(scope: String, offers: List<BuiltinOffer>) {
        if (!SCOPE.matches(scope)) return
        val now = clock()
        val next = entries(now).filterNot { it.scope == scope }.toMutableList()
        if (valid(offers)) next.add(0, Entry(scope, now, offers))
        persist(next.take(MAX_SCOPES))
    }

    @Synchronized
    fun clearAll() {
        try {
            save(null)
        } catch (_: Exception) {
            // 目录缓存不可用时不影响账号退出。
        }
    }

    private fun entries(now: Long): List<Entry> {
        try {
            val raw = load() ?: return emptyList()
            require(raw.length <= MAX_CHARS)
            val all = Json.decodeFromString<List<Entry>>(raw)
            require(all.size <= MAX_SCOPES)
            val fresh = all.filter {
                it.savedAt > now - TTL_MS && it.savedAt <= now && SCOPE.matches(it.scope) && valid(it.offers)
            }
            if (fresh.size != all.size) persist(fresh)
            return fresh
        } catch (_: Exception) {
            clearAll()
            return emptyList()
        }
    }

    private fun persist(entries: List<Entry>) {
        try {
            var retained = entries
            while (retained.isNotEmpty()) {
                val raw = Json.encodeToString(retained)
                if (raw.length <= MAX_CHARS) {
                    save(raw)
                    return
                }
                retained = retained.dropLast(1)
            }
            clearAll()
        } catch (_: Exception) {
            clearAll()
        }
    }

    private fun valid(offers: List<BuiltinOffer>): Boolean =
        offers.size in 1..MAX_OFFERS && offers.all {
            it.model.length <= 256 && it.model.isNotBlank() &&
                it.offer.length in 4..256 && it.offer.startsWith("na_") &&
                it.version.length <= 128 && it.version.isNotBlank() && it.label.length <= 256
        } && offers.distinctBy { it.model }.size == offers.size

    private companion object {
        val SCOPE = Regex("[a-f0-9]{64}")
        const val TTL_MS = 24 * 60 * 60 * 1000L
        const val MAX_SCOPES = 12
        const val MAX_OFFERS = 128
        const val MAX_CHARS = 128 * 1024
    }
}
