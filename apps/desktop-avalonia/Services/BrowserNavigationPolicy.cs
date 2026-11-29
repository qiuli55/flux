using System;

namespace Flux.Desktop.Services;

/// <summary>一条即将导航的地址该如何处理。</summary>
public enum BrowserNavigationDecision
{
    /// <summary>未命中截获，也不是本地 / 内网地址：视图继续导航。</summary>
    Continue,

    /// <summary>命中 OAuth 回调等截获钩子：已消费，视图不得继续导航。</summary>
    Intercepted,

    /// <summary>本地 / 内网地址：已阻止，视图不得导航，并应提示用户。</summary>
    Blocked,
}

/// <summary>
/// 导航地址的处理策略（纯逻辑，便于自测）。
///
/// 当前页面导航与「新窗口」两条 WebView 事件共用同一套判断，
/// 保证 Google 用新窗口跳到 OAuth 回调时也不会漏截。
/// </summary>
public static class BrowserNavigationPolicy
{
    /// <summary>
    /// 先走回调截获钩子，再判断本地 / 内网拦截；<c>about:</c> 继续按现状忽略。
    /// </summary>
    public static BrowserNavigationDecision Decide(Uri? uri, Func<Uri, bool>? intercept)
    {
        if (uri is null)
        {
            return BrowserNavigationDecision.Continue;
        }

        if (string.Equals(uri.Scheme, "about", StringComparison.OrdinalIgnoreCase))
        {
            return BrowserNavigationDecision.Continue;
        }

        // 回调截获必须先于内网拦截：回环地址上的回调也要先被消费。
        if (intercept?.Invoke(uri) == true)
        {
            return BrowserNavigationDecision.Intercepted;
        }

        return BrowserProxy.IsBlocked(uri)
            ? BrowserNavigationDecision.Blocked
            : BrowserNavigationDecision.Continue;
    }
}
