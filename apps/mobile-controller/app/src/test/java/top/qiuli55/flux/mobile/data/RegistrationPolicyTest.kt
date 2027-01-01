package top.qiuli55.flux.mobile.data

import kotlinx.coroutines.runBlocking
import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class RegistrationPolicyTest {
    @Test
    fun policyProbeKeepsLegacySupportAndNeverSendsCredentials() = runBlocking {
        MockWebServer().use { server ->
            val api = CloudApi(server.url("/").toString())
            server.enqueue(MockResponse().setBody("""{"enabled":true,"registration_enabled":false}"""))
            server.enqueue(MockResponse().setBody("""{"enabled":false}"""))
            server.enqueue(MockResponse().setBody("""{}"""))
            assertEquals(MailStatus(true, false), api.mailStatus())
            val request = server.takeRequest()
            assertEquals("/api/auth/mail-status?include_registration=true", request.path)
            assertNull(request.getHeader("Authorization"))
            assertEquals(MailStatus(false, true), api.mailStatus())
            assertTrue(runCatching { api.mailStatus() }.isFailure)
        }
    }
}
