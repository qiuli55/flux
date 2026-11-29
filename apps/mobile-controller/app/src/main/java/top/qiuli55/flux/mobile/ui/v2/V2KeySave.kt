package top.qiuli55.flux.mobile.ui.v2

import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import top.qiuli55.flux.mobile.data.ApiKeyEntry
import top.qiuli55.flux.mobile.data.FluxApi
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

    /**
     * 作废当前这一代：取消在途协程，后续回调一律丢弃。
     * @return 是否确实取消了一个仍在途的任务（调用方据此决定要不要补拉列表）。
     */
    fun cancel(): Boolean {
        val hadActive = job?.isActive == true
        generation += 1
        job?.cancel()
        job = null
        return hadActive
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
 * 取消在途保存；确有在途任务被取消时补拉一次密钥列表。
 *
 * 保存可能已经在服务端完成，只是回调被代数守卫丢弃（用户切表单 / 关弹层）；
 * 不补拉列表会让弹层与选择器停留在旧数据。
 */
internal fun cancelKeySave(
    coordinator: KeySaveCoordinator,
    loadKeys: () -> Unit,
) {
    if (coordinator.cancel()) loadKeys()
}

/**
 * 保存 + 保存后探测的真实执行路径（[V2AppViewModel.saveKey] 调用）。
 *
 * [api] 在 `try` 内解析：取配置 / 续期失败与其它保存失败走同一套处理
 * （`readable` + `onResult`，并检查代数），而不是变成未捕获异常。
 * 各阶段之间检查 [isCurrent]；一旦过期直接 return，不再写列表、不再回调。
 * 探测失败保持原有语义：配置已保存，`probe` 为 null 由 UI 提示。
 * 取消（[CancellationException]）绝不能当成普通失败回调。
 */
internal suspend fun performKeySave(
    keyId: String?,
    api: suspend () -> FluxApi,
    create: suspend (FluxApi) -> ApiKeyEntry,
    update: suspend (FluxApi) -> ApiKeyEntry,
    onSaved: suspend () -> Unit,
    listKeys: suspend (FluxApi) -> List<ApiKeyEntry>,
    probe: suspend (FluxApi, String) -> KeyProbeResult,
    onProbePersisted: suspend () -> Unit,
    onKeys: (List<ApiKeyEntry>) -> Unit,
    isCurrent: () -> Boolean,
    readable: (Exception) -> String,
    onResult: (error: String, saved: ApiKeyEntry?, probe: KeyProbeResult?) -> Unit,
) {
    try {
        // 解析 API（取配置 / 续期）也可能抛异常；必须放在 try 内走保存失败路径。
        val client = api()
        val saved = if (keyId.isNullOrBlank()) create(client) else update(client)
        if (!isCurrent()) return

        onSaved()
        if (!isCurrent()) return

        onKeys(listKeys(client))
        if (!isCurrent()) return

        val probeResult = try {
            probe(client, saved.id)
        } catch (e: CancellationException) {
            throw e
        } catch (_: Exception) {
            // 配置已保存；探测失败不推翻保存结果，交给 UI 提示「未能完成检查」。
            null
        }
        if (!isCurrent()) return

        // 探测结果已持久化，再读一次列表让密钥库状态标记同步；这次失败不影响保存结果。
        val latestKeys = try {
            listKeys(client)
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
