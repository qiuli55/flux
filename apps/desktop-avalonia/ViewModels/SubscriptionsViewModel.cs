using System;
using System.Threading;
using System.Threading.Tasks;
using CommunityToolkit.Mvvm.ComponentModel;
using CommunityToolkit.Mvvm.Input;
using Flux.Desktop.Models;
using Flux.Desktop.Services;

namespace Flux.Desktop.ViewModels;

/// <summary>
/// 订阅与账号（对齐 Android「订阅与账号」）：ChatGPT、Claude Code、Gemini 三块。
///
/// ChatGPT / Claude 接现有后端账号 API；Gemini 的企业 Google Cloud OAuth 接新
/// `/api/v1/gemini`。个人 Gemini 不做 OAuth，引导去 Google AI Studio 申请 API Key
/// 并存进密钥库（本页只给入口，不采集 key）。
/// </summary>
public sealed partial class SubscriptionsViewModel : ViewModelBase
{
    private readonly Func<SubscriptionsApiClient?> _api;
    private readonly Action<string> _openBrowser;
    private readonly Action _openKeyVault;
    private CancellationTokenSource? _pollCts;

    public SubscriptionsViewModel(
        Func<SubscriptionsApiClient?> api,
        Action<string> openBrowser,
        Action openKeyVault)
    {
        _api = api;
        _openBrowser = openBrowser;
        _openKeyVault = openKeyVault;
    }

    [ObservableProperty]
    private bool _isBusy;

    [ObservableProperty]
    [NotifyPropertyChangedFor(nameof(HasError))]
    private string _error = "";

    public bool HasError => Error.Length > 0;

    // --- ChatGPT / Codex ---

    [ObservableProperty]
    private bool _codexLoggedIn;

    [ObservableProperty]
    private string _codexStatusText = "未连接";

    [ObservableProperty]
    private string _codexUrl = "";

    [ObservableProperty]
    private string _codexDeviceCode = "";

    [ObservableProperty]
    private string _codexLoginMessage = "";

    [ObservableProperty]
    private bool _codexLoginVisible;

    // --- Claude Code ---

    [ObservableProperty]
    private bool _claudeLoggedIn;

    [ObservableProperty]
    private string _claudeStatusText = "未连接";

    [ObservableProperty]
    private string _claudeUrl = "";

    [ObservableProperty]
    private string _claudeLoginMessage = "";

    [ObservableProperty]
    private string _claudeCodeInput = "";

    [ObservableProperty]
    private bool _claudeNeedsCode;

    [ObservableProperty]
    private bool _claudeLoginVisible;

    // --- Gemini ---

    [ObservableProperty]
    private bool _geminiLoggedIn;

    [ObservableProperty]
    private string _geminiStatusText = "未连接";

    [ObservableProperty]
    private string _geminiDetail = "";

    [ObservableProperty]
    private string _geminiPersonalMessage =
        "个人 Google AI Free / Pro / Ultra 与 Antigravity 订阅不能在这里登录；" +
        "请使用 Google AI Studio API Key（保存到密钥库）。";

    [ObservableProperty]
    private string _geminiDocsUrl = "https://aistudio.google.com/apikey";

    [ObservableProperty]
    private string _geminiQuotaText = "尚未接入官方额度接口，不显示任何估算数字。";

    [ObservableProperty]
    private bool _geminiHasApiKey;

    [ObservableProperty]
    private bool _geminiNeedsProject;

    [ObservableProperty]
    private string _geminiProjectId = "";

    [ObservableProperty]
    private string _geminiLocation = "global";

    [ObservableProperty]
    private string _geminiAuthorizeUrl = "";

    [ObservableProperty]
    private string _geminiLoginMessage = "";

    [ObservableProperty]
    private bool _geminiLoginVisible;

    [ObservableProperty]
    private bool _geminiOauthReady;

    public string CodexAccountLabel => CodexLoggedIn ? "已连接 ChatGPT" : "登录 ChatGPT";
    public string ClaudeAccountLabel => ClaudeLoggedIn ? "已连接 Claude Code" : "登录 Claude Code";
    public string GeminiAccountLabel =>
        GeminiLoggedIn ? "已连接企业 Gemini" : "登录企业 Google Cloud 账号";

    partial void OnCodexLoggedInChanged(bool value) => OnPropertyChanged(nameof(CodexAccountLabel));
    partial void OnClaudeLoggedInChanged(bool value) => OnPropertyChanged(nameof(ClaudeAccountLabel));
    partial void OnGeminiLoggedInChanged(bool value) => OnPropertyChanged(nameof(GeminiAccountLabel));

    /// <summary>进入页面时拉三家状态；任何一家失败都不影响其余两家。</summary>
    [RelayCommand]
    public async Task RefreshAsync()
    {
        var api = _api();
        if (api is null)
        {
            Error = "后端尚未就绪";
            return;
        }

        IsBusy = true;
        Error = "";
        try
        {
            var errors = new System.Collections.Generic.List<string>();
            try
            {
                var codex = await api.CodexStatusAsync().ConfigureAwait(true);
                ApplyCodex(codex.LoggedIn, codex.Email ?? codex.Plan ?? "", null);
                if (!codex.LoggedIn && codex.PendingLogin is { IsPending: true } codexPending)
                {
                    CodexLoginVisible = true;
                    CodexUrl = codexPending.Url;
                    CodexDeviceCode = codexPending.Code;
                    CodexLoginMessage = codexPending.Message;
                    StartCodexPolling(codexPending.LoginId);
                }
            }
            catch (Exception ex)
            {
                errors.Add("ChatGPT：" + ex.Message);
            }

            try
            {
                var claude = await api.ClaudeStatusAsync().ConfigureAwait(true);
                ApplyClaude(claude.LoggedIn, claude.PendingLogin is { IsPending: true });
                if (!claude.LoggedIn && claude.PendingLogin is { IsPending: true } claudePending)
                {
                    ClaudeLoginVisible = true;
                    ClaudeUrl = claudePending.Url;
                    ClaudeLoginMessage = claudePending.Message;
                    ClaudeNeedsCode = claudePending.NeedsCode;
                    StartClaudePolling(claudePending.LoginId);
                }
            }
            catch (Exception ex)
            {
                errors.Add("Claude Code：" + ex.Message);
            }

            try
            {
                var gemini = await api.GeminiStatusAsync().ConfigureAwait(true);
                ApplyGemini(gemini);
                if (!gemini.LoggedIn && gemini.PendingLogin is { IsPending: true } geminiPending)
                {
                    GeminiLoginVisible = true;
                    GeminiLoginMessage = "等待浏览器完成企业 Google Cloud 授权…";
                    StartGeminiPolling(geminiPending.LoginId);
                }
            }
            catch (Exception ex)
            {
                errors.Add("Gemini：" + ex.Message);
            }

            Error = errors.Count == 0 ? "" : string.Join("；", errors);
        }
        finally
        {
            api.Dispose();
            IsBusy = false;
        }
    }

    // --- ChatGPT ---

    [RelayCommand]
    private async Task StartCodexLoginAsync()
    {
        var api = _api();
        if (api is null) { Error = "后端尚未就绪"; return; }
        try
        {
            var session = await api.StartCodexLoginAsync().ConfigureAwait(true);
            CodexLoginVisible = true;
            CodexLoginMessage = session.Message;
            CodexUrl = session.Url;
            CodexDeviceCode = session.Code;
            if (session.IsPending) StartCodexPolling(session.LoginId);
        }
        catch (Exception ex)
        {
            Error = "ChatGPT 登录失败：" + ex.Message;
        }
        finally
        {
            api.Dispose();
        }
    }

    [RelayCommand]
    private void OpenCodexUrl()
    {
        if (CodexUrl.Length > 0) _openBrowser(CodexUrl);
    }

    [RelayCommand]
    private async Task LogoutCodexAsync()
    {
        var api = _api();
        if (api is null) { Error = "后端尚未就绪"; return; }
        try
        {
            await api.LogoutCodexAsync().ConfigureAwait(true);
            ApplyCodex(false, "", "已退出 ChatGPT 账号");
            CodexLoginVisible = false;
        }
        catch (Exception ex)
        {
            Error = "退出 ChatGPT 失败：" + ex.Message;
        }
        finally
        {
            api.Dispose();
        }
    }

    private void StartCodexPolling(string loginId)
    {
        _pollCts?.Cancel();
        _pollCts = new CancellationTokenSource();
        _ = PollCodexAsync(loginId, _pollCts.Token);
    }

    private async Task PollCodexAsync(string loginId, CancellationToken token)
    {
        for (var i = 0; i < 450 && !token.IsCancellationRequested; i++)
        {
            try
            {
                await Task.Delay(2000, token);
                var api = _api();
                if (api is null) return;
                try
                {
                    var session = await api.CodexLoginStateAsync(loginId, token);
                    if (session.Status == "success")
                    {
                        ApplyCodex(true, "", "");
                        CodexLoginVisible = false;
                        return;
                    }
                    if (!session.IsPending)
                    {
                        CodexLoginMessage = session.Message;
                        return;
                    }
                }
                finally
                {
                    api.Dispose();
                }
            }
            catch (OperationCanceledException)
            {
                return;
            }
            catch
            {
                // 轮询期间的瞬时网络错误忽略，下个周期再试。
            }
        }
    }

    // --- Claude ---

    [RelayCommand]
    private async Task StartClaudeLoginAsync()
    {
        var api = _api();
        if (api is null) { Error = "后端尚未就绪"; return; }
        try
        {
            var session = await api.StartClaudeLoginAsync().ConfigureAwait(true);
            ClaudeLoginVisible = true;
            ClaudeLoginMessage = session.Message;
            ClaudeUrl = session.Url;
            ClaudeNeedsCode = session.NeedsCode;
            if (session.IsPending) StartClaudePolling(session.LoginId);
        }
        catch (Exception ex)
        {
            Error = "Claude Code 登录失败：" + ex.Message;
        }
        finally
        {
            api.Dispose();
        }
    }

    [RelayCommand]
    private void OpenClaudeUrl()
    {
        if (ClaudeUrl.Length > 0) _openBrowser(ClaudeUrl);
    }

    [RelayCommand]
    private async Task SubmitClaudeCodeAsync()
    {
        var loginId = _claudeLoginId;
        if (loginId.Length == 0)
        {
            ClaudeLoginMessage = "请先发起 Claude Code 登录";
            return;
        }
        if (ClaudeCodeInput.Trim().Length == 0)
        {
            ClaudeLoginMessage = "请先粘贴授权页给出的授权码";
            return;
        }
        var api = _api();
        if (api is null) { Error = "后端尚未就绪"; return; }
        try
        {
            var session = await api.SubmitClaudeCodeAsync(loginId, ClaudeCodeInput.Trim())
                .ConfigureAwait(true);
            ClaudeLoginMessage = session.Message;
            if (session.Status == "success")
            {
                ApplyClaude(true, false);
                ClaudeLoginVisible = false;
                ClaudeCodeInput = "";
            }
            else if (session.IsPending)
            {
                StartClaudePolling(session.LoginId);
            }
        }
        catch (Exception ex)
        {
            ClaudeLoginMessage = ex.Message;
        }
        finally
        {
            api.Dispose();
        }
    }

    [RelayCommand]
    private async Task LogoutClaudeAsync()
    {
        var api = _api();
        if (api is null) { Error = "后端尚未就绪"; return; }
        try
        {
            await api.LogoutClaudeAsync().ConfigureAwait(true);
            ApplyClaude(false, false);
            ClaudeLoginVisible = false;
        }
        catch (Exception ex)
        {
            Error = "退出 Claude Code 失败：" + ex.Message;
        }
        finally
        {
            api.Dispose();
        }
    }

    private string _claudeLoginId = "";

    private void StartClaudePolling(string loginId)
    {
        _claudeLoginId = loginId;
        _pollCts?.Cancel();
        _pollCts = new CancellationTokenSource();
        _ = PollClaudeAsync(loginId, _pollCts.Token);
    }

    private async Task PollClaudeAsync(string loginId, CancellationToken token)
    {
        for (var i = 0; i < 450 && !token.IsCancellationRequested; i++)
        {
            try
            {
                await Task.Delay(2000, token);
                var api = _api();
                if (api is null) return;
                try
                {
                    var session = await api.ClaudeLoginStateAsync(loginId, token);
                    if (session.Status == "success")
                    {
                        ApplyClaude(true, false);
                        ClaudeLoginVisible = false;
                        return;
                    }
                    if (!session.IsPending)
                    {
                        ClaudeLoginMessage = session.Message;
                        return;
                    }
                }
                finally
                {
                    api.Dispose();
                }
            }
            catch (OperationCanceledException)
            {
                return;
            }
            catch
            {
                // 忽略瞬时错误，下个周期再试。
            }
        }
    }

    // --- Gemini ---

    [RelayCommand]
    private async Task StartGeminiLoginAsync()
    {
        var api = _api();
        if (api is null) { Error = "后端尚未就绪"; return; }
        try
        {
            var session = await api.StartGeminiLoginAsync().ConfigureAwait(true);
            GeminiLoginVisible = true;
            GeminiAuthorizeUrl = session.AuthorizeUrl;
            GeminiLoginMessage = "请用企业 Google Cloud 账号登录；个人 Antigravity 订阅不能在这里登录。";
            if (session.AuthorizeUrl.Length > 0) _openBrowser(session.AuthorizeUrl);
            if (session.IsPending) StartGeminiPolling(session.LoginId);
        }
        catch (Exception ex)
        {
            Error = "企业 Google Cloud 登录失败：" + ex.Message;
        }
        finally
        {
            api.Dispose();
        }
    }

    [RelayCommand]
    private void OpenGeminiAuthorizeUrl()
    {
        if (GeminiAuthorizeUrl.Length > 0) _openBrowser(GeminiAuthorizeUrl);
    }

    [RelayCommand]
    private void OpenGeminiDocs()
    {
        if (GeminiDocsUrl.Length > 0) _openBrowser(GeminiDocsUrl);
    }

    [RelayCommand]
    private void OpenGeminiKeyVault() => _openKeyVault();

    [RelayCommand]
    private async Task SaveGeminiProjectAsync()
    {
        var api = _api();
        if (api is null) { Error = "后端尚未就绪"; return; }
        try
        {
            var status = await api.SaveGeminiProjectAsync(GeminiProjectId, GeminiLocation)
                .ConfigureAwait(true);
            ApplyGemini(status);
        }
        catch (Exception ex)
        {
            GeminiLoginMessage = ex.Message;
        }
        finally
        {
            api.Dispose();
        }
    }

    [RelayCommand]
    private async Task LogoutGeminiAsync()
    {
        var api = _api();
        if (api is null) { Error = "后端尚未就绪"; return; }
        try
        {
            var result = await api.LogoutGeminiAsync().ConfigureAwait(true);
            ApplyGemini(result.Status);
            GeminiLoginVisible = false;
        }
        catch (Exception ex)
        {
            Error = "退出 Gemini 企业账号失败：" + ex.Message;
        }
        finally
        {
            api.Dispose();
        }
    }

    private void StartGeminiPolling(string loginId)
    {
        _pollCts?.Cancel();
        _pollCts = new CancellationTokenSource();
        _ = PollGeminiAsync(loginId, _pollCts.Token);
    }

    private async Task PollGeminiAsync(string loginId, CancellationToken token)
    {
        for (var i = 0; i < 300 && !token.IsCancellationRequested; i++)
        {
            try
            {
                await Task.Delay(2000, token);
                var api = _api();
                if (api is null) return;
                try
                {
                    var session = await api.GeminiLoginStateAsync(loginId, token);
                    if (!session.IsPending)
                    {
                        var status = await api.GeminiStatusAsync(token);
                        ApplyGemini(status);
                        GeminiLoginVisible = false;
                        return;
                    }
                }
                finally
                {
                    api.Dispose();
                }
            }
            catch (OperationCanceledException)
            {
                return;
            }
            catch
            {
                // 忽略瞬时错误，下个周期再试。
            }
        }
    }

    // --- 应用状态 ---

    private void ApplyCodex(bool loggedIn, string detail, string? notice)
    {
        CodexLoggedIn = loggedIn;
        CodexStatusText = loggedIn
            ? (detail.Length > 0 ? detail : "已连接 · 电脑上的 Codex 会使用这份订阅")
            : "未连接 · 登录后使用 ChatGPT 订阅额度";
        if (!string.IsNullOrEmpty(notice)) CodexLoginMessage = notice;
    }

    private void ApplyClaude(bool loggedIn, bool pending)
    {
        ClaudeLoggedIn = loggedIn;
        ClaudeStatusText = loggedIn
            ? "已连接 · 电脑上的 Claude Code 会使用这份订阅"
            : pending ? "等待浏览器授权…" : "未连接 · 登录后使用 Claude 订阅额度";
    }

    private void ApplyGemini(GeminiAccountStatus status)
    {
        GeminiLoggedIn = status.LoggedIn;
        GeminiOauthReady = status.OauthReady;
        GeminiHasApiKey = status.HasApiKey;
        GeminiStatusText = status.StatusLabel;
        GeminiDetail = status.Message;
        GeminiNeedsProject = status.Status == "needs_project";
        GeminiProjectId = status.ProjectId ?? "";
        GeminiLocation = string.IsNullOrWhiteSpace(status.Location)
            ? status.DefaultLocation
            : status.Location!;
        GeminiLoginMessage = status.Message;
        GeminiQuotaText = status.Quota?.Message ?? "尚未接入官方额度接口，不显示任何估算数字。";
        if (status.PersonalPath is { } personal)
        {
            GeminiPersonalMessage = personal.Message;
            GeminiDocsUrl = personal.DocsUrl;
        }
    }
}
