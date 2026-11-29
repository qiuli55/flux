using Flux.Desktop.Services;
using Xunit;

namespace Flux.Desktop.Tests;

public class CloudAuthServiceTests
{
    [Theory]
    [InlineData("https://flux.qiuli55.top/login")]
    [InlineData("https://flux.qiuli55.top/login?next=http%3A%2F%2F127.0.0.1%3A5555%2Fauth%2Fcallback")]
    [InlineData("http://127.0.0.1:5555/auth/callback")]
    [InlineData("http://localhost:5555/auth/callback")]
    [InlineData("https://[::1]:5555/auth/callback")]
    public void AcceptsAccountCloudHttpsAndControlledLoopback(string loginUrl)
    {
        Assert.Null(CloudAuthService.ValidateLoginUrl(loginUrl));
    }

    [Theory]
    [InlineData("https://flux.app.qiuli55.top/login")]   // 更新 CDN，不是账号云
    [InlineData("https://flux.qiuli55.top.evil.com/login")]
    [InlineData("http://flux.qiuli55.top/login")]          // 账号云必须 https
    [InlineData("https://evil.example.com/login")]
    [InlineData("file:///etc/passwd")]
    [InlineData("javascript:alert(1)")]
    [InlineData("data:text/html,<script>alert(1)</script>")]
    [InlineData("\\\\evil.example.com\\share\\login")]      // UNC
    [InlineData("https://user:pass@flux.qiuli55.top/login")] // userinfo
    [InlineData("")]
    [InlineData("   ")]
    public void RejectsDangerousOrNonWhitelistedLoginUrls(string loginUrl)
    {
        var error = CloudAuthService.ValidateLoginUrl(loginUrl);

        Assert.NotNull(error);
        Assert.Contains("已", error);
        // 错误文案不回显危险原始地址。
        Assert.DoesNotContain("evil", error);
        Assert.DoesNotContain("user:pass", error);
        Assert.DoesNotContain("<script>", error);
    }
}
