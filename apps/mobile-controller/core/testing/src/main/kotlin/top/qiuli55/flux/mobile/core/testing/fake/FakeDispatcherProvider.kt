package top.qiuli55.flux.mobile.core.testing.fake

import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import top.qiuli55.flux.mobile.core.common.DispatcherProvider

/**
 * 测试用调度器：默认全部走 [Dispatchers.Unconfined]，可按需注入测试调度器。
 */
class FakeDispatcherProvider(
    override val io: CoroutineDispatcher = Dispatchers.Unconfined,
    override val default: CoroutineDispatcher = Dispatchers.Unconfined,
    override val main: CoroutineDispatcher = Dispatchers.Unconfined,
) : DispatcherProvider
