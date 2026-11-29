using Flux.Desktop.ViewModels;
using Xunit;

namespace Flux.Desktop.Tests;

public class MainWindowViewModelTests
{
    [Theory]
    [InlineData("https://flux.example.com/", "https://flux.example.com")]
    [InlineData("http://127.0.0.1:8801", "http://127.0.0.1:8801")]
    [InlineData("http://localhost:8801", "http://localhost:8801")]
    [InlineData("http://[::1]:8801", "http://[::1]:8801")]
    [InlineData("flux.example.com", "https://flux.example.com")]
    [InlineData("  https://flux.example.com  ", "https://flux.example.com")]
    public void NormalizeServerUrlAllowsHttpsAndLoopbackHttp(string raw, string expected)
    {
        Assert.Equal(expected, MainWindowViewModel.NormalizeServerUrl(raw));
    }

    [Theory]
    [InlineData("http://flux.example.com")]           // 非回环必须 https
    [InlineData("http://203.0.113.9:8801")]           // 非回环 IP 同样拒绝
    [InlineData("http://127.0.0.1.evil.example.com")] // 前缀伪装不算回环
    [InlineData("https://user:pass@flux.example.com")] // userinfo 泄漏 / 欺骗
    [InlineData("http://user:pass@127.0.0.1:8801")]
    public void NormalizeServerUrlRejectsNonLoopbackHttpAndUserInfo(string raw)
    {
        Assert.Null(MainWindowViewModel.NormalizeServerUrl(raw));
    }

    [Theory]
    [InlineData("")]
    [InlineData("   ")]
    [InlineData("ftp://flux.example.com")]
    [InlineData("file:///etc/passwd")]
    [InlineData("https://")]
    public void NormalizeServerUrlRejectsInvalidOrNonHttp(string raw)
    {
        Assert.Null(MainWindowViewModel.NormalizeServerUrl(raw));
    }

    [Theory]
    [InlineData("https://user:pass@flux.example.com/login?next=x", "https://flux.example.com")]
    [InlineData("http://user:pass@127.0.0.1:8801/callback", "http://127.0.0.1:8801")]
    public void RedactUrlForDisplayRemovesUserInfo(string raw, string expected)
    {
        var redacted = MainWindowViewModel.RedactUrlForDisplay(raw);

        Assert.Equal(expected, redacted);
        Assert.DoesNotContain("user", redacted);
        Assert.DoesNotContain("pass", redacted);
    }

    [Theory]
    [InlineData("127.0.0.1", true)]
    [InlineData("localhost", true)]
    [InlineData("::1", true)]
    [InlineData("[::1]", true)]
    [InlineData("127.0.0.1.evil.example.com", false)]
    [InlineData("flux.example.com", false)]
    public void IsLoopbackHostOnlyAcceptsExplicitLoopback(string host, bool expected)
    {
        Assert.Equal(expected, MainWindowViewModel.IsLoopbackHost(host));
    }
}
