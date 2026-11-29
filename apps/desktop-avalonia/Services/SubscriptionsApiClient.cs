using System;
using System.Net.Http;
using System.Net.Http.Json;
using System.Text.Json;
using System.Threading;
using System.Threading.Tasks;
using Flux.Desktop.Models;

namespace Flux.Desktop.Services;

/// <summary>
/// 订阅与账号页的 HTTP 客户端。
///
/// 独立于 FluxApiClient（后者是高冲突文件）：只复用同一套约定——只连本机
/// 127.0.0.1、显式禁用代理、带 X-Flux-Desktop 头、解析统一信封。
/// ChatGPT / Claude 接现有 /codex-account、/claude-account；Gemini 接 /gemini。
/// </summary>
public sealed class SubscriptionsApiClient : IDisposable
{
    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
        PropertyNameCaseInsensitive = true,
    };

    private readonly HttpClient _http;

    public SubscriptionsApiClient(string baseUrl)
    {
        var handler = new HttpClientHandler { UseProxy = false };
        _http = new HttpClient(handler)
        {
            BaseAddress = new Uri(baseUrl.TrimEnd('/') + "/"),
            Timeout = TimeSpan.FromSeconds(30),
        };
        _http.DefaultRequestHeaders.TryAddWithoutValidation("X-Flux-Desktop", "1");
        _http.DefaultRequestHeaders.TryAddWithoutValidation("Accept", "application/json");
    }

    // --- ChatGPT（Codex 订阅）---

    public Task<CodexAccountStatus> CodexStatusAsync(CancellationToken ct = default) =>
        GetAsync<CodexAccountStatus>("api/v1/codex-account", ct);

    public Task<CodexLoginSession> StartCodexLoginAsync(CancellationToken ct = default) =>
        PostAsync<CodexLoginSession>("api/v1/codex-account/login", new { }, ct);

    public Task<CodexLoginSession> CodexLoginStateAsync(string loginId, CancellationToken ct = default) =>
        GetAsync<CodexLoginSession>(
            $"api/v1/codex-account/login/{Uri.EscapeDataString(loginId)}", ct);

    public Task<CodexLogoutResult> LogoutCodexAsync(CancellationToken ct = default) =>
        PostAsync<CodexLogoutResult>("api/v1/codex-account/logout", new { }, ct);

    // --- Claude Code 订阅 ---

    public Task<ClaudeAccountStatus> ClaudeStatusAsync(CancellationToken ct = default) =>
        GetAsync<ClaudeAccountStatus>("api/v1/claude-account", ct);

    public Task<ClaudeLoginSession> StartClaudeLoginAsync(CancellationToken ct = default) =>
        PostAsync<ClaudeLoginSession>("api/v1/claude-account/login", new { }, ct);

    public Task<ClaudeLoginSession> ClaudeLoginStateAsync(string loginId, CancellationToken ct = default) =>
        GetAsync<ClaudeLoginSession>(
            $"api/v1/claude-account/login/{Uri.EscapeDataString(loginId)}", ct);

    public Task<ClaudeLoginSession> SubmitClaudeCodeAsync(
        string loginId, string code, CancellationToken ct = default) =>
        PostAsync<ClaudeLoginSession>(
            $"api/v1/claude-account/login/{Uri.EscapeDataString(loginId)}/code",
            new { code },
            ct);

    public Task<ClaudeLogoutResult> LogoutClaudeAsync(CancellationToken ct = default) =>
        PostAsync<ClaudeLogoutResult>("api/v1/claude-account/logout", new { }, ct);

    // --- Gemini（企业 Google Cloud OAuth）---

    public Task<GeminiAccountStatus> GeminiStatusAsync(CancellationToken ct = default) =>
        GetAsync<GeminiAccountStatus>("api/v1/gemini", ct);

    public Task<GeminiLoginSession> StartGeminiLoginAsync(CancellationToken ct = default) =>
        PostAsync<GeminiLoginSession>("api/v1/gemini/login", new { }, ct);

    public Task<GeminiLoginSession> GeminiLoginStateAsync(
        string loginId, CancellationToken ct = default) =>
        GetAsync<GeminiLoginSession>(
            $"api/v1/gemini/login/{Uri.EscapeDataString(loginId)}", ct);

    /// <summary>把内置浏览器截获的 code + state 回传本机 flux-server（双通道 POST）。</summary>
    public Task<GeminiLoginSession> CompleteGeminiOAuthAsync(
        string code, string state, CancellationToken ct = default) =>
        PostAsync<GeminiLoginSession>(
            "api/v1/gemini/oauth/callback",
            new { code, state },
            ct);

    public Task<GeminiAccountStatus> SaveGeminiProjectAsync(
        string projectId, string location, CancellationToken ct = default) =>
        PostAsync<GeminiAccountStatus>(
            "api/v1/gemini/project",
            new { project_id = projectId.Trim(), location = location.Trim() },
            ct);

    public Task<GeminiLogoutResult> LogoutGeminiAsync(CancellationToken ct = default) =>
        PostAsync<GeminiLogoutResult>("api/v1/gemini/logout", new { }, ct);

    // --- 请求 ---

    private async Task<T> GetAsync<T>(string path, CancellationToken ct)
    {
        using var response = await _http.GetAsync(path, ct).ConfigureAwait(false);
        return await ReadAsync<T>(response, ct).ConfigureAwait(false);
    }

    private async Task<T> PostAsync<T>(string path, object body, CancellationToken ct)
    {
        using var response = await _http.PostAsJsonAsync(path, body, JsonOptions, ct)
            .ConfigureAwait(false);
        return await ReadAsync<T>(response, ct).ConfigureAwait(false);
    }

    private static async Task<T> ReadAsync<T>(HttpResponseMessage response, CancellationToken ct)
    {
        var text = await response.Content.ReadAsStringAsync(ct).ConfigureAwait(false);
        ApiEnvelope<T>? envelope = null;
        try
        {
            envelope = JsonSerializer.Deserialize<ApiEnvelope<T>>(text, JsonOptions);
        }
        catch (JsonException)
        {
            // 下面统一按「后端返回不可读」处理，错误里附状态码便于排查。
        }

        if (!response.IsSuccessStatusCode || envelope is null || !envelope.Success
            || envelope.Data is null)
        {
            var message = envelope?.Message;
            if (string.IsNullOrWhiteSpace(message))
            {
                message = $"请求失败（HTTP {(int)response.StatusCode}）";
            }
            throw new InvalidOperationException(message);
        }

        return envelope.Data;
    }

    public void Dispose() => _http.Dispose();
}
