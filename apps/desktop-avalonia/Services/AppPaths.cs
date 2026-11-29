using System;
using System.IO;

namespace Flux.Desktop.Services;

/// <summary>
/// 运行时路径解析。探测顺序（便携发行版优先，开发环境兜底）：
/// 1. 应用目录便携布局：<c>&lt;app&gt;/runtime/python/python.exe</c> + <c>&lt;app&gt;/backend/flux/main.py</c>；
/// 2. <c>FLUX_PYTHON</c> / <c>FLUX_REPO_ROOT</c> 环境变量；
/// 3. 开发环境：从 <see cref="AppContext.BaseDirectory"/> 向上查找含 <c>backend/flux/main.py</c>
///    的仓库根，再使用其 <c>.venv</c> 里的 Python。
/// 数据目录默认放在用户主目录的 <c>~/.flux</c>，可用 <c>FLUX_DATA_DIR</c> 覆盖。
/// 所有路径都按原样保留中文与空格，不做截断或转义。
/// </summary>
public static class AppPaths
{
    public static string RepoRoot { get; } = ResolveRepoRoot(AppContext.BaseDirectory, Environment.GetEnvironmentVariable);

    public static string BackendDir { get; } = Path.Combine(RepoRoot, "backend");

    public static string BackendEntryPoint { get; } = Path.Combine(BackendDir, "flux", "main.py");

    public static string PythonExecutable { get; } = ResolvePython(
        AppContext.BaseDirectory,
        RepoRoot,
        Environment.GetEnvironmentVariable,
        OperatingSystem.IsWindows());

    public static string DataDir { get; } = ResolveDataDir(Environment.GetEnvironmentVariable);

    /// <summary>是否为便携发行包布局（backend 或 runtime/python 就在应用目录旁）。</summary>
    public static bool IsPackagedLayout { get; } =
        Directory.Exists(Path.Combine(AppContext.BaseDirectory, "runtime", "python")) ||
        File.Exists(Path.Combine(AppContext.BaseDirectory, "backend", "flux", "main.py"));

    /// <summary>
    /// 解析仓库根（也是便携包的应用目录）。便携布局必须最先命中：
    /// 用户把安装包解压到某个仓库子目录时，若先看 FLUX_REPO_ROOT 或向上查找，
    /// 会错误地连到开发仓库的后端，而不是包内自带的 backend。
    /// </summary>
    internal static string ResolveRepoRoot(string baseDir, Func<string, string?> env)
    {
        if (File.Exists(Path.Combine(baseDir, "backend", "flux", "main.py")))
        {
            return baseDir;
        }

        var explicitRoot = env("FLUX_REPO_ROOT");
        if (!string.IsNullOrWhiteSpace(explicitRoot))
        {
            return explicitRoot!;
        }

        var dir = new DirectoryInfo(baseDir);
        while (dir is not null)
        {
            if (File.Exists(Path.Combine(dir.FullName, "backend", "flux", "main.py")))
            {
                return dir.FullName;
            }

            dir = dir.Parent;
        }

        return baseDir;
    }

    /// <summary>
    /// 解析 Python：便携运行时 → <c>FLUX_PYTHON</c> → 仓库/指定根下的 <c>.venv</c>。
    /// </summary>
    internal static string ResolvePython(
        string baseDir,
        string repoRoot,
        Func<string, string?> env,
        bool isWindows)
    {
        if (HasPortableLayout(baseDir, isWindows))
        {
            return PortablePythonPath(baseDir, isWindows);
        }

        var explicitPython = env("FLUX_PYTHON");
        if (!string.IsNullOrWhiteSpace(explicitPython))
        {
            return explicitPython!;
        }

        return isWindows
            ? Path.Combine(repoRoot, ".venv", "Scripts", "python.exe")
            : Path.Combine(repoRoot, ".venv", "bin", "python");
    }

    /// <summary>便携布局需要 Python 解释器与 backend 同时存在，避免只命中半套文件。</summary>
    internal static bool HasPortableLayout(string baseDir, bool isWindows) =>
        File.Exists(PortablePythonPath(baseDir, isWindows)) &&
        File.Exists(Path.Combine(baseDir, "backend", "flux", "main.py"));

    internal static string PortablePythonPath(string baseDir, bool isWindows) =>
        isWindows
            ? Path.Combine(baseDir, "runtime", "python", "python.exe")
            : Path.Combine(baseDir, "runtime", "python", "bin", "python3");

    internal static string ResolveDataDir(Func<string, string?> env)
    {
        var explicitDir = env("FLUX_DATA_DIR");
        if (!string.IsNullOrWhiteSpace(explicitDir))
        {
            return explicitDir!;
        }

        return Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),
            ".flux");
    }
}
