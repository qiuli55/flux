package top.qiuli55.flux.mobile.data

import android.net.Uri
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.serialization.Serializable
import kotlinx.serialization.SerialName
import kotlinx.serialization.json.Json

@Serializable
data class PairedBotTarget(val id: String, val alias: String, val verified: Boolean = false)

@Serializable
data class BotLink(
    @SerialName("link_ref") val linkRef: String,
    @SerialName("bot_target") val botTarget: PairedBotTarget,
    val fields: List<String> = emptyList(),
    @SerialName("expires_at") val expiresAt: String = "",
    val invite: String? = null,
)

@Serializable
data class FluxResolvedTask(
    @SerialName("task_id") val taskId: String,
    val title: String,
    val status: String,
    @SerialName("source_revision") val sourceRevision: Long,
    val checks: FluxResolvedChecks? = null,
    val summary: String? = null,
)

@Serializable
data class FluxResolvedChecks(val passed: Int, val total: Int)

object FluxWorkLinkBus {
    private val references = MutableSharedFlow<String>(extraBufferCapacity = 1)
    val events = references.asSharedFlow()

    fun publish(uri: Uri?) {
        if (uri?.scheme != "flux" || uri.host != "work" || uri.path != "/open") return
        uri.getQueryParameter("ref")?.takeIf { it.isNotBlank() }?.let(references::tryEmit)
    }

    fun peek(): String? = references.replayCache.lastOrNull()
}

private val linkJson = Json { ignoreUnknownKeys = true }

fun parseBotLinkTarget(value: String): PairedBotTarget =
    linkJson.decodeFromString(PairedBotTarget.serializer(), value)

fun parseResolvedTask(value: String): FluxResolvedTask =
    linkJson.decodeFromString(FluxResolvedTask.serializer(), value)
