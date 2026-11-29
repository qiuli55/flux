using System;
using System.Collections.Generic;
using System.Net;

namespace Flux.Desktop.Services;

/// <summary>从浏览器回调 URL 里解析出来的企业 Google Cloud OAuth 结果。</summary>
/// <param name="Code">Google 授权码；取消 / 失败时为空。</param>
/// <param name="State">服务端下发的一次性 state；用于回传本机校验。</param>
/// <param name="Error">Google 返回的错误码（如 access_denied）；成功时为空。</param>
public sealed record GeminiOAuthCallbackResult(string Code, string State, string Error)
{
    public bool HasError => Error.Length > 0;

    public bool HasCode => Code.Length > 0;

    /// <summary>不在日志里打印完整 URL（可能带 code），只给安全摘要。</summary>
    public override string ToString() =>
        $"GeminiOAuthCallback(has_code={HasCode}, has_state={State.Length > 0}, error={Error})";
}

/// <summary>
/// 识别并解析企业 Google Cloud OAuth 回调 URL 的纯逻辑。
///
/// 桌面端本机 flux-server 与公网 A 机是两个进程，state / PKCE 只留在发起
/// <c>start_login()</c> 的本机内存里。因此内置浏览器在导航到公网回调 URL 时必须
/// 先截获 <c>code</c> + <c>state</c>，取消公网跳转，再由订阅页 POST 回本机。
///
/// 该类型不碰 UI 与原生句柄，便于 <c>apps/desktop-avalonia.tests</c> 直接自测。
/// </summary>
public static class GeminiOAuthCallback
{
    /// <summary>flux-server 实际路由（nginx 会剥掉 /mobile 前缀）。</summary>
    private const string CallbackPath = "/api/v1/gemini/oauth/callback";

    private const string MobilePrefix = "/mobile";

    /// <summary>
    /// 判断 <paramref name="uri"/> 是否为 Gemini 企业 OAuth 回调并解析参数。
    /// 非回调页（Google 授权页 / AI Studio / 普通网页）返回 <c>null</c>。
    /// </summary>
    /// <param name="uri">即将导航到的地址。</param>
    /// <param name="expectedRedirectUri">
    /// 本次 <c>start_login</c> 返回的 redirect_uri。提供时按「同 host + 规范化 path」
    /// 收紧匹配，避免误伤同一站点上的其它页面；同时仍放行回环地址（将来 loopback 回调，
    /// 需要在 <see cref="BrowserProxy.IsBlocked"/> 拦截之前生效）。
    /// </param>
    public static GeminiOAuthCallbackResult? TryParse(Uri? uri, string? expectedRedirectUri = null)
    {
        if (uri is null || !uri.IsAbsoluteUri)
        {
            return null;
        }

        if (uri.Scheme != Uri.UriSchemeHttp && uri.Scheme != Uri.UriSchemeHttps)
        {
            return null;
        }

        var path = NormalizePath(uri.AbsolutePath);
        if (!string.Equals(path, CallbackPath, StringComparison.OrdinalIgnoreCase))
        {
            return null;
        }

        if (TryParseExpectedHost(expectedRedirectUri, out var expectedHost))
        {
            var hostMatches = string.Equals(uri.Host.Trim('[', ']'), expectedHost, StringComparison.OrdinalIgnoreCase);
            if (!hostMatches && !IsLoopbackHost(uri.Host))
            {
                // 已知登记回调 host 时，只接受该 host 或本机回环，避免误伤同站点其它页面。
                return null;
            }
        }

        var parameters = ParseQuery(uri.Query);
        return new GeminiOAuthCallbackResult(
            Get(parameters, "code"),
            Get(parameters, "state"),
            Get(parameters, "error"));
    }

    /// <summary>去掉末尾斜杠与可选的 /mobile 前缀，得到 flux-server 视角下的路径。</summary>
    private static string NormalizePath(string absolutePath)
    {
        var path = (absolutePath ?? "").TrimEnd('/');
        if (path.Length == 0)
        {
            return "/";
        }

        if (path.StartsWith(MobilePrefix + "/", StringComparison.OrdinalIgnoreCase))
        {
            path = path[MobilePrefix.Length..];
        }

        return path;
    }

    private static bool TryParseExpectedHost(string? expectedRedirectUri, out string host)
    {
        host = "";
        if (string.IsNullOrWhiteSpace(expectedRedirectUri)
            || !Uri.TryCreate(expectedRedirectUri.Trim(), UriKind.Absolute, out var expected)
            || (expected.Scheme != Uri.UriSchemeHttp && expected.Scheme != Uri.UriSchemeHttps))
        {
            return false;
        }

        // 登记回调本身必须是 Gemini 回调路径，否则不拿它做 host 收紧。
        if (!string.Equals(NormalizePath(expected.AbsolutePath), CallbackPath, StringComparison.OrdinalIgnoreCase))
        {
            return false;
        }

        host = expected.Host.Trim('[', ']');
        return host.Length > 0;
    }

    private static bool IsLoopbackHost(string host)
    {
        var bare = (host ?? "").Trim('[', ']');
        return bare.Equals("localhost", StringComparison.OrdinalIgnoreCase)
            || (IPAddress.TryParse(bare, out var address) && IPAddress.IsLoopback(address));
    }

    private static Dictionary<string, string> ParseQuery(string query)
    {
        var parameters = new Dictionary<string, string>(StringComparer.Ordinal);
        var text = (query ?? "").TrimStart('?');
        foreach (var pair in text.Split('&', StringSplitOptions.RemoveEmptyEntries))
        {
            var separator = pair.IndexOf('=');
            var key = separator < 0 ? pair : pair[..separator];
            var value = separator < 0 ? "" : pair[(separator + 1)..];
            key = Unescape(key);
            value = Unescape(value);
            if (key.Length > 0 && !parameters.ContainsKey(key))
            {
                parameters[key] = value;
            }
        }

        return parameters;
    }

    private static string Unescape(string value)
    {
        try
        {
            return Uri.UnescapeDataString(value);
        }
        catch (UriFormatException)
        {
            return value;
        }
    }

    private static string Get(Dictionary<string, string> parameters, string key) =>
        parameters.TryGetValue(key, out var value) ? value : "";
}
