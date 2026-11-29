using System;

namespace Flux.Desktop.Services;

/// <summary>
/// Cursor / 谷歌 Antigravity 官方授权链接的客户端复核。
///
/// 后端已经从官方 CLI 输出里挑过一轮白名单，桌面端真正打开链接前必须再校验一次：
/// 只接受 https、拒绝任何 userinfo，并用 Uri.Host 做精确域 / 合法子域匹配。
/// 后端 Antigravity 白名单只含 accounts.google.com / antigravity.google，
/// 因此 sites.google.com、mail.google.com 等过宽 Google 子域都会被拒绝。
/// </summary>
public static class AgentLinkRules
{
    private static readonly string[] CursorHosts = ["cursor.com", "cursor.sh"];
    private static readonly string[] AntigravityHosts = ["accounts.google.com", "antigravity.google"];

    /// <summary>与 Web / Android 一致的权限模式提示。</summary>
    public const string PermissionNotice =
        "Cursor / Antigravity 官方 CLI 暂未提供可验证的只读 / 审批参数：Flux 无法强制执行 Plan、正常、完全访问模式，只有「免审核」模式可以启动；其它模式会在启动时被拒绝。";

    /// <summary>该 URL 是否可以交给系统浏览器打开。</summary>
    public static bool IsOfficialLoginUrl(string kind, string? url)
    {
        if (string.IsNullOrWhiteSpace(url)) return false;
        if (!Uri.TryCreate(url, UriKind.Absolute, out var uri)) return false;
        if (!string.Equals(uri.Scheme, Uri.UriSchemeHttps, StringComparison.OrdinalIgnoreCase))
            return false;
        // 任何 userinfo（user:pass@）都拒绝：host 可能只是伪装。
        if (!string.IsNullOrEmpty(uri.UserInfo)) return false;
        var host = uri.Host.TrimEnd('.').ToLowerInvariant();
        if (host.Length == 0) return false;
        var domains = kind == "cursor" ? CursorHosts
            : kind == "antigravity" ? AntigravityHosts
            : [];
        foreach (var domain in domains)
        {
            if (host == domain || host.EndsWith("." + domain, StringComparison.Ordinal))
                return true;
        }
        return false;
    }
}
