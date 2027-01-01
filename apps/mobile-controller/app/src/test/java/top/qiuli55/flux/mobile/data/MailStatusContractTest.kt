package top.qiuli55.flux.mobile.data

import kotlinx.coroutines.runBlocking
import kotlinx.serialization.SerializationException
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class MailStatusContractTest {
    @Test fun registrationIsIndependentFromDeliveryAndHandlesOlderClouds() {
        MockWebServer().use { server ->
            val api = CloudApi(server.url("/").toString())
            for ((body, expected) in listOf(
                """{"enabled":true,"registration_enabled":false}""" to MailStatus(true, false),
                """{"enabled":false,"registration_enabled":true}""" to MailStatus(false, true),
                """{"enabled":false}""" to MailStatus(false, true),
            )) {
                server.enqueue(MockResponse().setBody(body))
                assertEquals(expected, runBlocking { api.mailStatus() })
                val request = server.takeRequest()
                assertEquals("GET", request.method)
                assertEquals("/api/auth/mail-status?include_registration=true", request.path)
                assertNull(request.getHeader("Authorization"))
            }
            server.enqueue(MockResponse().setBody("""{"registration_enabled":true}"""))
            val failure = runCatching { runBlocking { api.mailStatus() } }.exceptionOrNull()
            assertTrue("A malformed reply must not permit registration without verification", failure is SerializationException)
        }
    }
}
