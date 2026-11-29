using System;
using System.Collections.Generic;
using System.IO;
using Flux.Desktop.Services;
using Xunit;

namespace Flux.Desktop.Tests;

public class AppPathsTests
{
    private static Func<string, string?> Env(IReadOnlyDictionary<string, string?> values) =>
        key => values.TryGetValue(key, out var value) ? value : null;

    private static readonly Func<string, string?> EmptyEnv = _ => null;

    [Fact]
    public void PortableLayoutWinsOverVenvAndExplicitEnvironment()
    {
        using var temp = new TempDirectory();
        // 故意带上中文与空格，确认路径不被截断或改写
        var baseDir = temp.Dir("张三", "Flux 桌面");
        var portablePython = temp.File("张三", "Flux 桌面", "runtime", "python", "python.exe");
        temp.File("张三", "Flux 桌面", "backend", "flux", "main.py");
        var venvPython = temp.File("张三", "Flux 桌面", ".venv", "Scripts", "python.exe");

        var env = Env(new Dictionary<string, string?>
        {
            ["FLUX_REPO_ROOT"] = temp.Dir("另一个仓库"),
            ["FLUX_PYTHON"] = venvPython,
        });

        Assert.Equal(baseDir, AppPaths.ResolveRepoRoot(baseDir, env));
        Assert.Equal(portablePython, AppPaths.ResolvePython(baseDir, baseDir, env, isWindows: true));
        Assert.True(AppPaths.HasPortableLayout(baseDir, isWindows: true));
    }

    [Fact]
    public void ExplicitPythonWinsWhenPortableLayoutMissing()
    {
        using var temp = new TempDirectory();
        var baseDir = temp.Dir("app");
        var repoRoot = temp.Dir("repo");
        var explicitPython = temp.File("工具", "自定义 Python", "python.exe");

        var env = Env(new Dictionary<string, string?>
        {
            ["FLUX_PYTHON"] = explicitPython,
        });

        Assert.False(AppPaths.HasPortableLayout(baseDir, isWindows: true));
        Assert.Equal(explicitPython, AppPaths.ResolvePython(baseDir, repoRoot, env, isWindows: true));
    }

    [Fact]
    public void FallsBackToVenvUnderResolvedRepoRoot()
    {
        using var temp = new TempDirectory();
        var baseDir = temp.Dir("app");
        var repoRoot = temp.Dir("仓库 根");

        var windowsPython = AppPaths.ResolvePython(baseDir, repoRoot, EmptyEnv, isWindows: true);
        var linuxPython = AppPaths.ResolvePython(baseDir, repoRoot, EmptyEnv, isWindows: false);

        Assert.Equal(Path.Combine(repoRoot, ".venv", "Scripts", "python.exe"), windowsPython);
        Assert.Equal(Path.Combine(repoRoot, ".venv", "bin", "python"), linuxPython);
    }

    [Fact]
    public void RepoRootComesFromEnvironmentWhenNoPortableBackend()
    {
        using var temp = new TempDirectory();
        var baseDir = temp.Dir("app");
        var repoRoot = temp.Dir("仓库 根");
        temp.File("仓库 根", "backend", "flux", "main.py");

        var env = Env(new Dictionary<string, string?>
        {
            ["FLUX_REPO_ROOT"] = repoRoot,
        });

        Assert.Equal(repoRoot, AppPaths.ResolveRepoRoot(baseDir, env));
    }

    [Fact]
    public void RepoRootWalksUpToDeveloperCheckout()
    {
        using var temp = new TempDirectory();
        temp.File("backend", "flux", "main.py");
        var binDir = temp.Dir("apps", "desktop-avalonia", "bin", "Debug", "net8.0");

        Assert.Equal(temp.Root, AppPaths.ResolveRepoRoot(binDir, EmptyEnv));
    }

    [Fact]
    public void DataDirHonoursOverrideAndDefaultsToUserProfile()
    {
        using var temp = new TempDirectory();
        var custom = temp.Dir("数据 目录", ".flux-自定义");

        Assert.Equal(custom, AppPaths.ResolveDataDir(Env(new Dictionary<string, string?>
        {
            ["FLUX_DATA_DIR"] = custom,
        })));

        var fallback = AppPaths.ResolveDataDir(EmptyEnv);
        Assert.True(Path.IsPathRooted(fallback));
        Assert.EndsWith(".flux", fallback);
    }

    [Fact]
    public void PortablePythonPathUsesRuntimeDirectory()
    {
        using var temp = new TempDirectory();

        Assert.Equal(
            Path.Combine(temp.Root, "runtime", "python", "python.exe"),
            AppPaths.PortablePythonPath(temp.Root, isWindows: true));
        Assert.Equal(
            Path.Combine(temp.Root, "runtime", "python", "bin", "python3"),
            AppPaths.PortablePythonPath(temp.Root, isWindows: false));
    }
}
