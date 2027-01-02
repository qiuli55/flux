package top.qiuli55.flux.mobile.core.model

import java.time.Instant
import org.junit.Assert.assertEquals
import org.junit.Test

class ConversationTest {

    private fun conversation(
        status: Known<TaskStatus>,
        liveness: Known<Liveness>? = null,
        runStatus: Known<RunStatus>? = null,
    ) = Conversation(
        taskId = TaskId("t1"),
        deviceId = DeviceId("d1"),
        origin = ConversationOrigin.CHAT,
        title = "标题",
        description = "",
        status = status,
        liveness = liveness,
        stateVersion = null,
        runId = null,
        runStatus = runStatus,
        lastProgressAt = null,
        execution = null,
        pendingExecution = null,
        lastMessagePreview = null,
        createdAt = Instant.EPOCH,
        updatedAt = Instant.EPOCH,
        fetchedAt = Instant.EPOCH,
        stateCheckFailedAt = null,
    )

    @Test
    fun `运行中状态映射为 RUNNING`() {
        assertEquals(
            ConversationState.RUNNING,
            conversation(Known.Value(TaskStatus.RUNNING)).productState(),
        )
    }

    @Test
    fun `服务端 liveness 优先于状态`() {
        assertEquals(
            ConversationState.POSSIBLY_STALLED,
            conversation(
                Known.Value(TaskStatus.RUNNING),
                liveness = Known.Value(Liveness.POSSIBLY_STALLED),
            ).productState(),
        )
        assertEquals(
            ConversationState.STOPPING,
            conversation(
                Known.Value(TaskStatus.RUNNING),
                liveness = Known.Value(Liveness.STOPPING),
            ).productState(),
        )
    }

    @Test
    fun `终态映射`() {
        assertEquals(
            ConversationState.COMPLETED,
            conversation(Known.Value(TaskStatus.COMPLETED)).productState(),
        )
        assertEquals(
            ConversationState.STOPPED,
            conversation(Known.Value(TaskStatus.CANCELLED)).productState(),
        )
        assertEquals(
            ConversationState.FAILED,
            conversation(Known.Value(TaskStatus.FAILED)).productState(),
        )
        assertEquals(
            ConversationState.IDLE,
            conversation(Known.Value(TaskStatus.PENDING)).productState(),
        )
    }

    @Test
    fun `未知服务端状态映射为 STATE_UNKNOWN`() {
        assertEquals(
            ConversationState.STATE_UNKNOWN,
            conversation(Known.Unknown("new_status")).productState(),
        )
    }

    @Test
    fun `run 取消中映射为 STOPPING`() {
        assertEquals(
            ConversationState.STOPPING,
            conversation(
                Known.Value(TaskStatus.RUNNING),
                runStatus = Known.Value(RunStatus.CANCELLING),
            ).productState(),
        )
    }
}
