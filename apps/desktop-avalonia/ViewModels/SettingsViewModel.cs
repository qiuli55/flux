using System;
using System.Collections.Generic;
using System.Collections.ObjectModel;
using System.ComponentModel;
using System.Linq;
using System.Threading.Tasks;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Flux.Desktop.Models;
using Flux.Desktop.Services;

namespace Flux.Desktop.ViewModels;

/// <summary>
/// 设置页（web 端 SettingsPage）：外观偏好（即时生效并落盘）+ 工作区事实（只读）
/// + 密钥库（API Key Vault）。
/// </summary>
public sealed partial class SettingsViewModel : ViewModelBase
{
    private readonly Func<FluxApiClient?> _api;
    private readonly MainWindowViewModel _shell;

    public SettingsViewModel(Func<FluxApiClient?> api, MainWindowViewModel shell)
    {
        _api = api;
        _shell = shell;
        _shell.PropertyChanged += OnShellPropertyChanged;
        KeysBusy.PropertyChanged += (_, e) =>
        {
            if (e.PropertyName == nameof(KeyBusyTracker.IsBusy))
            {
                OnPropertyChanged(nameof(IsKeysBusy));
            }

            if (e.PropertyName == nameof(KeyBusyTracker.IsSaveBusy))
            {
                OnPropertyChanged(nameof(IsKeySaveBusy));
            }
        };
    }

    /// <summary>外壳上的外观偏好变化（顶栏按钮、导航等）要同步到设置页开关。</summary>
    private void OnShellPropertyChanged(object? sender, PropertyChangedEventArgs e)
    {
        switch (e.PropertyName)
        {
            case nameof(MainWindowViewModel.IsRailWide):
                OnPropertyChanged(nameof(RailWide));
                break;
            case nameof(MainWindowViewModel.IsStatusBarVisible):
                OnPropertyChanged(nameof(StatusBar));
                break;
            case nameof(MainWindowViewModel.IsReduceMotion):
                OnPropertyChanged(nameof(ReduceMotion));
                break;
        }
    }

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(IsAppearance))]
    [NotifyPropertyChangedFor(nameof(IsWorkspace))]
    [NotifyPropertyChangedFor(nameof(IsNetwork))]
    [NotifyPropertyChangedFor(nameof(IsKeys))]
    [NotifyPropertyChangedFor(nameof(IsAbout))]
    private string _selectedTab = "appearance";

    [ObservableProperty]
    private string _workspaceRoot = "—";

    [ObservableProperty]
    private string _apiPrefix = "—";

    [ObservableProperty]
    private bool _isResetConfirmOpen;

    public bool IsAppearance => SelectedTab == "appearance";

    public bool IsWorkspace => SelectedTab == "workspace";

    public bool IsNetwork => SelectedTab == "network";

    public bool IsKeys => SelectedTab == "keys";

    public bool IsAbout => SelectedTab == "about";

    // --- 密钥库 ---

    public ObservableCollection<ApiKeyEntry> Keys { get; } = new();

    public string[] ProviderOptions { get; } = new[] { "deepseek", "openai", "openai_compatible", "anthropic" };

    public string[] WireApiOptions { get; } = new[] { "", "chat", "responses" };

    /// <summary>列表读取与保存/探测分开计数的 busy（见 KeyBusyTracker）。</summary>
    public KeyBusyTracker KeysBusy { get; } = new();

    public bool IsKeysBusy => KeysBusy.IsBusy;

    /// <summary>仅保存+探测期间为 true；列表刷新结束不会误清它。</summary>
    public bool IsKeySaveBusy => KeysBusy.IsSaveBusy;

    private readonly KeyProbeGuard _probeGuard = new();

    [ObservableProperty]
    private string _keyStatus = "";

    /// <summary>保存后按模型列出的连通性结果；失败行可以「去修改」现有表单。</summary>
    public ObservableCollection<KeyProbeRow> KeyProbeRows { get; } = new();

    /// <summary>请求视图把焦点放到现有表单的某个输入框（原因码 → 字段）。</summary>
    public event Action<string>? KeyFieldFocusRequested;

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(IsEditingKey))]
    [NotifyPropertyChangedFor(nameof(KeyFormTitle))]
    private string? _editingKeyId;

    [ObservableProperty]
    private string _keyName = "";

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(IsCompatProvider))]
    private string _keyProvider = "deepseek";

    [ObservableProperty]
    private string _keyBaseUrl = "";

    [ObservableProperty]
    private string _keyApiKey = "";

    [ObservableProperty]
    private string _keyModelsText = "";

    [ObservableProperty]
    private string _keyWireApi = "";

    [ObservableProperty]
    private bool _keyEnabled = true;

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(IsDeleteKeyOpen))]
    private string? _deleteKeyId;

    [ObservableProperty]
    private string _deleteKeyName = "";

    public bool IsEditingKey => !string.IsNullOrEmpty(EditingKeyId);

    public bool IsDeleteKeyOpen => !string.IsNullOrEmpty(DeleteKeyId);

    public string KeyFormTitle => IsEditingKey ? "编辑密钥" : "添加密钥";

    public bool IsCompatProvider => KeyProvider == "openai_compatible";

    /// <summary>展开侧栏：显示导航项文字，关闭则只显示图标。</summary>
    public bool RailWide
    {
        get => _shell.IsRailWide;
        set
        {
            _shell.IsRailWide = value;
            OnPropertyChanged();
        }
    }

    /// <summary>显示底部状态栏。</summary>
    public bool StatusBar
    {
        get => _shell.IsStatusBarVisible;
        set
        {
            _shell.IsStatusBarVisible = value;
            OnPropertyChanged();
        }
    }

    /// <summary>减少动效：关掉状态栏脉冲动画。</summary>
    public bool ReduceMotion
    {
        get => _shell.IsReduceMotion;
        set
        {
            _shell.IsReduceMotion = value;
            OnPropertyChanged();
        }
    }

    // --- 内置浏览器代理 ---

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(IsProxySystem))]
    [NotifyPropertyChangedFor(nameof(IsProxyDirect))]
    [NotifyPropertyChangedFor(nameof(IsProxyCustom))]
    private string _proxyMode = "system";

    [ObservableProperty]
    private string _proxyUrl = "";

    [ObservableProperty]
    private string _proxyStatus = "";

    public bool IsProxySystem => ProxyMode == "system";

    public bool IsProxyDirect => ProxyMode == "direct";

    public bool IsProxyCustom => ProxyMode == "custom";

    public async Task RefreshAsync()
    {
        ApiPrefix = _shell.Account.BackendUrl + "/api/v1";
        ProxyMode = _shell.BrowserProxyMode;
        ProxyUrl = _shell.BrowserProxyUrl;

        var api = _api();
        if (api is null)
        {
            WorkspaceRoot = "—";
            KeyStatus = "后端未连接";
            return;
        }

        var root = await api.WorkspaceRootAsync().ConfigureAwait(true);
        WorkspaceRoot = root?.Data?.Root ?? "获取失败：后端未响应 /workspace/root";

        if (IsKeys)
        {
            await LoadKeysAsync().ConfigureAwait(true);
        }
    }

    /// <summary>
    /// 读取密钥列表。列表 busy 与保存/探测 busy 分开计数，结束时只释放列表这一份；
    /// `updateStatus=false` 用于保存流程里收尾刷新，避免覆盖探测汇总或用户当前表单提示。
    /// </summary>
    private async Task LoadKeysAsync(bool updateStatus = true)
    {
        var api = _api();
        if (api is null)
        {
            if (updateStatus) KeyStatus = "后端未连接";
            return;
        }
        using var busy = KeysBusy.BeginList();
        var res = await api.ListApiKeysAsync().ConfigureAwait(true);
        Keys.Clear();
        foreach (var entry in res?.Data ?? new List<ApiKeyEntry>())
        {
            Keys.Add(entry);
        }
        if (updateStatus)
        {
            KeyStatus = res is null ? "读取失败：后端未响应 /keys" : $"共 {Keys.Count} 条密钥";
        }
    }

    [RelayCommand]
    private async Task SelectTab(string? tab)
    {
        SelectedTab = tab ?? "appearance";
        if (IsKeys)
        {
            await LoadKeysAsync().ConfigureAwait(true);
        }
    }

    [RelayCommand]
    private void SetProxyMode(string? mode)
    {
        ProxyMode = BrowserProxy.ParseMode(mode) switch
        {
            BrowserProxyMode.Direct => "direct",
            BrowserProxyMode.Custom => "custom",
            _ => "system",
        };
        ProxyStatus = "";

        // 跟随系统 / 直连不依赖地址，点选即保存
        if (!IsProxyCustom)
        {
            SaveProxy();
        }
    }

    [RelayCommand]
    private void SaveProxy()
    {
        var mode = BrowserProxy.ParseMode(ProxyMode);
        var url = "";

        if (mode == BrowserProxyMode.Custom)
        {
            if (!BrowserProxy.TryNormalizeProxy(ProxyUrl, out var normalized, out var error))
            {
                ProxyStatus = error;
                return;
            }

            url = normalized;
            ProxyUrl = normalized;
        }

        _shell.BrowserProxyMode = mode switch
        {
            BrowserProxyMode.Direct => "direct",
            BrowserProxyMode.Custom => "custom",
            _ => "system",
        };
        _shell.BrowserProxyUrl = url;
        ProxyStatus = "已保存，重新进入「浏览器」页后生效";
    }

    [RelayCommand]
    private void StartCreateKey()
    {
        // 切到新建：作废仍在途的探测，旧结果不得画到空表单上。
        _probeGuard.SetTarget(null);
        _probeGuard.InvalidateInFlight();
        EditingKeyId = null;
        KeyName = "";
        KeyProvider = "deepseek";
        KeyBaseUrl = "";
        KeyApiKey = "";
        KeyModelsText = "";
        KeyWireApi = "";
        KeyEnabled = true;
        DeleteKeyId = null;
        KeyStatus = "";
        KeyProbeRows.Clear();
    }

    [RelayCommand]
    private void StartEditKey(ApiKeyEntry? entry)
    {
        if (entry is null) return;
        // 同一条 key 的保存后编辑不算切走（SetTarget 目标未变时不换代）。
        _probeGuard.SetTarget(entry.Id);
        EditingKeyId = entry.Id;
        KeyProbeRows.Clear();
        KeyName = entry.Name;
        KeyProvider = entry.Provider;
        KeyBaseUrl = entry.BaseUrl;
        KeyApiKey = "";
        KeyModelsText = string.Join("\n", entry.Models);
        KeyWireApi = entry.WireApi;
        KeyEnabled = entry.Enabled;
        DeleteKeyId = null;
        KeyStatus = "留空 API Key 表示不修改";
    }

    [RelayCommand]
    private void CancelKeyEdit()
    {
        // 取消 / 关闭表单：作废在途探测。
        _probeGuard.SetTarget(null);
        _probeGuard.InvalidateInFlight();
        EditingKeyId = null;
        DeleteKeyId = null;
        KeyStatus = "";
        KeyProbeRows.Clear();
    }

    /// <summary>探测结果里的「去修改」：把焦点放到最可能需要改的现有表单字段。</summary>
    [RelayCommand]
    private void EditProbeField(KeyProbeRow? row)
    {
        if (row is null || row.Ok) return;
        KeyFieldFocusRequested?.Invoke(row.ReasonCode ?? "");
    }

    [RelayCommand]
    private async Task SaveKeyAsync()
    {
        var api = _api();
        if (api is null)
        {
            KeyStatus = "后端未连接";
            return;
        }
        var name = (KeyName ?? "").Trim();
        var models = (KeyModelsText ?? "")
            .Split(new[] { '\n', ',', '，' }, StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries)
            .Distinct()
            .ToArray();
        if (name.Length == 0)
        {
            KeyStatus = "请填写密钥名称";
            return;
        }
        if (models.Length == 0)
        {
            KeyStatus = "至少填写一个模型 id";
            return;
        }
        if (string.IsNullOrEmpty(EditingKeyId) && string.IsNullOrWhiteSpace(KeyApiKey))
        {
            KeyStatus = "请填写 API Key";
            return;
        }

        var baseUrl = (KeyBaseUrl ?? "").Trim().TrimEnd('/');
        var wireApi = IsCompatProvider ? (KeyWireApi ?? "") : "";
        // 再次保存时作废上一次仍在途的探测回调。
        var saveToken = _probeGuard.InvalidateInFlight();
        using var saveBusy = KeysBusy.BeginSave();
        ApiEnvelope<ApiKeyEntry>? res;
        if (string.IsNullOrEmpty(EditingKeyId))
        {
            res = await api.CreateApiKeyAsync(
                name, KeyProvider, baseUrl, KeyApiKey.Trim(), models, wireApi, KeyEnabled)
                .ConfigureAwait(true);
        }
        else
        {
            object body = string.IsNullOrWhiteSpace(KeyApiKey)
                ? new
                {
                    name,
                    provider = KeyProvider,
                    base_url = baseUrl,
                    models,
                    wire_api = wireApi,
                    enabled = KeyEnabled,
                }
                : new
                {
                    name,
                    provider = KeyProvider,
                    base_url = baseUrl,
                    api_key = KeyApiKey.Trim(),
                    models,
                    wire_api = wireApi,
                    enabled = KeyEnabled,
                };
            res = await api.UpdateApiKeyAsync(EditingKeyId, body).ConfigureAwait(true);
        }
        if (res?.Success == true)
        {
            var saved = res.Data;
            // 保存期间用户已切到别的表单：只刷新列表，不抢回编辑态、不写旧状态。
            if (!_probeGuard.IsCurrent(saveToken))
            {
                await LoadKeysAsync(updateStatus: false).ConfigureAwait(true);
                return;
            }

            // 保存后留在该条目的编辑态：探测失败时「去修改」改的是同一条配置，
            // 再点保存走 update，而不是又新建一条同名密钥。同一 key 的进入编辑不算切走。
            if (saved is not null) StartEditKey(saved);
            else StartCreateKey();
            // 表单已就位，从这里开始由新的代号保护；用户在探测途中切走/取消即过期。
            var formToken = _probeGuard.InvalidateInFlight();
            await LoadKeysAsync().ConfigureAwait(true);
            if (!_probeGuard.IsCurrent(formToken)) return;

            KeyStatus = "已保存，正在逐个模型校验连通性…";
            await DescribeProbeAsync(api, saved?.Id).ConfigureAwait(true);
            // 探测结果已持久化，重新读列表让状态徽标与原因可见；不覆盖探测汇总/表单提示。
            await LoadKeysAsync(updateStatus: false).ConfigureAwait(true);
        }
        else if (_probeGuard.IsCurrent(saveToken))
        {
            KeyStatus = res?.Message ?? "保存失败";
        }
    }

    /// <summary>
    /// 保存后按模型真实请求一次端点；结果填进 KeyProbeRows。
    /// 返回前校验代号：用户已切走 / 取消时不得再写共用结果或覆盖 KeyStatus。
    /// </summary>
    private async Task DescribeProbeAsync(FluxApiClient api, string? keyId)
    {
        var token = _probeGuard.BeginProbe();
        KeyProbeRows.Clear();
        if (string.IsNullOrEmpty(keyId))
        {
            if (_probeGuard.IsCurrent(token)) KeyStatus = "已保存（未能校验连通性）";
            return;
        }
        var probe = await api.ProbeApiKeyAsync(keyId).ConfigureAwait(true);
        if (!_probeGuard.IsCurrent(token, keyId)) return;

        var result = probe?.Data;
        if (result is null)
        {
            KeyStatus = $"已保存，但未能完成连通性检查：{probe?.Message ?? "后端无响应"}";
            return;
        }
        if (result.Skipped)
        {
            KeyStatus = $"已保存 · {result.Error}";
            return;
        }

        var models = result.Models ?? Array.Empty<KeyProbeModel>();
        foreach (var item in models)
        {
            KeyProbeRows.Add(new KeyProbeRow(
                item.Model,
                item.Ok,
                item.ReasonCode,
                item.Reason,
                item.LatencyMs));
        }
        if (models.Length == 0)
        {
            KeyStatus = "已保存，但未返回模型检查结果";
            return;
        }
        var failed = models.Count(item => !item.Ok);
        KeyStatus = failed == 0
            ? $"已保存 · 全部 {models.Length} 个模型连通正常"
            : $"已保存 · {models.Length} 个模型中 {failed} 个不通";
    }

    [RelayCommand]
    private async Task ToggleKeyAsync(ApiKeyEntry? entry)
    {
        if (entry is null) return;
        var api = _api();
        if (api is null) return;
        var res = await api.UpdateApiKeyAsync(entry.Id, new { enabled = !entry.Enabled })
            .ConfigureAwait(true);
        if (res?.Success != true)
        {
            KeyStatus = res?.Message ?? "更新失败";
        }
        await LoadKeysAsync().ConfigureAwait(true);
    }

    [RelayCommand]
    private void AskDeleteKey(ApiKeyEntry? entry)
    {
        DeleteKeyId = entry?.Id;
        DeleteKeyName = entry?.Name ?? "";
    }

    [RelayCommand]
    private void CancelDeleteKey()
    {
        DeleteKeyId = null;
        DeleteKeyName = "";
    }

    [RelayCommand]
    private async Task ConfirmDeleteKeyAsync()
    {
        if (string.IsNullOrEmpty(DeleteKeyId)) return;
        var api = _api();
        if (api is null) return;
        var res = await api.DeleteApiKeyAsync(DeleteKeyId).ConfigureAwait(true);
        if (res?.Success == true)
        {
            DeleteKeyId = null;
            DeleteKeyName = "";
            StartCreateKey();
            await LoadKeysAsync().ConfigureAwait(true);
            KeyStatus = "已删除";
        }
        else
        {
            KeyStatus = res?.Message ?? "删除失败";
        }
    }

    [RelayCommand]
    private void OpenResetConfirm() => IsResetConfirmOpen = true;

    [RelayCommand]
    private void CancelReset() => IsResetConfirmOpen = false;

    [RelayCommand]
    private void ConfirmReset()
    {
        _shell.ResetPrefs();
        IsResetConfirmOpen = false;
        OnPropertyChanged(nameof(RailWide));
        OnPropertyChanged(nameof(StatusBar));
        OnPropertyChanged(nameof(ReduceMotion));
        ProxyMode = _shell.BrowserProxyMode;
        ProxyUrl = _shell.BrowserProxyUrl;
        ProxyStatus = "";
    }
}

/// <summary>保存后按模型展示的一行连通性结果。</summary>
public sealed record KeyProbeRow(
    string Model,
    bool Ok,
    string? ReasonCode,
    string? Reason,
    int LatencyMs)
{
    public string StatusText => Ok ? "可用" : "不通";
    public string DetailText => Ok
        ? LatencyMs > 0 ? $"{LatencyMs} ms" : "连通正常"
        : string.IsNullOrWhiteSpace(Reason) ? "其他失败" : Reason;
    public bool CanEdit => !Ok;
}
