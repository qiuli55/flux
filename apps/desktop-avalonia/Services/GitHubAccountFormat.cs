namespace Flux.Desktop.Services;

/// <summary>账户页 GitHub 文案：未连接固定提示，已连接优先展示 @login（name）。</summary>
public static class GitHubAccountFormat
{
    /// <summary>等待浏览器授权超时（约 3 分钟）后的提示。</summary>
    public const string TimeoutMessage = "等待 GitHub 授权超时，请重试或确认已在浏览器完成授权。";

    /// <summary>用户主动取消等待授权后的提示。</summary>
    public const string CancelledMessage = "已取消等待 GitHub 授权";

    public static string Describe(bool connected, string? login, string? name)
    {
        if (!connected)
        {
            return "未连接";
        }

        var account = (login ?? "").Trim();
        var display = (name ?? "").Trim();
        if (account.Length == 0)
        {
            return "已连接";
        }

        return display.Length == 0 || display == account
            ? $"@{account}"
            : $"@{account}（{display}）";
    }
}
