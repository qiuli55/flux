using System.Collections.Generic;

namespace Flux.Desktop.Models;

/// <summary>连接器设置页的一项（GET /api/v1/mcp-connectors）。不含任何令牌。</summary>
public sealed record McpConnector(
    string Id,
    string Name,
    string Kind,
    string Status,
    string Description,
    bool Available,
    string? Url = null,
    List<string>? Tools = null,
    string? Account = null,
    string? Error = null,
    bool Featured = false,
    string Action = "",
    string AuthMode = "none",
    bool ManualTokenAllowed = false,
    string? UnavailableReason = null,
    string? CreatedAt = null,
    string? LastCheckedAt = null);

public sealed record McpConnectorList(List<McpConnector> Items);

/// <summary>POST /api/v1/mcp-connectors/oauth/start：授权 URL，不含 verifier。</summary>
public sealed record McpOauthStart(
    string Status,
    string ConnectorId,
    string ConnectorKind,
    string AuthorizationUrl,
    int ExpiresIn);
