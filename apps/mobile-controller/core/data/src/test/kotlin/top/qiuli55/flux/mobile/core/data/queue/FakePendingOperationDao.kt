package top.qiuli55.flux.mobile.core.data.queue

import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.update
import top.qiuli55.flux.mobile.core.database.dao.PendingOperationDao
import top.qiuli55.flux.mobile.core.database.entity.PendingOperationEntity

/**
 * `PendingOperationDao` 的内存假实现。
 *
 * `pending_operations` 的 SQL 过滤/排序已在 `:core:database` 的 Robolectric 测试中验证；
 * 这里复现同样的过滤规则，用来测 `LocalQueuedTaskRepository` 的映射与取消逻辑。
 */
internal class FakePendingOperationDao : PendingOperationDao {

    private val items = MutableStateFlow<List<PendingOperationEntity>>(emptyList())

    override suspend fun upsert(operation: PendingOperationEntity) {
        items.update { list -> list.filterNot { it.operationId == operation.operationId } + operation }
    }

    override suspend fun upsertAll(operations: List<PendingOperationEntity>) {
        operations.forEach { upsert(it) }
    }

    override fun observeById(operationId: String): Flow<PendingOperationEntity?> =
        items.map { list -> list.firstOrNull { it.operationId == operationId } }

    override suspend fun getById(operationId: String): PendingOperationEntity? =
        items.value.firstOrNull { it.operationId == operationId }

    override fun observeAll(): Flow<List<PendingOperationEntity>> =
        items.map { list -> list.sortedBy { it.createdAt } }

    override fun observePendingMessages(): Flow<List<PendingOperationEntity>> = items.map { list ->
        list.filter { it.kind in MESSAGE_KINDS && it.state in PENDING_STATES }
            .sortedBy { it.createdAt }
    }

    override suspend fun updateState(operationId: String, state: String, updatedAt: Long) {
        items.update { list ->
            list.map {
                if (it.operationId == operationId) it.copy(state = state, updatedAt = updatedAt) else it
            }
        }
    }

    override suspend fun updateResult(
        operationId: String,
        state: String,
        resultJson: String?,
        errorCode: String?,
        errorMessage: String?,
        updatedAt: Long,
    ) {
        items.update { list ->
            list.map {
                if (it.operationId == operationId) {
                    it.copy(
                        state = state,
                        resultJson = resultJson,
                        errorCode = errorCode,
                        errorMessage = errorMessage,
                        updatedAt = updatedAt,
                    )
                } else {
                    it
                }
            }
        }
    }

    override suspend fun incrementAttempts(operationId: String, updatedAt: Long) {
        items.update { list ->
            list.map {
                if (it.operationId == operationId) {
                    it.copy(attempts = it.attempts + 1, updatedAt = updatedAt)
                } else {
                    it
                }
            }
        }
    }

    override suspend fun markInFlightUnknown(updatedAt: Long) {
        items.update { list ->
            list.map {
                if (it.state == PendingOperationStates.IN_FLIGHT) {
                    it.copy(state = PendingOperationStates.UNKNOWN, updatedAt = updatedAt)
                } else {
                    it
                }
            }
        }
    }

    override suspend fun deleteFinishedBefore(cutoff: Long) {
        items.update { list ->
            list.filterNot {
                it.state in setOf(PendingOperationStates.SUCCEEDED, PendingOperationStates.CANCELLED) &&
                    it.updatedAt < cutoff
            }
        }
    }

    override suspend fun deleteById(operationId: String) {
        items.update { list -> list.filterNot { it.operationId == operationId } }
    }

    override suspend fun clear() {
        items.value = emptyList()
    }

    private companion object {
        val MESSAGE_KINDS = setOf(
            "create_task",
            "send_message",
            "continue",
            "resume",
            "organize",
            "extract",
        )
        val PENDING_STATES = setOf(
            PendingOperationStates.QUEUED,
            PendingOperationStates.BLOCKED,
            PendingOperationStates.IN_FLIGHT,
            PendingOperationStates.UNKNOWN,
        )
    }
}
