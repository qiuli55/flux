using System.Text.Json.Serialization;

namespace Flux.Desktop.Models;

/// <summary>GET /api/v1/github/status 的 data；后端只给展示字段，令牌永不下发。</summary>
public sealed class GitHubStatus
{
    [JsonPropertyName("logged_in")] public bool LoggedIn { get; set; }
    [JsonPropertyName("login")] public string? Login { get; set; }
    [JsonPropertyName("name")] public string? Name { get; set; }
    [JsonPropertyName("avatar_url")] public string? AvatarUrl { get; set; }
    [JsonPropertyName("scopes")] public string? Scopes { get; set; }
    [JsonPropertyName("token_kind")] public string? TokenKind { get; set; }
}

/// <summary>POST /api/v1/github/oauth/start 的 data。</summary>
public sealed class GitHubOAuthStart
{
    [JsonPropertyName("state")] public string State { get; set; } = "";
    [JsonPropertyName("authorize_url")] public string AuthorizeUrl { get; set; } = "";
    [JsonPropertyName("redirect_uri")] public string RedirectUri { get; set; } = "";
    [JsonPropertyName("oauth_ready")] public bool OAuthReady { get; set; }
}

/// <summary>POST /api/v1/github/logout 的 data。</summary>
public sealed class GitHubLogoutResult
{
    [JsonPropertyName("removed")] public bool Removed { get; set; }
    [JsonPropertyName("status")] public GitHubStatus? Status { get; set; }
}
