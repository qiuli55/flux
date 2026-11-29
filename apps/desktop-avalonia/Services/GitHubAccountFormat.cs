namespace Flux.Desktop.Services;

/// <summary>账户页 GitHub 文案：未连接固定提示，已连接优先展示 @login（name）。</summary>
public static class GitHubAccountFormat
{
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
