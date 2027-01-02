package top.qiuli55.flux.mobile.ui.v2

import android.app.Application
import android.media.AudioAttributes
import android.media.AudioManager
import android.os.Bundle
import android.os.Looper
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import android.speech.tts.Voice
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.test.ext.junit.runners.AndroidJUnit4
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.Shadows.shadowOf
import org.robolectric.annotation.Config
import org.robolectric.annotation.Implementation
import org.robolectric.annotation.Implements
import org.robolectric.shadows.ShadowTextToSpeech
import org.robolectric.shadow.api.Shadow
import org.robolectric.RuntimeEnvironment
import java.time.Duration
import java.util.Locale

// Only the Android engine boundary is a fixture. The application creates its normal SystemReplySpeaker.
@Implements(TextToSpeech::class)
class ControlledSpeechEngine : ShadowTextToSpeech() {
    val calls = mutableListOf<Pair<String, String>>()
    var chosen: Voice? = null
    var progress: UtteranceProgressListener? = null
    var altered = false
    @Implementation
    public override fun setVoice(voice: Voice): Int {
        chosen = voice
        return TextToSpeech.SUCCESS
    }
    @Implementation fun getVoice(): Voice? = if (!altered) chosen else net
    @Implementation fun setAudioAttributes(attributes: AudioAttributes): Int {
        check(attributes.contentType == AudioAttributes.CONTENT_TYPE_SPEECH)
        return TextToSpeech.SUCCESS
    }
    @Implementation fun setOnUtteranceProgressListener(listener: UtteranceProgressListener): Int {
        progress = listener
        return TextToSpeech.SUCCESS
    }
    @Implementation
    public override fun speak(t: CharSequence, mode: Int, p: Bundle?, id: String): Int {
        calls.add(id to t.toString())
        return TextToSpeech.SUCCESS
    }
    companion object {
        val net get() = Voice("internet", Locale.SIMPLIFIED_CHINESE, Voice.QUALITY_VERY_HIGH, 100, true, emptySet())
        val local get() = Voice("local", Locale.SIMPLIFIED_CHINESE, Voice.QUALITY_NORMAL, 100, false, emptySet())
    }
}

@RunWith(AndroidJUnit4::class)
@Config(sdk = [33], application = Application::class, shadows = [ControlledSpeechEngine::class])
class SystemReplySpeakerTest {
    @get:Rule val rule = createComposeRule()
    private lateinit var reading: ReplyReading
    private val focus get() = shadowOf(RuntimeEnvironment.getApplication().getSystemService(AudioManager::class.java))
    private val looper get() = shadowOf(Looper.getMainLooper())
    private val text = "第一句是一段话。" + "后续🔍".repeat(280) + "收尾。"
    @Before fun setUp() {
        ShadowTextToSpeech.reset()
        ShadowTextToSpeech.addVoice(ControlledSpeechEngine.net)
        rule.setContent { reading = rememberReplyReading("conversation") }
        rule.waitForIdle()
        assertFalse(reading.playing)
        assertNull(ShadowTextToSpeech.getLastTextToSpeechInstance())
    }
    private fun begin(offline: Boolean = true): ControlledSpeechEngine {
        if (offline) ShadowTextToSpeech.addVoice(ControlledSpeechEngine.local)
        reading.play(text)
        assertTrue(reading.playing)
        return Shadow.extract(ShadowTextToSpeech.getLastTextToSpeechInstance())
    }
    private fun ControlledSpeechEngine.init(status: Int = TextToSpeech.SUCCESS) {
        onInitListener.onInit(status)
        looper.idle()
    }

    @Test fun runsAllOfflineChunksOnlyInOrder() {
        val eng = begin()
        eng.init()
        assertTrue(reading.error, reading.playing)
        assertEquals("local", eng.chosen?.name)
        assertEquals(1, eng.calls.size)
        val parts = readingChunks(text, 420)
        for ((ix, part) in parts.withIndex()) {
            assertEquals(ix.toString() to part, eng.calls.single { it.first == ix.toString() })
            repeat(2) { eng.progress!!.onDone(ix.toString()) }
            looper.idle()
        }
        assertEquals(text, eng.calls.joinToString("") { it.second })
        assertFalse(reading.playing)
        assertNull(reading.error)
        assertTrue(eng.isStopped && eng.isShutdown)
        assertNotNull(focus.lastAbandonedAudioFocusRequest)
    }

    @Test fun noInstalledVoiceGivesHelpNoSpeech() {
        val eng = begin(false)
        eng.init()
        assertFalse(reading.playing)
        assertTrue(reading.error.orEmpty().contains("离线"))
        assertTrue(eng.calls.isEmpty() && eng.isShutdown)
    }

    @Test fun engineSubstitutingInternetVoiceIsRefused() {
        val eng = begin()
        eng.altered = true
        eng.init()
        assertTrue(reading.error.orEmpty().contains("离线"))
        assertTrue(eng.calls.isEmpty() && eng.isShutdown)
    }

    @Test fun unavailableAudioFocusDoesNotSpeak() {
        focus.setNextFocusRequestResponse(AudioManager.AUDIOFOCUS_REQUEST_FAILED)
        val eng = begin()
        eng.init()
        assertTrue(reading.error.orEmpty().contains("声音"))
        assertTrue(eng.calls.isEmpty() && eng.isShutdown)
    }

    @Test fun lossOfFocusCancelsOnceWithNoAutomaticRestart() {
        val eng = begin()
        eng.init()
        val listener = focus.lastAudioFocusRequest.listener
        listener.onAudioFocusChange(AudioManager.AUDIOFOCUS_LOSS_TRANSIENT)
        assertTrue(eng.isShutdown)
        assertFalse(reading.playing)
        listener.onAudioFocusChange(AudioManager.AUDIOFOCUS_GAIN)
        eng.progress!!.onDone("0")
        looper.idle()
        assertFalse(reading.playing)
        assertEquals(1, eng.calls.size)
    }

    @Test fun stopWhileEngineStartsIgnoresLateCallbacks() {
        val first = begin()
        reading.stop()
        val second = begin()
        first.init()
        second.init()
        assertTrue(first.calls.isEmpty() && first.isShutdown)
        assertTrue(reading.playing)
        assertEquals(1, second.calls.size)
        second.progress!!.onError("0", TextToSpeech.ERROR)
        looper.idle()
        assertFalse(reading.playing)
        assertNotNull(reading.error)
        assertTrue(second.isShutdown)
    }

    @Test fun failedOrSilentInitializationTimesOutWithoutSpeaking() {
        val first = begin()
        first.init(TextToSpeech.ERROR)
        assertFalse(reading.playing)
        assertNotNull(reading.error)
        val second = begin()
        looper.idleFor(Duration.ofSeconds(11))
        assertFalse(reading.playing)
        assertNotNull(reading.error)
        second.init()
        assertTrue(second.calls.isEmpty() && second.isShutdown)
    }

    @Test fun unresponsiveEngineReleasesAudioFocus() {
        val eng = begin()
        eng.init()
        looper.idleFor(Duration.ofSeconds(241))
        assertFalse(reading.playing)
        assertNotNull(reading.error)
        assertTrue(eng.isShutdown)
        assertNotNull(focus.lastAbandonedAudioFocusRequest)
    }
}
