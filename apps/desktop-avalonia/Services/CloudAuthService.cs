using System;
using System.Diagnostics;
using System.Threading;
using System.Threading.Tasks;
using Flux.Desktop.Models;

namespace Flux.Desktop.Services;

/// <summary>
/// 云登录编排：打开系统浏览器 → 等待回环回跳拿到 code → 本机后端换取 token。
/// </summary>
public sealed class CloudAuthService
{
    private readonly FluxApiClient _api;
    private readonly LoopbackCodeListener _listener;

    public CloudAuthService(FluxApiClient api, LoopbackCodeListener listener)
    {
        _api = api;
        _listener = listener;
    }

    /// <summary>回环回跳地址，需要作为 FLUX_CLOUD_RETURN_URL 注入后端。</summary>
    public string CallbackUrl => _listener.CallbackUrl;

    /// <summary>等待回跳的最长时间，需与账号云 state 的 10 分钟有效期对齐，留出输入密码/二次验证的余量。</summary>
    private static readonly TimeSpan LoginTimeout = TimeSpan.FromMinutes(10);

    /// <summary>登录结果：成功时带令牌，失败时带上可直接展示的原因。</summary>
    public sealed record LoginOutcome(CloudTokens? Tokens, string? Error);

    /// <summary>生产账号云主机；与 Android <c>AccountSession.DEFAULT_CLOUD_URL</c> 和
    /// 后端 <c>Settings.cloud_base_url</c> 的默认值一致。</summary>
    internal const string AllowedCloudHost = "flux.qiuli55.top";

    /// <summary>
    /// 在 <c>ShellExecute</c> 打开浏览器前严格校验 <c>login_url</c>：
    /// 只允许 https 的账号云主机，或明确受控回环主机上的 http/https；
    /// 拒绝 file / javascript / data / UNC 及任意外部域名。
    /// 返回 null 表示通过，否则返回可直接展示的简体中文错误（不回显危险原始地址）。
    /// </summary>
    internal static string? ValidateLoginUrl(string? loginUrl)
    {
        if (string.IsNullOrWhiteSpace(loginUrl))
        {
            return "登录地址为空，已取消打开浏览器。";
        }

        if (!Uri.TryCreate(loginUrl.Trim(), UriKind.Absolute, out var uri) ||
            string.IsNullOrWhiteSpace(uri.Host))
        {
            return "登录地址不是合法的绝对地址，已取消打开浏览器。";
        }

        if (!string.IsNullOrEmpty(uri.UserInfo))
        {
            return "登录地址包含用户名或密码，已拒绝打开浏览器。";
        }

        var host = uri.Host.Trim('[', ']').ToLowerInvariant();
        var isLoopback = host is "127.0.0.1" or "localhost" or "::1";
        var isHttps = uri.Scheme == Uri.UriSchemeHttps;
        var isHttp = uri.Scheme == Uri.UriSchemeHttp;

        if (isHttps && (host == AllowedCloudHost || isLoopback))
        {
            return null;
        }

        if (isHttp && isLoopback)
        {
            return null;
        }

        if (isHttp || isHttps)
        {
            return host == AllowedCloudHost
                ? "登录地址必须使用 https://，已拒绝打开浏览器。"
                : "登录地址的主机不在账号云白名单内，已拒绝打开浏览器。";
        }

        return "登录地址必须使用 https://，已拒绝打开浏览器。";
    }

    public async Task<LoginOutcome> LoginAsync(string loginUrl, CancellationToken ct = default)
    {
        // 校验失败绝不调 ShellExecute：避免用系统关联打开 file:/javascript:/UNC 等地址。
        if (ValidateLoginUrl(loginUrl) is { } validationError)
        {
            return new LoginOutcome(null, validationError);
        }

        using var browser = Process.Start(new ProcessStartInfo(loginUrl) { UseShellExecute = true });

        var code = await _listener.WaitForCodeAsync(LoginTimeout, ct).ConfigureAwait(false);
        if (string.IsNullOrWhiteSpace(code))
        {
            return new LoginOutcome(
                null,
                $"等待浏览器回跳超过 {LoginTimeout.TotalMinutes:0} 分钟，未收到登录码，请重试。");
        }

        var envelope = await _api.ExchangeCodeAsync(code, ct).ConfigureAwait(false);
        if (envelope is null)
        {
            return new LoginOutcome(null, "本机后端未响应 /api/v1/cloud/exchange。");
        }

        if (!envelope.Success)
        {
            return new LoginOutcome(null, envelope.Message ?? envelope.Code ?? "登录码兑换失败。");
        }

        return new LoginOutcome(envelope.Data, null);
    }

    public Task LogoutAsync(CancellationToken ct = default) => _api.LogoutAsync(ct);
}
