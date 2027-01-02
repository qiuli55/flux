package top.qiuli55.flux.mobile.core.common

import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers

/**
 * 协程调度器来源。
 *
 * 生产代码只依赖这个接口，测试里注入 `TestDispatcher` 或 `Unconfined`，
 * 避免直接写死 [Dispatchers.IO] / [Dispatchers.Main]。
 */
interface DispatcherProvider {
    /** 磁盘、网络等阻塞 IO。 */
    val io: CoroutineDispatcher

    /** CPU 密集计算。 */
    val default: CoroutineDispatcher

    /** 主线程。 */
    val main: CoroutineDispatcher
}

/** 生产环境调度器。 */
class DefaultDispatcherProvider : DispatcherProvider {
    override val io: CoroutineDispatcher get() = Dispatchers.IO
    override val default: CoroutineDispatcher get() = Dispatchers.Default
    override val main: CoroutineDispatcher get() = Dispatchers.Main
}
