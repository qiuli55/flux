package top.qiuli55.flux.mobile.core.network.dto

import java.io.File
import kotlinx.serialization.decodeFromString
import kotlinx.serialization.encodeToString
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import top.qiuli55.flux.mobile.core.network.dto.auth.AuthTokenResponseDto
import top.qiuli55.flux.mobile.core.network.dto.device.DeviceDto
import top.qiuli55.flux.mobile.core.network.dto.device.DevicePlatform
import top.qiuli55.flux.mobile.core.network.dto.device.DeviceStatus
import top.qiuli55.flux.mobile.core.network.dto.execution.ExecutionSnapshotDto
import top.qiuli55.flux.mobile.core.network.dto.execution.ThinkingLevel
import top.qiuli55.flux.mobile.core.network.dto.message.MessageDto
import top.qiuli55.flux.mobile.core.network.dto.message.MessageKind
import top.qiuli55.flux.mobile.core.network.dto.message.MessageRole
import top.qiuli55.flux.mobile.core.network.dto.message.TaskEventDto
import top.qiuli55.flux.mobile.core.network.dto.message.TaskEventType
import top.qiuli55.flux.mobile.core.network.dto.presence.ComputerPresenceDto
import top.qiuli55.flux.mobile.core.network.dto.presence.PresenceSource
import top.qiuli55.flux.mobile.core.network.dto.presence.PresenceState
import top.qiuli55.flux.mobile.core.network.dto.queue.QueuedTaskDto
import top.qiuli55.flux.mobile.core.network.dto.queue.QueuedTaskKind
import top.qiuli55.flux.mobile.core.network.dto.queue.QueuedTaskState
import top.qiuli55.flux.mobile.core.network.dto.task.CreateTaskRequestDto
import top.qiuli55.flux.mobile.core.network.dto.task.SendMessageRequestDto
import top.qiuli55.flux.mobile.core.network.dto.task.TaskDto
import top.qiuli55.flux.mobile.core.network.dto.task.TaskLiveness
import top.qiuli55.flux.mobile.core.network.dto.task.TaskOrigin
import top.qiuli55.flux.mobile.core.network.dto.task.TaskStatus
import top.qiuli55.flux.mobile.core.network.protocol.FluxJson

class DtoSerializationTest {

    @Test
    fun `解码账号服务会话响应`() {
        val body = """
            {
              "access_token": "eyJ...",
              "refresh_token": "rt_...",
              "expires_in": 1800,
              "user": {"id": 42, "email": "lin@example.com", "username": "lin", "display_name": "林原"}
            }
        """.trimIndent()

        val dto = FluxJson.default.decodeFromString<AuthTokenResponseDto>(body)

        assertEquals("eyJ...", dto.accessToken)
        assertEquals("rt_...", dto.refreshToken)
        assertEquals(1800, dto.expiresIn)
        assertEquals(42, dto.user.id)
        assertEquals("林原", dto.user.displayName)
    }

    @Test
    fun `设备枚举未知值落入 Unknown`() {
        val body = """
            [
              {"device_id":"d1","name":"台式机","platform":"windows","version":"1.0",
               "status":"online","last_seen_at":"2026-12-01T00:00:00Z"},
              {"device_id":"d2","name":"笔记本","platform":"haiku","status":"sleeping"}
            ]
        """.trimIndent()

        val devices = FluxJson.default.decodeFromString<List<DeviceDto>>(body)

        assertEquals(DeviceStatus.Online, devices[0].status)
        assertEquals(DevicePlatform.Windows, devices[0].platform)
        assertEquals(DevicePlatform.Unknown("haiku"), devices[1].platform)
        assertEquals(DeviceStatus.Unknown("sleeping"), devices[1].status)
        assertNull(devices[1].lastSeenAt)
    }

    @Test
    fun `任务投影未知枚举与扩展字段`() {
        val body = """
            {
              "id":"t1",
              "description":"整理访谈",
              "status":"paused",
              "origin":"assistant",
              "liveness":"sleepy",
              "state_version":7,
              "last_message_preview":"…",
              "execution":{"agent":"claude","source_id":"key:a1","model":"m","thinking":"max"},
              "unknown_field":1
            }
        """.trimIndent()

        val task = FluxJson.default.decodeFromString<TaskDto>(body)

        assertEquals(TaskStatus.Unknown("paused"), task.status)
        assertEquals(TaskLiveness.Unknown("sleepy"), task.liveness)
        assertEquals(TaskOrigin.Assistant, task.origin)
        assertEquals(7L, task.stateVersion)
        assertEquals(ThinkingLevel.Unknown("max"), task.execution?.thinking)
    }

    @Test
    fun `消息与事件枚举未知值不崩溃`() {
        val message = FluxJson.default.decodeFromString<MessageDto>(
            """{"id":"m1","task_id":"t1","seq":3,"role":"user","kind":"voice","content":"x"}""",
        )
        assertEquals(MessageRole.User, message.role)
        assertEquals(MessageKind.Unknown("voice"), message.kind)

        val event = FluxJson.default.decodeFromString<TaskEventDto>(
            """{"seq":12,"type":"assistant_delta","data":{"text":"已经"}}""",
        )
        assertEquals(12, event.seq)
        assertEquals(TaskEventType.AssistantDelta, event.type)
        val data = event.data as kotlinx.serialization.json.JsonObject
        assertEquals(
            "已经",
            (data["text"] as kotlinx.serialization.json.JsonPrimitive).content,
        )

        val unknown = FluxJson.default.decodeFromString<TaskEventDto>(
            """{"seq":13,"type":"new_event","data":{}}""",
        )
        assertEquals(TaskEventType.Unknown("new_event"), unknown.type)
    }

    @Test
    fun `发送消息请求使用 snake_case 且省略 null`() {
        val uuid = "3fa85f64-5717-4c2f-b3dd-2c963f66afa6"
        val dto = SendMessageRequestDto(
            content = "你好",
            clientMessageId = uuid,
            execution = ExecutionSnapshotDto(agent = "claude", thinking = ThinkingLevel.High),
        )

        val text = FluxJson.default.encodeToString(SendMessageRequestDto.serializer(), dto)

        assertTrue(text.contains("\"client_message_id\":\"$uuid\""))
        assertTrue(text.contains("\"thinking\":\"high\""))
        assertFalse(text.contains("source_id"))
        assertFalse(text.contains("model"))
    }

    @Test
    fun `新建对话请求省略未传字段`() {
        val dto = CreateTaskRequestDto(description = "首条消息")

        val text = FluxJson.default.encodeToString(CreateTaskRequestDto.serializer(), dto)

        assertTrue(text.contains("\"description\":\"首条消息\""))
        // 默认值不序列化：origin=chat、start=true、空附件列表都交给服务端默认。
        assertFalse(text.contains("origin"))
        assertFalse(text.contains("start"))
        assertFalse(text.contains("client_message_id"))
        assertFalse(text.contains("attachment_ids"))
    }

    @Test
    fun `电脑在线状态与排队任务占位 DTO`() {
        val presence = FluxJson.default.decodeFromString<ComputerPresenceDto>(
            """{"device_id":"d1","state":"online","last_seen_at":"2026-12-01T00:00:00Z","source":"relay_probe"}""",
        )
        assertEquals(PresenceState.Online, presence.state)
        assertEquals(PresenceSource.RelayProbe, presence.source)

        val unknownPresence = FluxJson.default.decodeFromString<ComputerPresenceDto>(
            """{"device_id":"d1","state":"sleeping"}""",
        )
        assertEquals(PresenceState.Unknown("sleeping"), unknownPresence.state)

        val queued = FluxJson.default.decodeFromString<QueuedTaskDto>(
            """
                {"queue_id":"q1","kind":"send_message","state":"queued","task_id":null,
                 "title":"排队中","client_message_id":"3fa85f64-5717-4c2f-b3dd-2c963f66afa6",
                 "created_at":"2026-12-01T00:00:00Z","updated_at":"2026-12-01T00:00:00Z"}
            """.trimIndent(),
        )
        assertEquals(QueuedTaskKind.SendMessage, queued.kind)
        assertEquals(QueuedTaskState.Queued, queued.state)
        assertNull(queued.taskId)
        assertEquals("排队中", queued.title)
    }

    @Test
    fun `账号与设备 DTO 不含密钥明文字段`() {
        val forbidden = listOf("api_key", "apiKey", "secret", "private_key", "privateKey")
        val dtoRoot = File("src/main/kotlin/top/qiuli55/flux/mobile/core/network/dto")
        listOf("auth", "device").forEach { domain ->
            File(dtoRoot, domain).walkTopDown()
                .filter { it.isFile && it.extension == "kt" }
                .forEach { file ->
                    val text = file.readText()
                    forbidden.forEach { name ->
                        assertFalse("${file.path} 出现密钥明文字段 $name", text.contains(name))
                    }
                }
        }
    }
}
