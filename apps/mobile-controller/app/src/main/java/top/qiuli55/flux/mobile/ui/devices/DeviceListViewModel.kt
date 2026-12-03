package top.qiuli55.flux.mobile.ui.devices

import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch
import top.qiuli55.flux.mobile.data.AccountSession
import top.qiuli55.flux.mobile.data.CloudApi
import top.qiuli55.flux.mobile.data.CloudApiException
import top.qiuli55.flux.mobile.data.DeviceInfo
import top.qiuli55.flux.mobile.data.FluxEnv

data class DeviceListUiState(
    val loading: Boolean = true,
    val refreshing: Boolean = false,
    val devices: List<DeviceInfo> = emptyList(),
    val account: AccountSession? = null,
    val error: String? = null,
)

class DeviceListViewModel : ViewModel() {

    private val _state = MutableStateFlow(DeviceListUiState())
    val state = _state.asStateFlow()

    init {
        load()
    }

    fun load(manual: Boolean = false) {
        _state.value = _state.value.copy(
            loading = !manual && _state.value.devices.isEmpty(),
            refreshing = manual,
            error = null,
        )
        viewModelScope.launch {
            try {
                val (fresh, devices) = FluxEnv.withAccount { session ->
                    session to CloudApi(session.cloudUrl).devices(session.accessToken)
                }
                _state.value = _state.value.copy(
                    loading = false,
                    refreshing = false,
                    devices = devices,
                    account = fresh,
                    error = null,
                )
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _state.value = _state.value.copy(
                    loading = false,
                    refreshing = false,
                    error = readable(e),
                )
            }
        }
    }

    fun select(device: DeviceInfo, onSelected: () -> Unit) {
        if (!device.isOnline) {
            _state.value = _state.value.copy(error = "设备离线：先在 ${device.name} 上打开 Flux 并登录同一账号")
            return
        }
        viewModelScope.launch {
            try {
                val selected = FluxEnv.connectAccountDevice(device)
                _state.value = _state.value.copy(account = selected, error = null)
                onSelected()
            } catch (e: CancellationException) {
                throw e
            } catch (e: Exception) {
                _state.value = _state.value.copy(error = readable(e))
            }
        }
    }

    fun logout(onLoggedOut: () -> Unit) {
        viewModelScope.launch {
            FluxEnv.signOut()
            onLoggedOut()
        }
    }

    private fun readable(error: Exception): String = when (error) {
        is CloudApiException -> error.message
        else -> "${error::class.simpleName}: ${error.message ?: "无详情"}"
    }
}
