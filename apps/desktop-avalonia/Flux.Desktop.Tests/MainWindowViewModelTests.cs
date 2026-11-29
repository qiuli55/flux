using Flux.Desktop.ViewModels;
using Xunit;

namespace Flux.Desktop.Tests;

public class MainWindowViewModelTests
{
    [Theory]
    [InlineData("https://flux.example.com/", "https://flux.example.com")]
    [InlineData("http://127.0.0.1:8801", "http://127.0.0.1:8801")]
    [InlineData("flux.example.com", "https://flux.example.com")]
    [InlineData("  https://flux.example.com  ", "https://flux.example.com")]
    public void NormalizeServerUrlAcceptsHttpAndDefaultsToHttps(string raw, string expected)
    {
        Assert.Equal(expected, MainWindowViewModel.NormalizeServerUrl(raw));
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
}
