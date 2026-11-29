namespace Flux.Desktop.Services;

/// <summary>
/// 连接器页的纯逻辑：不可用项不能假装可连接、OAuth 与手动入口的条件。
/// 与 UI 解耦，便于零依赖自测。
/// </summary>
public static class ConnectorRules
{
    public static bool IsUnavailable(string status, bool available)
        => !available || status == "unavailable";

    /// <summary>OAuth 主路径：目录 / 自定义连接器需要浏览器授权。</summary>
    public static bool RequiresOAuth(string authMode)
        => authMode is "oauth" or "dcr" or "preregistered";

    /// <summary>手动令牌只在未连接、且后端确认 OAuth 发现不可用时出现（非推荐）。</summary>
    public static bool ManualEntryAllowed(string status, bool manualTokenAllowed)
        => status != "connected" && manualTokenAllowed;

    /// <summary>主按钮文案；空字符串表示不提供连接动作。</summary>
    public static string ActionText(
        string status,
        bool available,
        bool isGitHub,
        bool isCustom,
        string authMode,
        bool manualTokenAllowed)
    {
        if (IsUnavailable(status, available) || status == "connected")
        {
            return "";
        }
        if (isGitHub)
        {
            return "请在手机端连接";
        }
        if (authMode == "manual" || manualTokenAllowed)
        {
            return "手动填写令牌";
        }
        return RequiresOAuth(authMode) ? "连接" : isCustom ? "重新测试" : "";
    }
}
