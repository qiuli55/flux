using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Sockets;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using Flux.Desktop.Services;
using Xunit;

namespace Flux.Desktop.Tests;

public class LoopbackCodeListenerTests
{
    [Fact]
    public void BindsOnlyToLoopback()
    {
        using var listener = new LoopbackCodeListener();

        Assert.Equal(IPAddress.Loopback, listener.BoundAddress);
        Assert.StartsWith("http://127.0.0.1:", listener.CallbackUrl);
        Assert.EndsWith("/auth/callback", listener.CallbackUrl);
    }

    [Theory]
    [InlineData("GET /auth/callback?code=abc123&state=x HTTP/1.1", true, "abc123", null)]
    [InlineData("GET /auth/callback?state=x&code=a%2Bb HTTP/1.1", true, "a+b", null)]
    [InlineData("GET /auth/callback?error=access_denied HTTP/1.1", true, null, "access_denied")]
    [InlineData("GET /auth/callback?error_description=%E5%B7%B2%E5%8F%96%E6%B6%88 HTTP/1.1", true, null, "已取消")]
    [InlineData("GET /auth/callback HTTP/1.1", true, null, null)]
    [InlineData("GET /favicon.ico HTTP/1.1", false, null, null)]
    [InlineData("GET /other?code=abc HTTP/1.1", false, null, null)]
    [InlineData("", false, null, null)]
    public void ParsesCallbackQuery(string requestLine, bool isCallback, string? code, string? error)
    {
        var result = LoopbackCodeListener.ParseCallback(requestLine);

        Assert.Equal(isCallback, result.IsCallback);
        Assert.Equal(code, result.Code);
        Assert.Equal(error, result.Error);
    }

    [Fact]
    public void CallbackPagesAreSimplifiedChinese()
    {
        Assert.Contains("登录成功", LoopbackCodeListener.SuccessHtml);
        Assert.Contains("登录已取消", LoopbackCodeListener.CancelledHtml);
        Assert.Contains("缺少参数", LoopbackCodeListener.MissingCodeHtml);
        Assert.Contains("未找到该页面", LoopbackCodeListener.NotFoundHtml);
        Assert.Contains("lang=\"zh-CN\"", LoopbackCodeListener.SuccessHtml);
    }

    [Fact]
    public async Task TimeoutReturnsNullWithoutHanging()
    {
        using var listener = new LoopbackCodeListener();
        var stopwatch = Stopwatch.StartNew();

        var code = await listener.WaitForCodeAsync(TimeSpan.FromMilliseconds(200)).WaitAsync(TimeSpan.FromSeconds(5));

        Assert.Null(code);
        Assert.True(stopwatch.Elapsed < TimeSpan.FromSeconds(5));
    }

    [Fact]
    public async Task CancellationReturnsNullWithoutHanging()
    {
        using var listener = new LoopbackCodeListener();
        using var cts = new CancellationTokenSource();
        cts.Cancel();

        var code = await listener.WaitForCodeAsync(TimeSpan.FromSeconds(5), cts.Token)
            .WaitAsync(TimeSpan.FromSeconds(5));

        Assert.Null(code);
    }

    [Fact]
    public async Task ReceivesCodeOverLoopbackAndShowsChineseSuccessPage()
    {
        using var listener = new LoopbackCodeListener();
        using var http = new HttpClient(new HttpClientHandler { UseProxy = false });

        var wait = listener.WaitForCodeAsync(TimeSpan.FromSeconds(5));
        using var response = await http.GetAsync(listener.CallbackUrl + "?code=abc123").WaitAsync(TimeSpan.FromSeconds(5));
        var html = await response.Content.ReadAsStringAsync();

        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        Assert.Contains("登录成功", html);
        Assert.Equal("abc123", await wait.WaitAsync(TimeSpan.FromSeconds(5)));
    }

    [Fact]
    public async Task AuthorizationErrorShowsCancelPageAndReturnsNull()
    {
        using var listener = new LoopbackCodeListener();
        using var http = new HttpClient(new HttpClientHandler { UseProxy = false });

        var wait = listener.WaitForCodeAsync(TimeSpan.FromSeconds(5));
        using var response = await http.GetAsync(listener.CallbackUrl + "?error=access_denied")
            .WaitAsync(TimeSpan.FromSeconds(5));
        var html = await response.Content.ReadAsStringAsync();

        Assert.Contains("登录已取消", html);
        Assert.Null(await wait.WaitAsync(TimeSpan.FromSeconds(5)));
    }

    [Fact]
    public async Task OverlongRequestLineIsRejectedAndListenerKeepsWaiting()
    {
        using var listener = new LoopbackCodeListener();
        var wait = listener.WaitForCodeAsync(TimeSpan.FromSeconds(10));

        // 发一条超过上限的请求行并半关闭发送端：服务端应回 431，而不是挂死。
        using (var tcp = new TcpClient())
        {
            await tcp.ConnectAsync(IPAddress.Loopback, listener.Port)
                .WaitAsync(TimeSpan.FromSeconds(5));
            using var stream = tcp.GetStream();
            var requestLine = "GET /" +
                new string('a', LoopbackCodeListener.MaxRequestLineLength + 200) +
                " HTTP/1.1\r\n";
            await stream.WriteAsync(Encoding.ASCII.GetBytes(requestLine))
                .AsTask().WaitAsync(TimeSpan.FromSeconds(5));
            tcp.Client.Shutdown(SocketShutdown.Send);

            using var reader = new StreamReader(stream, Encoding.ASCII);
            var statusLine = await reader.ReadLineAsync().WaitAsync(TimeSpan.FromSeconds(5));
            Assert.NotNull(statusLine);
            Assert.Contains("431", statusLine!);
        }

        // 监听器没有被超长请求弄挂：后续合法的登录回跳仍能收到。
        using var http = new HttpClient(new HttpClientHandler { UseProxy = false });
        using var response = await http.GetAsync(listener.CallbackUrl + "?code=after-too-long")
            .WaitAsync(TimeSpan.FromSeconds(5));

        Assert.Equal(HttpStatusCode.OK, response.StatusCode);
        Assert.Equal("after-too-long", await wait.WaitAsync(TimeSpan.FromSeconds(5)));
    }

    [Fact]
    public async Task UnrelatedRequestGetsChinese404AndListenerKeepsWaiting()
    {
        using var listener = new LoopbackCodeListener();
        using var http = new HttpClient(new HttpClientHandler { UseProxy = false });

        var wait = listener.WaitForCodeAsync(TimeSpan.FromSeconds(5));
        using var favicon = await http.GetAsync($"http://127.0.0.1:{listener.Port}/favicon.ico")
            .WaitAsync(TimeSpan.FromSeconds(5));
        var html = await favicon.Content.ReadAsStringAsync();

        Assert.Equal(HttpStatusCode.NotFound, favicon.StatusCode);
        Assert.Contains("未找到该页面", html);

        using var callback = await http.GetAsync(listener.CallbackUrl + "?code=xyz")
            .WaitAsync(TimeSpan.FromSeconds(5));
        Assert.Equal("xyz", await wait.WaitAsync(TimeSpan.FromSeconds(5)));
    }
}
