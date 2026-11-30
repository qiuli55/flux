using System;
using System.Collections.Generic;
using System.Collections.ObjectModel;
using System.Diagnostics;
using System.Linq;
using System.Threading.Tasks;
using System.Windows.Input;
using Avalonia.Threading;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Flux.Desktop.Models;
using Flux.Desktop.Services;

namespace Flux.Desktop.ViewModels;

/// <summary>连接器列表行：只含展示字段与动作命令，不含任何令牌。</summary>
public sealed class ConnectorItemView
{
    public ConnectorItemView(McpConnector source, ICommand? connect, ICommand? disconnect)
    {
        Source = source;
        ConnectCommand = connect;
        DisconnectCommand = disconnect;
    }

    public McpConnector Source { get; }

    public string Name => Source.Name;

    public string Description => Source.Description;

    public bool IsGitHub => Source.Id == "github" || Source.Action == "github";

    public bool IsCustom => Source.Kind == "custom";

    public bool IsUnavailable => ConnectorRules.IsUnavailable(Source.Status, Source.Available);

    public bool IsConnected => Source.Status == "connected";

    public bool CanDisconnect => IsConnected && !IsGitHub;

    public bool CanConnect =>
        !IsUnavailable && !IsConnected && !IsGitHub && Source.Kind == "custom"
            ? true
            : !IsUnavailable && !IsConnected && !IsGitHub;

    public string KindLabel => IsCustom ? "自定义" : "内置";

    public string StatusText => Source.Status switch
    {
        "connected" => string.IsNullOrWhiteSpace(Source.Account) ? "已连接" : $"@{Source.Account} · 已连接",
        "needs_reauth" => Source.Error ?? "授权已失效，请重新连接",
        "needs_auth" => Source.Error ?? "需要完成授权后才能使用",
        "error" => Source.Error ?? "连接不可用，请重新测试",
        "unavailable" => Source.Error ?? Source.UnavailableReason ?? "当前不可用",
        _ => string.IsNullOrWhiteSpace(Source.Description) ? "未连接" : Source.Description,
    };

    public string ActionText => ConnectorRules.ActionText(
        Source.Status,
        Source.Available,
        IsGitHub,
        IsCustom,
        Source.AuthMode,
        Source.ManualTokenAllowed);

    public bool ShowAction => ActionText.Length > 0 && CanConnect;

    public bool ShowGitHubHint => IsGitHub && !IsConnected;

    public bool ToolCountVisible => IsConnected && (Source.Tools?.Count ?? 0) > 0;

    public string ToolCountText => $" · {Source.Tools?.Count ?? 0} 个工具";

    public ICommand? ConnectCommand { get; }

    public ICommand? DisconnectCommand { get; }
}

/// <summary>
/// 连接器页（对齐 Web 的 ConnectorsPage）：自定义 MCP + 第一批官方远程目录。
/// OAuth 主路径：oauth/start → 内置浏览器授权 → 后端统一回调 → 轮询到 connected。
/// Figma / 缺应用凭据项展示不可用原因，不发起连接；手动令牌只在发现不可用时出现。
/// </summary>
public sealed partial class ConnectorsViewModel : ViewModelBase
{
    private readonly Func<FluxApiClient?> _api;
    private readonly Action<string> _openInternal;
    private DispatcherTimer? _pollTimer;
    private string? _pendingId;
    private int _pollTicks;

    public ConnectorsViewModel(Func<FluxApiClient?> api, Action<string> openInternal)
    {
        _api = api;
        _openInternal = openInternal;
    }

    public ObservableCollection<ConnectorItemView> Items { get; } = new();

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(IsEmpty))]
    private bool _isLoading;

    [ObservableProperty]
    private bool _isBusy;

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasStatus))]
    private string _statusMessage = "";

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasError))]
    private string _errorMessage = "";

    [ObservableProperty]
    private string _newName = "";

    [ObservableProperty]
    private string _newUrl = "";

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasAuthorizationUrl))]
    private string _authorizationUrl = "";

    [ObservableProperty]
    private bool _isManualOpen;

    [ObservableProperty]
    private string _manualName = "";

    [ObservableProperty]
    private string _manualUrl = "";

    [ObservableProperty]
    private string _manualToken = "";

    public bool HasError => !string.IsNullOrWhiteSpace(ErrorMessage);

    public bool HasStatus => !string.IsNullOrWhiteSpace(StatusMessage);

    public bool HasAuthorizationUrl => !string.IsNullOrWhiteSpace(AuthorizationUrl);

    public bool IsEmpty => Items.Count == 0 && !IsLoading;

    public async Task RefreshAsync()
    {
        var api = _api();
        if (api is null)
        {
            return;
        }

        IsLoading = true;
        try
        {
            var envelope = await api.GetMcpConnectorsAsync().ConfigureAwait(true);
            if (envelope is null || envelope.Data is null)
            {
                ErrorMessage = envelope?.Message ?? "读取连接器失败";
                return;
            }

            Items.Clear();
            foreach (var item in envelope.Data.Items)
            {
                Items.Add(new ConnectorItemView(item, ConnectCommand, DisconnectCommand));
            }
            ErrorMessage = "";
            OnPropertyChanged(nameof(IsEmpty));
        }
        finally
        {
            IsLoading = false;
        }
    }

    [RelayCommand]
    private async Task AddAsync()
    {
        var api = _api();
        if (api is null)
        {
            return;
        }
        if (string.IsNullOrWhiteSpace(NewName) || string.IsNullOrWhiteSpace(NewUrl))
        {
            ErrorMessage = "请填写连接器名称和服务器 URL";
            return;
        }

        IsBusy = true;
        try
        {
            var envelope = await api.AddMcpConnectorAsync(
                NewName.Trim(), NewUrl.Trim(), clientKind: "desktop").ConfigureAwait(true);
            if (envelope?.Data is null)
            {
                ErrorMessage = envelope?.Message ?? "添加连接器失败";
                return;
            }

            var item = envelope.Data;
            NewName = "";
            NewUrl = "";
            await RefreshAsync().ConfigureAwait(true);

            if (item.Status == "needs_auth")
            {
                if (item.ManualTokenAllowed)
                {
                    OpenManual(item);
                }
                else
                {
                    await StartOAuthAsync(item.Id).ConfigureAwait(true);
                }
            }
            else if (item.Status == "connected")
            {
                StatusMessage = $"{item.Name} 已连接";
            }
        }
        finally
        {
            IsBusy = false;
        }
    }

    [RelayCommand]
    private async Task ConnectAsync(ConnectorItemView? item)
    {
        if (item is null)
        {
            return;
        }
        if (item.IsGitHub)
        {
            StatusMessage = "GitHub 仍是既有连接器，请在手机端完成授权。";
            return;
        }
        if (item.IsUnavailable)
        {
            StatusMessage = item.StatusText;
            return;
        }
        if (item.Source.AuthMode == "manual" || item.Source.ManualTokenAllowed)
        {
            OpenManual(item.Source);
            return;
        }
        if (ConnectorRules.RequiresOAuth(item.Source.AuthMode))
        {
            await StartOAuthAsync(item.Source.Id).ConfigureAwait(true);
            return;
        }

        var api = _api();
        if (api is null)
        {
            return;
        }
        IsBusy = true;
        try
        {
            var envelope = await api.ProbeMcpConnectorAsync(item.Source.Id).ConfigureAwait(true);
            if (envelope?.Data is null)
            {
                ErrorMessage = envelope?.Message ?? "重新测试失败";
                return;
            }
            StatusMessage = envelope.Data.Status == "connected"
                ? $"{envelope.Data.Name} 已连接"
                : envelope.Data.Error ?? "仍未连接";
            await RefreshAsync().ConfigureAwait(true);
        }
        finally
        {
            IsBusy = false;
        }
    }

    [RelayCommand]
    private async Task DisconnectAsync(ConnectorItemView? item)
    {
        if (item is null || _api() is null)
        {
            return;
        }

        IsBusy = true;
        try
        {
            var envelope = await _api()!.DeleteMcpConnectorAsync(item.Source.Id).ConfigureAwait(true);
            if (envelope is null || !envelope.Success)
            {
                ErrorMessage = envelope?.Message ?? "断开连接失败";
                return;
            }
            StatusMessage = item.IsCustom ? "连接器已移除" : "已断开连接";
            await RefreshAsync().ConfigureAwait(true);
        }
        finally
        {
            IsBusy = false;
        }
    }

    [RelayCommand]
    private async Task SaveManualAsync()
    {
        var api = _api();
        if (api is null)
        {
            return;
        }
        if (string.IsNullOrWhiteSpace(ManualToken))
        {
            ErrorMessage = "请填写访问令牌";
            return;
        }

        IsBusy = true;
        try
        {
            var envelope = await api.AddMcpConnectorAsync(
                ManualName.Trim(),
                ManualUrl.Trim(),
                accessToken: ManualToken.Trim(),
                clientKind: "desktop").ConfigureAwait(true);
            if (envelope?.Data is null)
            {
                ErrorMessage = envelope?.Message ?? "保存访问令牌失败";
                return;
            }
            ManualToken = "";
            IsManualOpen = false;
            StatusMessage = $"{envelope.Data.Name} 已连接";
            await RefreshAsync().ConfigureAwait(true);
        }
        finally
        {
            IsBusy = false;
        }
    }

    [RelayCommand]
    private void CancelManual()
    {
        IsManualOpen = false;
        ManualToken = "";
    }

    /// <summary>授权页在内置 WebView 打不开时，用户可手动交给系统浏览器。</summary>
    [RelayCommand]
    private void OpenAuthorizationInSystemBrowser()
    {
        if (!HasAuthorizationUrl)
        {
            return;
        }
        if (!ConnectorRules.IsSafeAuthorizationUrl(AuthorizationUrl))
        {
            ErrorMessage = "授权地址无效，已阻止打开；请回 Flux 重新发起连接。";
            return;
        }
        try
        {
            Process.Start(new ProcessStartInfo
            {
                FileName = AuthorizationUrl,
                UseShellExecute = true,
            });
        }
        catch (Exception ex)
        {
            ErrorMessage = "无法打开系统浏览器：" + ex.Message;
        }
    }

    [RelayCommand]
    private void DismissAuthorizationUrl() => AuthorizationUrl = "";

    private void OpenManual(McpConnector item)
    {
        ManualName = item.Name;
        ManualUrl = item.Url ?? "";
        ManualToken = "";
        IsManualOpen = true;
        ErrorMessage = "";
        StatusMessage = "该服务无法自动完成 OAuth 发现；手动填写访问令牌不是推荐路径。";
    }

    private async Task StartOAuthAsync(string connectorId)
    {
        var api = _api();
        if (api is null)
        {
            return;
        }
        ErrorMessage = "";
        IsBusy = true;
        try
        {
            var envelope = await api.StartMcpOauthAsync(connectorId, "desktop").ConfigureAwait(true);
            if (envelope?.Data is null || string.IsNullOrWhiteSpace(envelope.Data.AuthorizationUrl))
            {
                ErrorMessage = envelope?.Message ?? "服务端没有返回授权地址";
                return;
            }
            AuthorizationUrl = envelope.Data.AuthorizationUrl;
            StatusMessage = "已打开授权页；完成授权后本页会自动刷新。";
            _openInternal(AuthorizationUrl);
            StartPolling(envelope.Data.ConnectorId.Length > 0 ? envelope.Data.ConnectorId : connectorId);
        }
        finally
        {
            IsBusy = false;
        }
    }

    private void StartPolling(string connectorId)
    {
        _pendingId = connectorId;
        _pollTicks = 0;
        _pollTimer ??= new DispatcherTimer { Interval = TimeSpan.FromSeconds(2) };
        _pollTimer.Tick -= OnPollTick;
        _pollTimer.Tick += OnPollTick;
        _pollTimer.Start();
    }

    private async void OnPollTick(object? sender, EventArgs e)
    {
        var api = _api();
        if (api is null || _pendingId is null)
        {
            StopPolling();
            return;
        }

        _pollTicks++;
        var envelope = await api.GetMcpConnectorsAsync().ConfigureAwait(true);
        var current = envelope?.Data?.Items.FirstOrDefault(entry => entry.Id == _pendingId);
        if (current is not null)
        {
            StatusMessage = current.Status == "connected"
                ? $"{current.Name} 已连接"
                : current.Error ?? "等待授权完成…";
            if (current.Status is "connected" or "needs_reauth" or "error")
            {
                StopPolling();
                await RefreshAsync().ConfigureAwait(true);
                return;
            }
        }

        if (_pollTicks >= 45)
        {
            StopPolling();
            StatusMessage = "授权尚未完成；如果已在浏览器完成，请点击刷新。";
        }
    }

    private void StopPolling()
    {
        _pendingId = null;
        _pollTimer?.Stop();
    }

    [RelayCommand]
    private Task Refresh() => RefreshAsync();
}
