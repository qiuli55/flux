package top.qiuli55.flux.mobile.ui.v2

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import top.qiuli55.flux.mobile.data.ApiKeyEntry
import top.qiuli55.flux.mobile.data.KeyProbeResult

/**
 * 保存密钥 + 保存后探测的代数守卫。
 *
 * 每次 [start] 都会作废上一轮在途请求；切到别的表单、关闭表单时调用 [cancel]。
 * 协程即使因网络较慢跑完，也只能通过 `isCurrent` 发现代数已变并丢弃回调，
 * 避免把密钥 A 的探测结果写到密钥 B 或「添加密钥」空表单上。
 */
internal class KeySaveCoordinator {
    private var generation = 0
    private var job: Job? = null

    /** 作废当前这一代：取消在途协程，后续回调一律丢弃。 */
    fun cancel() {
        generation += 1
        job?.cancel()
        job = null
    }

    /**
     * 开始新一轮保存。回调参数 `isCurrent` 在每次挂起返回后都要检查；
     * 为 false 表示用户已经切走或再次保存，本轮的 probe/error 不得交给 UI。
     */
    fun start(scope: CoroutineScope, block: suspend (isCurrent: () -> Boolean) -> Unit): Job {
        cancel()
        val token = generation
        val started = scope.launch {
            try {
                block { token == generation }
            } catch (e: CancellationException) {
                // 取消不是业务失败，原样抛出让协程按取消结束。
                throw e
            }
        }
        job = started
        return started
    }
}

/**
 * 保存 + 保存后探测的真实执行路径（[V2AppViewModel.saveKey] 调用）。
 *
 * 各阶段之间检查 [isCurrent]；一旦过期直接 return，不再写列表、不再回调。
 * 探测失败保持原有语义：配置已保存，`probe` 为 null 由 UI 提示。
 * 取消（[CancellationException]）绝不能当成普通失败回调。
 */
internal suspend fun performKeySave(
    keyId: String?,
    create: suspend () -> ApiKeyEntry,
    update: suspend () -> ApiKeyEntry,
    onSaved: suspend () -> Unit,
    listKeys: suspend () -> List<ApiKeyEntry>,
    probe: suspend (String) -> KeyProbeResult,
    onProbePersisted: suspend () -> Unit,
    onKeys: (List<ApiKeyEntry>) -> Unit,
    isCurrent: () -> Boolean,
    readable: (Exception) -> String,
    onResult: (error: String, saved: ApiKeyEntry?, probe: KeyProbeResult?) -> Unit,
) {
    try {
        val saved = if (keyId.isNullOrBlank()) create() else update()
        if (!isCurrent()) return

        onSaved()
        if (!isCurrent()) return

        onKeys(listKeys())
        if (!isCurrent()) return

        val probeResult = try {
            probe(saved.id)
        } catch (e: CancellationException) {
            throw e
        } catch (_: Exception) {
            // 配置已保存；探测失败不推翻保存结果，交给 UI 提示「未能完成检查」。
            null
        }
        if (!isCurrent()) return

        // 探测结果已持久化，再读一次列表让密钥库状态标记同步；这次失败不影响保存结果。
        val latestKeys = try {
            listKeys()
        } catch (e: CancellationException) {
            throw e
        } catch (_: Exception) {
            null
        }
        if (!isCurrent()) return
        if (latestKeys != null) onKeys(latestKeys)

        onProbePersisted()
        if (!isCurrent()) return

        onResult("", saved, probeResult)
    } catch (e: CancellationException) {
        throw e
    } catch (e: Exception) {
        if (isCurrent()) onResult(readable(e), null, null)
    }
}
