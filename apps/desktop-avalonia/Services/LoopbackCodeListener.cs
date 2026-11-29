using System;
using System.IO;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace Flux.Desktop.Services;

/// <summary>
/// 极简本地回环 HTTP 服务，只用于接收账号云登录成功后的 ?code= 回跳。
/// 用 TcpListener 而非 HttpListener，避免 Windows 上的 URL ACL / 管理员权限问题。
/// 只绑定 127.0.0.1，不监听局域网。超时、用户取消、授权失败都返回 null，不会卡死。
/// </summary>
public sealed class LoopbackCodeListener : IDisposable
{
    private const string CallbackPath = "/auth/callback";

    private readonly TcpListener _listener;

    public LoopbackCodeListener()
    {
        _listener = new TcpListener(IPAddress.Loopback, 0);
        _listener.Start();
        Port = ((IPEndPoint)_listener.LocalEndpoint).Port;
        CallbackUrl = $"http://127.0.0.1:{Port}{CallbackPath}";
    }

    public int Port { get; }

    /// <summary>实际绑定地址（固定为 127.0.0.1，便于单测校验不会监听局域网）。</summary>
    public IPAddress BoundAddress => ((IPEndPoint)_listener.LocalEndpoint).Address;

    /// <summary>回跳地址，注入后端 FLUX_CLOUD_RETURN_URL 后由 /cloud/session 的 login_url 携带。</summary>
    public string CallbackUrl { get; }

    /// <summary>
    /// 等待一次带 code 的回跳；超时、取消、授权失败都返回 null。
    /// 浏览器 favicon 等杂项请求回复中文 404 后继续等待真正的回跳。
    /// </summary>
    public async Task<string?> WaitForCodeAsync(TimeSpan timeout, CancellationToken ct = default)
    {
        using var cts = CancellationTokenSource.CreateLinkedTokenSource(ct);
        cts.CancelAfter(timeout);

        while (!cts.IsCancellationRequested)
        {
            TcpClient client;
            try
            {
                client = await _listener.AcceptTcpClientAsync(cts.Token).ConfigureAwait(false);
            }
            catch (OperationCanceledException)
            {
                return null;
            }
            catch (ObjectDisposedException)
            {
                return null;
            }
            catch (SocketException)
            {
                return null;
            }

            using (client)
            {
                try
                {
                    using var stream = client.GetStream();
                    using var reader = new StreamReader(stream, Encoding.ASCII, false, 1024, leaveOpen: true);

                    var requestLine = await reader.ReadLineAsync(cts.Token).ConfigureAwait(false);
                    string? header;
                    while (!string.IsNullOrEmpty(header = await reader.ReadLineAsync(cts.Token).ConfigureAwait(false)))
                    {
                        // 只需读空请求头，丢弃即可
                    }

                    var callback = ParseCallback(requestLine);
                    if (!callback.IsCallback)
                    {
                        // 浏览器 favicon 等杂项请求：答中文 404 后继续等待真正的回跳
                        await WriteResponseAsync(stream, 404, "Not Found", NotFoundHtml).ConfigureAwait(false);
                        continue;
                    }

                    if (callback.Error is not null)
                    {
                        // 用户在账号云取消授权，或授权服务返回错误：给中文取消页并结束等待
                        await WriteResponseAsync(stream, 200, "OK", CancelledHtml).ConfigureAwait(false);
                        return null;
                    }

                    if (callback.Code is not null)
                    {
                        await WriteResponseAsync(stream, 200, "OK", SuccessHtml).ConfigureAwait(false);
                        return callback.Code;
                    }

                    // 命中了回调路径但既没有 code 也没有 error：提示后继续等待
                    await WriteResponseAsync(stream, 400, "Bad Request", MissingCodeHtml).ConfigureAwait(false);
                }
                catch (OperationCanceledException)
                {
                    return null;
                }
                catch (IOException)
                {
                    // 客户端提前断开，继续等待下一次回跳
                }
            }
        }

        return null;
    }

    /// <summary>解析 HTTP 请求行里的登录回调参数（纯函数，便于单测）。</summary>
    internal static CallbackParseResult ParseCallback(string? requestLine)
    {
        if (string.IsNullOrEmpty(requestLine))
        {
            return default;
        }

        var parts = requestLine.Split(' ', StringSplitOptions.RemoveEmptyEntries);
        if (parts.Length < 2)
        {
            return default;
        }

        var target = parts[1];
        var queryIndex = target.IndexOf('?');
        var path = queryIndex < 0 ? target : target[..queryIndex];
        if (!path.Equals(CallbackPath, StringComparison.OrdinalIgnoreCase))
        {
            return default;
        }

        if (queryIndex < 0)
        {
            return new CallbackParseResult(true, null, null);
        }

        string? code = null;
        string? error = null;
        foreach (var pair in target[(queryIndex + 1)..].Split('&'))
        {
            var eq = pair.IndexOf('=');
            if (eq <= 0)
            {
                continue;
            }

            var key = Decode(pair[..eq]);
            var value = Decode(pair[(eq + 1)..]);
            if (value.Length == 0)
            {
                continue;
            }

            if (key == "code")
            {
                code = value;
            }
            else if (key is "error" or "error_description")
            {
                error = value;
            }
        }

        return new CallbackParseResult(true, code, error);
    }

    private static string Decode(string value)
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

    private static async Task WriteResponseAsync(NetworkStream stream, int status, string reason, string html)
    {
        var body = Encoding.UTF8.GetBytes(html);
        var header =
            $"HTTP/1.1 {status} {reason}\r\n" +
            "Content-Type: text/html; charset=utf-8\r\n" +
            $"Content-Length: {body.Length}\r\n" +
            "Connection: close\r\n\r\n";

        await stream.WriteAsync(Encoding.ASCII.GetBytes(header)).ConfigureAwait(false);
        await stream.WriteAsync(body).ConfigureAwait(false);
        await stream.FlushAsync().ConfigureAwait(false);
    }

    internal const string SuccessHtml = """
        <!doctype html>
        <html lang="zh-CN">
        <head><meta charset="utf-8"><title>Flux 登录</title></head>
        <body style="font-family:system-ui,-apple-system,'Segoe UI',sans-serif;background:#0b0d12;color:#e6e9f0;
                     display:flex;align-items:center;justify-content:center;height:100vh;margin:0">
          <div style="text-align:center">
            <div style="font-size:20px;font-weight:600;margin-bottom:8px">登录成功</div>
            <div style="color:#8b93a7;font-size:13px">请返回 Flux 桌面端继续操作，本页面可以关闭。</div>
          </div>
        </body>
        </html>
        """;

    internal const string CancelledHtml = """
        <!doctype html>
        <html lang="zh-CN">
        <head><meta charset="utf-8"><title>Flux 登录</title></head>
        <body style="font-family:system-ui,-apple-system,'Segoe UI',sans-serif;background:#0b0d12;color:#e6e9f0;
                     display:flex;align-items:center;justify-content:center;height:100vh;margin:0">
          <div style="text-align:center">
            <div style="font-size:20px;font-weight:600;margin-bottom:8px">登录已取消</div>
            <div style="color:#8b93a7;font-size:13px">授权未完成或已被取消，请返回 Flux 桌面端重试，本页面可以关闭。</div>
          </div>
        </body>
        </html>
        """;

    internal const string MissingCodeHtml = """
        <!doctype html>
        <html lang="zh-CN">
        <head><meta charset="utf-8"><title>Flux 登录</title></head>
        <body style="font-family:system-ui,-apple-system,'Segoe UI',sans-serif;background:#0b0d12;color:#e6e9f0;
                     display:flex;align-items:center;justify-content:center;height:100vh;margin:0">
          <div style="text-align:center">
            <div style="font-size:20px;font-weight:600;margin-bottom:8px">登录回调缺少参数</div>
            <div style="color:#8b93a7;font-size:13px">请返回 Flux 桌面端重新发起登录，本页面可以关闭。</div>
          </div>
        </body>
        </html>
        """;

    internal const string NotFoundHtml = """
        <!doctype html>
        <html lang="zh-CN">
        <head><meta charset="utf-8"><title>Flux 登录</title></head>
        <body style="font-family:system-ui,-apple-system,'Segoe UI',sans-serif;background:#0b0d12;color:#e6e9f0;
                     display:flex;align-items:center;justify-content:center;height:100vh;margin:0">
          <div style="text-align:center">
            <div style="font-size:20px;font-weight:600;margin-bottom:8px">未找到该页面</div>
            <div style="color:#8b93a7;font-size:13px">这是 Flux 的本地登录回调服务，请返回桌面端继续操作。</div>
          </div>
        </body>
        </html>
        """;

    public void Dispose() => _listener.Stop();
}

/// <summary>登录回跳解析结果：是否命中回调路径、授权码、授权错误。</summary>
internal readonly record struct CallbackParseResult(bool IsCallback, string? Code, string? Error);
