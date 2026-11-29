using System.Text.Json.Serialization;

namespace Flux.Desktop.Models;

/// <summary>ChatGPT 账号（Codex 订阅通道）状态；后端不下发任何令牌。</summary>
public sealed class CodexAccountStatus
{
    public bool LoggedIn { get; set; }
    public string? AuthMode { get; set; }
    public string? Email { get; set; }
    public string? Plan { get; set; }
    public string? AccountId { get; set; }
    public string? ExpiresAt { get; set; }
    public string Home { get; set; } = "";
    public string Binary { get; set; } = "";
    public bool BinaryFound { get; set; }
    public CodexLoginSession? PendingLogin { get; set; }
}

/// <summary>Codex 设备码登录会话。</summary>
public sealed class CodexLoginSession
{
    public string LoginId { get; set; } = "";
    public string Status { get; set; } = "starting";
    public string Url { get; set; } = "";
    public string Code { get; set; } = "";
    public string Message { get; set; } = "";
    public int ExpiresIn { get; set; }

    [JsonIgnore]
    public bool IsPending => Status is "starting" or "pending";
}

/// <summary>Claude Code 订阅（claude.ai）状态。</summary>
public sealed class ClaudeAccountStatus
{
    public bool LoggedIn { get; set; }
    public string? AuthMode { get; set; }
    public string Home { get; set; } = "";
    public string Binary { get; set; } = "";
    public bool BinaryFound { get; set; }
    public string? CreatedAt { get; set; }
    public ClaudeLoginSession? PendingLogin { get; set; }
}

/// <summary>Claude setup-token 登录会话：授权后要把 code#state 粘回来。</summary>
public sealed class ClaudeLoginSession
{
    public string LoginId { get; set; } = "";
    public string Status { get; set; } = "starting";
    public string Url { get; set; } = "";
    public string Message { get; set; } = "";
    public bool NeedsCode { get; set; } = true;
    public int ExpiresIn { get; set; }

    [JsonIgnore]
    public bool IsPending => Status is "starting" or "pending";
}

/// <summary>Gemini 订阅状态（企业 Google Cloud OAuth；个人走密钥库 API Key）。</summary>
public sealed class GeminiAccountStatus
{
    public bool LoggedIn { get; set; }
    public bool Authorized { get; set; }
    public string AuthMode { get; set; } = "none";
    public string? Email { get; set; }
    public string? Name { get; set; }
    public string? ProjectId { get; set; }
    public string? Location { get; set; }
    public string Status { get; set; } = "disconnected";
    public string Message { get; set; } = "";
    public GeminiPersonalPath? PersonalPath { get; set; }
    public bool HasApiKey { get; set; }
    public bool OauthReady { get; set; }
    public string OauthRedirectUri { get; set; } = "";
    public string DefaultLocation { get; set; } = "global";
    public GeminiLoginSession? PendingLogin { get; set; }
    public GeminiQuota? Quota { get; set; }
    public bool CloudManaged { get; set; }
    public bool CloudReady { get; set; }
    public string? CloudError { get; set; }
    public string? Error { get; set; }
    public string? UpdatedAt { get; set; }

    public string StatusLabel => Status switch
    {
        "connected" => "已连接",
        "needs_project" => "待填写项目",
        "needs_reauth" => "需要重新登录",
        "unavailable" => "企业登录未配置",
        "failed" => "登录失败",
        _ => "未连接",
    };
}

/// <summary>个人官方路径：Google AI Studio API Key + 密钥库，不是 Antigravity 登录。</summary>
public sealed class GeminiPersonalPath
{
    public string Mode { get; set; } = "api_key";
    public string Title { get; set; } = "";
    public string Message { get; set; } = "";
    public string DocsUrl { get; set; } = "https://aistudio.google.com/apikey";
    public string ApiKeyDocsUrl { get; set; } = "https://ai.google.dev/gemini-api/docs/api-key";
    public string AntigravityFaqUrl { get; set; } = "https://antigravity.google/docs/faq/";
    public string KeyProvider { get; set; } = "gemini";
    public bool AntigravityLoginSupported { get; set; }
}

/// <summary>额度口径：尚未接入官方接口，不展示编造数字。</summary>
public sealed class GeminiQuota
{
    public bool OfficialQuotaWired { get; set; }
    public string? OfficialQuotaError { get; set; }
    public string Message { get; set; } = "";
}

/// <summary>企业 Google Cloud OAuth 登录会话。</summary>
public sealed class GeminiLoginSession
{
    public string LoginId { get; set; } = "";
    public string Status { get; set; } = "pending";
    public string Message { get; set; } = "";
    public string Email { get; set; } = "";
    public string AuthMode { get; set; } = "enterprise";
    public string AuthorizeUrl { get; set; } = "";
    public string RedirectUri { get; set; } = "";
    public int ExpiresIn { get; set; }
    public bool LoggedIn { get; set; }
    public bool NeedsProject { get; set; }
    public string? ProjectId { get; set; }

    [JsonIgnore]
    public bool IsPending => Status is "pending" or "starting";
}

public sealed class GeminiLogoutResult
{
    public bool Removed { get; set; }
    public GeminiAccountStatus Status { get; set; } = new();
}

public sealed class CodexLogoutResult
{
    public bool Removed { get; set; }
    public CodexAccountStatus Status { get; set; } = new();
}

public sealed class ClaudeLogoutResult
{
    public bool Removed { get; set; }
    public ClaudeAccountStatus Status { get; set; } = new();
}

public sealed class SubscriptionProviderRow
{
    public string Name { get; init; } = "";
    public string Detail { get; init; } = "";
    public string Badge { get; init; } = "";
    public bool Connected { get; init; }
}
