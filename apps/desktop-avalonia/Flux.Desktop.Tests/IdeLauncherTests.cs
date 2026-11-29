using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Flux.Desktop.Services;
using Xunit;

namespace Flux.Desktop.Tests;

public class IdeLauncherTests
{
    private static Func<string, string?> Env(IReadOnlyDictionary<string, string?> values) =>
        key => values.TryGetValue(key, out var value) ? value : null;

    private static readonly Func<string, string?> EmptyEnv = _ => null;

    /// <summary>当前 OS 上「非原生」的分隔符：Windows 为 '/'，其他平台为 '\'。</summary>
    private static char ForeignSeparator =>
        Path.DirectorySeparatorChar == '\\' ? '/' : '\\';

    [Fact]
    public void ApplicationDirectoryIdeWinsOverDataDirectoryEnvironmentAndPath()
    {
        using var temp = new TempDirectory();
        var appDir = temp.Dir("app");
        var dataDir = temp.Dir("data");
        var appIde = temp.File("app", "flux-ide", "VSCodium.exe");
        var dataIde = temp.File("data", "ide", "flux-ide", "VSCodium.exe");
        var envIde = temp.File("env", "Flux.exe");
        var pathIde = temp.File("path", "VSCodium.exe");

        var env = Env(new Dictionary<string, string?>
        {
            ["FLUX_IDE_PATH"] = envIde,
            ["PATH"] = Path.GetDirectoryName(pathIde),
        });

        Assert.Equal(appIde, IdeLauncher.Resolve(appDir, dataDir, env, isWindows: true));
    }

    [Fact]
    public void DataDirectoryIdeWinsOverEnvironment()
    {
        using var temp = new TempDirectory();
        var appDir = temp.Dir("app");
        var dataDir = temp.Dir("data");
        var dataIde = temp.File("data", "ide", "flux-ide", "Flux.exe");
        var envIde = temp.File("env", "Flux.exe");

        var env = Env(new Dictionary<string, string?>
        {
            ["FLUX_IDE_PATH"] = envIde,
        });

        Assert.Equal(dataIde, IdeLauncher.Resolve(appDir, dataDir, env, isWindows: true));
    }

    [Fact]
    public void ExplicitPathWinsOverSystemPath()
    {
        using var temp = new TempDirectory();
        var appDir = temp.Dir("app");
        var dataDir = temp.Dir("data");
        var envIde = temp.File("env", "flux-ide.exe");
        var pathIde = temp.File("path", "VSCodium.exe");

        var env = Env(new Dictionary<string, string?>
        {
            ["FLUX_IDE_PATH"] = envIde,
            ["PATH"] = Path.GetDirectoryName(pathIde),
        });

        Assert.Equal(envIde, IdeLauncher.Resolve(appDir, dataDir, env, isWindows: true));
    }

    [Fact]
    public void ExplicitDirectoryPathAlsoFindsExecutableInBin()
    {
        using var temp = new TempDirectory();
        var appDir = temp.Dir("app");
        var dataDir = temp.Dir("data");
        var ideDir = temp.Dir("解压 目录", "Flux IDE");
        var expected = temp.File("解压 目录", "Flux IDE", "bin", "Flux.exe");

        var env = Env(new Dictionary<string, string?>
        {
            ["FLUX_IDE_PATH"] = ideDir,
        });

        Assert.Equal(expected, IdeLauncher.Resolve(appDir, dataDir, env, isWindows: true));
    }

    [Fact]
    public void FallsBackToPathSearch()
    {
        using var temp = new TempDirectory();
        var appDir = temp.Dir("app");
        var dataDir = temp.Dir("data");
        var pathIde = temp.File("path", "flux-ide.exe");

        var env = Env(new Dictionary<string, string?>
        {
            ["PATH"] = Path.GetDirectoryName(pathIde),
        });

        Assert.Equal(pathIde, IdeLauncher.Resolve(appDir, dataDir, env, isWindows: true));
    }

    [Fact]
    public void LinuxCandidatesUseBinExecutable()
    {
        using var temp = new TempDirectory();
        var appDir = temp.Dir("app");
        var dataDir = temp.Dir("data");
        var expected = temp.File("app", "flux-ide", "bin", "flux-ide");

        Assert.Equal(expected, IdeLauncher.Resolve(appDir, dataDir, EmptyEnv, isWindows: false));
    }

    [Fact]
    public void WindowsCandidatesCoverCommonExecutableNames()
    {
        var candidates = IdeLauncher.RelativeCandidates(isWindows: true);

        Assert.Contains(candidates, c => c.EndsWith("VSCodium.exe", StringComparison.Ordinal));
        Assert.Contains(candidates, c => c.EndsWith("Flux.exe", StringComparison.Ordinal));
        Assert.Contains(candidates, c => c.EndsWith("flux-ide.exe", StringComparison.Ordinal));
        // 用 Path.Combine 表达子目录，避免在 Windows 上写死的 "bin/" 断言失败。
        Assert.Contains(candidates, c => c.EndsWith(Path.Combine("bin", "VSCodium.exe"), StringComparison.Ordinal));
    }

    // 回归：候选路径只能用当前 OS 的原生分隔符，防止相对路径里嵌入 '/' 导致 Windows 混用。
    [Theory]
    [InlineData(true)]
    [InlineData(false)]
    public void CandidatesUseNativeDirectorySeparatorOnly(bool isWindows)
    {
        using var temp = new TempDirectory();
        var appDir = temp.Dir("app");
        var dataDir = temp.Dir("data");

        var candidates = IdeLauncher.Candidates(appDir, dataDir, isWindows).ToArray();

        Assert.NotEmpty(candidates);
        foreach (var candidate in candidates)
        {
            Assert.DoesNotContain(ForeignSeparator, candidate);
        }
    }

    [Fact]
    public void ResolvedPathUsesNativeDirectorySeparatorOnly()
    {
        using var temp = new TempDirectory();
        var appDir = temp.Dir("app");
        var dataDir = temp.Dir("data");
        var expected = temp.File("app", "flux-ide", "bin", "flux-ide");

        var actual = IdeLauncher.Resolve(appDir, dataDir, EmptyEnv, isWindows: false);

        Assert.Equal(expected, actual);
        Assert.NotNull(actual);
        Assert.DoesNotContain(ForeignSeparator, actual!);
    }

    [Fact]
    public void LaunchStartInfoPassesWorkspaceAndTokenWithoutShellQuoting()
    {
        const string executable = "/opt/Flux IDE/flux-ide";
        const string workspace = @"C:\Users\张三\Desktop\Flux 桌面";
        const string serverUrl = "http://127.0.0.1:54321";
        const string token = "token-abc";

        var psi = IdeLauncher.BuildLaunchStartInfo(executable, serverUrl, token, workspace, addNoSandbox: true);

        Assert.Equal(executable, psi.FileName);
        Assert.False(psi.UseShellExecute);
        Assert.Equal(new[] { "--no-sandbox", workspace }, psi.ArgumentList.ToArray());
        Assert.Equal(serverUrl, psi.Environment["FLUX_SERVER_URL"]);
        Assert.Equal(token, psi.Environment["FLUX_AUTH_TOKEN"]);
        Assert.Equal(Path.GetDirectoryName(executable), psi.WorkingDirectory);
    }

    [Fact]
    public void NotInstalledMessageContainsChineseGuidance()
    {
        Assert.Contains("未找到 Flux IDE", IdeLauncher.NotInstalledMessage);
        Assert.Contains("flux-ide", IdeLauncher.NotInstalledMessage);
        Assert.Contains(".flux", IdeLauncher.NotInstalledMessage);
        Assert.Contains("FLUX_IDE_PATH", IdeLauncher.NotInstalledMessage);
    }
}
