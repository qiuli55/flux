package top.qiuli55.flux.mobile.core.data.queue

import kotlinx.coroutines.flow.Flow
import top.qiuli55.flux.mobile.core.model.Outcome
import top.qiuli55.flux.mobile.core.model.QueuedTask
import top.qiuli55.flux.mobile.core.model.QueuedTaskRequest

/**
 * 账号服务排队任务。
 *
 * 签名来自 docs/ENGINEERING.md 5.2.7。**来源：待账号服务方案**
 * （`GET/POST /queue`、`POST /queue/{id}/cancel` 均为占位，在 `EndpointCatalog`
 * 标 `PENDING_ACCOUNT_SERVICE`）。
 *
 * 归 FE-07，FE-06（列表展示）、FE-10、FE-14 共同审。
 */
interface QueuedTaskRepository {
    /** 对话列表与助理空间显示排队状态。 */
    fun observeQueue(): Flow<List<QueuedTask>>

    fun observe(queueId: String): Flow<QueuedTask?>

    /** 只在电脑不在线时由发送路径调用。 */
    suspend fun enqueue(request: QueuedTaskRequest): Outcome<QueuedTask>

    /** 用户可取消；已被电脑取走的返回「已开始执行，去对话里停止」。 */
    suspend fun cancel(queueId: String): Outcome<Unit>
}
