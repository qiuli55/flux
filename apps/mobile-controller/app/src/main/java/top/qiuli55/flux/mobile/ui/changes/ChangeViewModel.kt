package top.qiuli55.flux.mobile.ui.changes

import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import top.qiuli55.flux.mobile.data.Change
import top.qiuli55.flux.mobile.data.FluxApi
import top.qiuli55.flux.mobile.data.FluxApiException
import top.qiuli55.flux.mobile.ui.FluxViewModel

data class ChangeUiState(
    val loading: Boolean = true,
    val change: Change? = null,
    val error: String? = null,
    val notice: String? = null,
    val busy: Boolean = false,
    /** 非空表示上一次提案操作丢了回执，需联网/回前台按原 changeId 回查最终结果。 */
    val pendingVerifyAction: String? = null,
)

/**
 * 提案最终结果文案：明确区分「已批准」「已落盘且测试通过」「测试失败并已回滚」。
 */
internal fun formatChangeOutcome(change: Change): Pair<String, Boolean> {
    val verification = change.verification
    return when (change.status) {
        "accepted" -> "已批准" to false
        "applied" -> when (verification?.status) {
            "passed" -> "已落盘 · 测试通过" to false
            else -> "已落盘" to false
        }
        "failed" -> when {
            verification?.rollback == "restored" -> "测试失败 · 已回滚" to true
            !change.applyError.isNullOrBlank() -> "落盘失败：${change.applyError}" to true
            else -> "落盘失败" to true
        }
        "rolled_back" -> "已回滚" to false
        "rejected" -> "已拒绝" to false
        "expired" -> "已过期" to true
        else -> change.status to false
    }
}

/** 提案卡片状态标签（精简，不拼接多余说明）。 */
internal fun formatChangeStatusChip(change: Change): String {
    val verification = change.verification
    return when (change.status) {
        "pending" -> "待审核"
        "accepted" -> "已批准"
        "applied" -> if (verification?.status == "passed") "已落盘 · 测试通过" else "已落盘"
        "failed" -> if (verification?.rollback == "restored") "测试失败 · 已回滚" else "落盘失败"
        "rolled_back" -> "已回滚"
        "rejected" -> "已拒绝"
        "expired" -> "已过期"
        else -> change.status
    }
}

/** 单条提案：看 diff / 新旧内容，执行 接受 → 应用 / 拒绝 / 回滚，丢回执时自动回查。 */
class ChangeViewModel(private val changeId: String) : FluxViewModel() {

    private val _state = MutableStateFlow(ChangeUiState())
    val state = _state.asStateFlow()
    private var verifyJob: Job? = null

    init { refresh() }

    fun dismissNotice() {
        _state.value = _state.value.copy(notice = null, error = null)
    }

    fun refresh(fromReconcile: Boolean = false) {
        viewModelScope.launch {
            try {
                val fresh = api().getChange(changeId)
                val hadPending = _state.value.pendingVerifyAction != null
                val (outcomeText, isFailure) = formatChangeOutcome(fresh)
                _state.value = _state.value.copy(
                    change = fresh,
                    loading = false,
                    pendingVerifyAction = null,
                    error = if (hadPending && isFailure) outcomeText else null,
                    notice = if (hadPending && !isFailure) outcomeText else if (fromReconcile) outcomeText else _state.value.notice,
                )
            } catch (e: CancellationException) {
                throw e
            } catch (e: FluxApiException) {
                _state.value = _state.value.copy(loading = false, error = e.message)
            } catch (e: Exception) {
                _state.value = _state.value.copy(
                    loading = false,
                    error = if (_state.value.pendingVerifyAction != null) "结果待确认" else (e.message ?: "加载失败"),
                )
            }
        }
    }

    /** 回到前台或手动点击「查看进度」时，若存在丢回执操作则立即回查。 */
    fun reconcileIfPending() {
        if (_state.value.pendingVerifyAction != null && !_state.value.busy) {
            refresh(fromReconcile = true)
        }
    }

    fun accept() = action("accept") { api ->
        api.acceptChanges(listOf(changeId)).firstOrNull()
            ?: throw FluxApiException("empty_response", "服务端未返回提案状态")
    }

    /** 应用 = 真正落盘（会跑测试并按结果决定是否回滚）。 */
    fun apply() = action("apply") { api ->
        api.applyChanges(listOf(changeId)).firstOrNull()
            ?: throw FluxApiException("empty_response", "服务端未返回落盘结果")
    }

    fun reject() = action("reject") { api ->
        api.rejectChanges(listOf(changeId), reason = null).firstOrNull()
            ?: throw FluxApiException("empty_response", "服务端未返回拒绝结果")
    }

    fun rollback() = action("rollback") { api -> api.rollbackChange(changeId) }

    private fun scheduleAutoReconcile() {
        verifyJob?.cancel()
        verifyJob = viewModelScope.launch {
            for (delayMs in listOf(2_000L, 4_000L, 8_000L)) {
                delay(delayMs)
                if (_state.value.pendingVerifyAction == null) return@launch
                val fresh = runCatching { api().getChange(changeId) }.getOrNull() ?: continue
                val (outcomeText, isFailure) = formatChangeOutcome(fresh)
                _state.value = _state.value.copy(
                    change = fresh,
                    loading = false,
                    pendingVerifyAction = null,
                    error = if (isFailure) outcomeText else null,
                    notice = if (!isFailure) outcomeText else null,
                )
                return@launch
            }
        }
    }

    private fun action(actionKey: String, block: suspend (FluxApi) -> Change) {
        if (_state.value.busy) return
        verifyJob?.cancel()
        viewModelScope.launch {
            _state.value = _state.value.copy(
                busy = true,
                error = null,
                notice = null,
                pendingVerifyAction = null,
            )
            try {
                val change = block(api())
                val (message, isFailure) = formatChangeOutcome(change)
                _state.value = _state.value.copy(
                    busy = false,
                    change = change,
                    pendingVerifyAction = null,
                    error = if (isFailure) message else null,
                    notice = if (!isFailure) message else null,
                )
            } catch (e: CancellationException) {
                throw e
            } catch (e: FluxApiException) {
                _state.value = _state.value.copy(busy = false, error = e.message)
            } catch (e: Exception) {
                // 传输层失败/超时：服务端可能已经执行，标记待确认并自动回查原 changeId
                _state.value = _state.value.copy(
                    busy = false,
                    pendingVerifyAction = actionKey,
                    error = "结果待确认",
                )
                scheduleAutoReconcile()
            }
        }
    }

    override fun onCleared() {
        verifyJob?.cancel()
        super.onCleared()
    }
}
