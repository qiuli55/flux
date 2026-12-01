package top.qiuli55.flux.mobile.core.network.dto

import kotlinx.serialization.decodeFromString
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import top.qiuli55.flux.mobile.core.common.Outcome
import top.qiuli55.flux.mobile.core.network.dto.auth.AuthTokenResponseDto
import top.qiuli55.flux.mobile.core.network.dto.device.DeviceDto
import top.qiuli55.flux.mobile.core.network.dto.device.DeviceStatus
import top.qiuli55.flux.mobile.core.network.dto.message.MessageDto
import top.qiuli55.flux.mobile.core.network.dto.message.MessageRole
import top.qiuli55.flux.mobile.core.network.dto.message.TaskEventDto
import top.qiuli55.flux.mobile.core.network.dto.message.TaskEventType
import top.qiuli55.flux.mobile.core.network.dto.task.TaskMutationResponseDto
import top.qiuli55.flux.mobile.core.network.dto.task.TaskStatus
import top.qiuli55.flux.mobile.core.network.protocol.ApiResponseDecoder
import top.qiuli55.flux.mobile.core.network.protocol.FluxJson
import top.qiuli55.flux.mobile.core.testing.fixture.ApiFixtures

class FixtureDecodingTest {

    @Test
    fun `解码发送消息响应样例`() {
        val body = ApiFixtures.fluxBackend("send-message-response.json")

        val decoded = (ApiResponseDecoder.decode<TaskMutationResponseDto>(200, body) as Outcome.Success).value

        assertEquals(TaskStatus.Running, decoded.data.task?.status)
        assertEquals(2, decoded.data.messages.size)
        assertEquals(MessageRole.User, decoded.data.messages[0].role)
        assertEquals(7, decoded.data.messages[0].seq)
        assertEquals("deepseek", decoded.metadata["provider"]?.toString()?.trim('"'))
    }

    @Test
    fun `解码消息列表样例与分页 metadata`() {
        val body = ApiFixtures.fluxBackend("messages-list.json")

        val decoded = (ApiResponseDecoder.decode<List<MessageDto>>(200, body) as Outcome.Success).value

        assertEquals(2, decoded.data.size)
        assertEquals(1, decoded.data.first().seq)
        assertEquals(MessageRole.Assistant, decoded.data[1].role)
        assertFalse(decoded.metadata["has_more"]?.toString()?.toBoolean() ?: true)
    }

    @Test
    fun `解码 SSE 事件样例`() {
        val body = ApiFixtures.fluxBackend("task-event.json")

        val event = FluxJson.default.decodeFromString<TaskEventDto>(body)

        assertEquals(12, event.seq)
        assertEquals(TaskEventType.AssistantDelta, event.type)
        assertTrue(event.data.toString().contains("已经"))
    }

    @Test
    fun `解码账号服务登录与续期样例`() {
        val login = ApiFixtures.accountService("login-token.json")
        val refreshed = ApiFixtures.accountService("token-refresh.json")

        val loginDto = (ApiResponseDecoder.decode<AuthTokenResponseDto>(200, login) as Outcome.Success).value.data
        val refreshedDto = (ApiResponseDecoder.decode<AuthTokenResponseDto>(200, refreshed) as Outcome.Success).value.data

        assertEquals("eyJ...", loginDto.accessToken)
        assertEquals(1800, loginDto.expiresIn)
        assertEquals("林原", loginDto.user.displayName)
        assertEquals("eyJ-refreshed...", refreshedDto.accessToken)
    }

    @Test
    fun `解码设备列表样例`() {
        val body = ApiFixtures.accountService("devices.json")

        val decoded = (ApiResponseDecoder.decode<List<DeviceDto>>(200, body) as Outcome.Success).value

        assertEquals(2, decoded.data.size)
        assertEquals(DeviceStatus.Online, decoded.data[0].status)
        assertEquals(DeviceStatus.Offline, decoded.data[1].status)
        assertNull(decoded.data[1].version)
        assertTrue(decoded.metadata.isEmpty())
    }
}
