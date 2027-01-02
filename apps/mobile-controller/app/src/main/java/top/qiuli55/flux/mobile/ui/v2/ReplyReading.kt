package top.qiuli55.flux.mobile.ui.v2

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.os.Handler
import android.os.Looper
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.speech.tts.Voice
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalLifecycleOwner
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.LifecycleEventObserver
import java.util.Locale

private const val ENGINE_UNAVAILABLE = "暂时无法朗读，请检查系统的文字转语音设置"
private const val VOICE_MISSING = "请先在系统的文字转语音设置里安装对应的离线语音"
private const val AUDIO_UNAVAILABLE = "当前无法播放声音，请稍后再试"

// No transcript goes to the task API. Use only an installed voice advertised as offline.
// Never call setLanguage(), which may select a network voice or trigger a download.
internal fun replyVoice(voices: Set<Voice>, text: String, locale: Locale): Voice? {
    val preferred = when {
        text.any { it in '\u3400'..'\u9fff' } -> if (locale.language == "zh") locale else Locale.SIMPLIFIED_CHINESE
        text.any { it in 'A'..'Z' || it in 'a'..'z' } && locale.language == "zh" -> Locale.US
        else -> locale
    }
    return voices.asSequence().filter {
        it.locale.language == preferred.language && !it.isNetworkConnectionRequired &&
            it.features?.contains(TextToSpeech.Engine.KEY_FEATURE_NOT_INSTALLED) != true
    }.maxWithOrNull(compareBy<Voice> { it.locale.country == preferred.country }.thenBy { it.quality })
}

// Keep punctuation and all text, including paired UTF-16 characters. Prefer a pause
// near the end, but a long code line must make progress even without punctuation.
internal fun readingChunks(text: String, limit: Int): List<String> = buildList {
    require(limit >= 2)
    var start = 0
    while (start < text.length) {
        var end = minOf(start + limit, text.length)
        if (end < text.length) {
            if (text[end].isLowSurrogate() && text[end - 1].isHighSurrogate()) end--
            val pause = (end - 1 downTo start + limit / 2).firstOrNull { text[it] in "。！？；.!?;\n" }
            if (pause != null) end = pause + 1
        }
        add(text.substring(start, end))
        start = end
    }
}

/** One speaker per explicit play. Closing a speaker never calls any task control. */
internal interface ReplySpeaker {
    fun start(text: String, finish: (String?) -> Unit)
    fun close()
}

internal val LocalReplySpeaker = staticCompositionLocalOf<(Context) -> ReplySpeaker> { ::SystemReplySpeaker }

internal class ReplyReading(private val create: () -> ReplySpeaker) {
    private var active by mutableStateOf<ReplySpeaker?>(null)
    val playing get() = active != null
    var error by mutableStateOf<String?>(null)
        private set

    fun play(text: String) {
        if (playing || text.isBlank()) return
        error = null
        try {
            val speaker = create()
            active = speaker
            speaker.start(text) { reason ->
                if (active === speaker) {
                    stop()
                    error = reason
                }
            }
        } catch (_: RuntimeException) {
            stop()
            error = ENGINE_UNAVAILABLE
        }
    }

    fun stop() {
        val previous = active
        active = null
        error = null
        previous?.close()
    }
}

@Composable
internal fun rememberReplyReading(owner: Any?): ReplyReading {
    val app = LocalContext.current.applicationContext
    val factory = LocalReplySpeaker.current
    val lifecycle = LocalLifecycleOwner.current.lifecycle
    val reader = remember(owner, app, factory, lifecycle) { ReplyReading { factory(app) } }
    DisposableEffect(reader) {
        val observer = LifecycleEventObserver { _, event ->
            if (event == Lifecycle.Event.ON_PAUSE || event == Lifecycle.Event.ON_STOP ||
                event == Lifecycle.Event.ON_DESTROY
            ) reader.stop()
        }
        lifecycle.addObserver(observer)
        onDispose {
            lifecycle.removeObserver(observer)
            reader.stop()
        }
    }
    // Playback is initiated only by a tap, never on recomposition or lifecycle resume.
    return reader
}

private class SystemReplySpeaker(private val app: Context) : ReplySpeaker {
    private val main = Handler(Looper.getMainLooper())
    private val audio = app.getSystemService(AudioManager::class.java)
    private val attributes = AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA)
        .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build()
    private val focus = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
        .setAudioAttributes(attributes).setWillPauseWhenDucked(true)
        .setOnAudioFocusChangeListener({ change ->
            if (change < 0) complete(null)
        }, main).build()
    private var held = false
    private var tts: TextToSpeech? = null
    private var finish: ((String?) -> Unit)? = null
    private var parts = emptyList<String>()
    private var index = 0
    private val timeout = Runnable { complete(ENGINE_UNAVAILABLE) }

    override fun start(text: String, finish: (String?) -> Unit) {
        this.finish = finish
        main.postDelayed(timeout, 10_000)
        tts = TextToSpeech(app) { status ->
            // Some engines report failure before the constructor returns.
            main.post {
                val engine = tts ?: return@post
                if (status != TextToSpeech.SUCCESS) complete(ENGINE_UNAVAILABLE)
                else try {
                    ready(engine, text)
                } catch (_: RuntimeException) {
                    complete(ENGINE_UNAVAILABLE)
                }
            }
        }
    }

    private fun ready(engine: TextToSpeech, text: String) {
        val voice = replyVoice(engine.voices.orEmpty(), text, Locale.getDefault())
        if (voice == null || engine.setVoice(voice) != TextToSpeech.SUCCESS ||
            engine.voice?.let { it.name == voice.name && !it.isNetworkConnectionRequired } != true
        ) return complete(VOICE_MISSING)
        if (engine.setAudioAttributes(attributes) != TextToSpeech.SUCCESS ||
            engine.setOnUtteranceProgressListener(listener) != TextToSpeech.SUCCESS
        ) return complete(ENGINE_UNAVAILABLE)
        held = audio?.requestAudioFocus(focus) == AudioManager.AUDIOFOCUS_REQUEST_GRANTED
        if (!held) return complete(AUDIO_UNAVAILABLE)
        parts = readingChunks(text, minOf(420, TextToSpeech.getMaxSpeechInputLength()))
        speakNext()
    }

    private fun speakNext() {
        val engine = tts ?: return
        main.removeCallbacks(timeout)
        while (index < parts.size && parts[index].isBlank()) index++
        if (index == parts.size) return complete(null)
        main.postDelayed(timeout, 240_000)
        try {
            if (engine.speak(parts[index], TextToSpeech.QUEUE_FLUSH, null, index.toString()) != TextToSpeech.SUCCESS) {
                complete(ENGINE_UNAVAILABLE)
            }
        } catch (_: RuntimeException) {
            complete(ENGINE_UNAVAILABLE)
        }
    }

    private val listener = object : UtteranceProgressListener() {
        override fun onStart(utteranceId: String?) = Unit
        override fun onDone(utteranceId: String?) {
            main.post {
                if (tts != null && utteranceId == index.toString()) {
                    index++
                    speakNext()
                }
            }
        }
        @Deprecated("Framework callback for older engines")
        override fun onError(utteranceId: String?) = fail(utteranceId)
        override fun onError(utteranceId: String?, errorCode: Int) = fail(utteranceId)
        override fun onStop(utteranceId: String?, interrupted: Boolean) = fail(utteranceId)
        private fun fail(id: String?) {
            main.post { if (id == index.toString()) complete(ENGINE_UNAVAILABLE) }
        }
    }

    private fun complete(reason: String?) {
        finish?.invoke(reason)
    }

    override fun close() {
        finish = null
        main.removeCallbacks(timeout)
        val engine = tts
        tts = null
        parts = emptyList()
        runCatching { engine?.stop() }
        runCatching { engine?.shutdown() }
        if (held) runCatching { audio?.abandonAudioFocusRequest(focus) }
        held = false
    }
}
