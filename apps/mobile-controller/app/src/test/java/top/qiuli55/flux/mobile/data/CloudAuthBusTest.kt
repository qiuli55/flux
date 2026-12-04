package top.qiuli55.flux.mobile.data

import kotlinx.coroutines.flow.first
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withTimeout
import org.junit.Assert.assertEquals
import org.junit.Test

class CloudAuthBusTest {
    @Test
    fun `cold start delivers the OAuth redirect to the login screen`() = runBlocking {
        CloudAuthBus.publish("one-time-code")

        val code = withTimeout(1_000) { CloudAuthBus.codes.first() }
        assertEquals("one-time-code", code)
    }
}
