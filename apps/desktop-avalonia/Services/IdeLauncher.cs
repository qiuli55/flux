using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;

namespace Flux.Desktop.Services;

/// <summary>
/// 拉起独立的 Flux IDE（VSCodium 底座 + Flux 扩展的打包产物，运行在自己的窗口里）。
/// 查找顺序：应用目录旁的 <c>flux-ide/</c> → 数据目录 <c>~/.flux/ide/</c> →
/// <c>FLUX_IDE_PATH</c>（文件或目录）→ 系统 PATH。
/// 工作区与后端地址都通过 <see cref="ProcessStartInfo.ArgumentList"/> /
/// <see cref="ProcessStartInfo.Environment"/> 传递，兼容中文与空格路径。
/// </summary>
public static class IdeLauncher
{
    internal const string NotInstalledMessage =
        "未找到 Flux IDE。请把 Flux IDE 解压到应用目录的 flux-ide\\ 下，" +
        "或当前用户目录的 .flux\\ide\\；也可用环境变量 FLUX_IDE_PATH 指向可执行文件。";

    private static Process? _process;

    /// <summary>已解析到的可执行文件；没装 IDE 时为 null。</summary>
    public static string? Executable { get; } = Resolve(
        AppContext.BaseDirectory,
        AppPaths.DataDir,
        Environment.GetEnvironmentVariable,
        OperatingSystem.IsWindows());

    public static bool IsAvailable => Executable is not null;

    /// <summary>
    /// 打开 IDE 窗口；已在运行就复用，不重复拉起。
    /// <paramref name="serverUrl"/> 会以 FLUX_SERVER_URL 传给 IDE 里的 Flux 扩展——
    /// 桌面端后端起在随机端口，不传的话扩展会退回 8000/用户设置里的地址，连不到本进程拉起的后端。
    /// <paramref name="workspaceDir"/> 作为位置参数交给 IDE，直接打开当前工作区。
    /// <paramref name="authToken"/> 由调用方传入本会话后端令牌，只写入 IDE 子进程环境，
    /// 不从桌面进程自身的环境变量读取（避免泄漏给不相干的子进程）。
    /// </summary>
    public static bool Launch(
        out string message,
        string? serverUrl = null,
        string? workspaceDir = null,
        string? authToken = null)
    {
        AppLog.Info($"IDE 启动请求 · exe={Executable ?? "null"} · active={(IsProcessAlive() ? _process!.Id.ToString() : "none")}");

        if (Executable is null)
        {
            message = NotInstalledMessage;
            AppLog.Warn(message);
            return false;
        }

        if (IsProcessAlive())
        {
            if (TryActivate())
            {
                message = "已切换到 Flux IDE 窗口";
                AppLog.Info($"Flux IDE 已在运行 · pid={_process!.Id} · 切换成功");
                return true;
            }

            if (HasWindow())
            {
                message = "Flux IDE 窗口已打开";
                AppLog.Info($"Flux IDE 已在运行 · pid={_process!.Id} · 窗口存在但无法激活");
                return true;
            }

            // 进程还在但界面已经不在了（IDE 崩溃/窗口被关）：丢掉旧引用，重新拉起
            AppLog.Warn($"Flux IDE 进程 {_process!.Id} 存活但找不到窗口，重新启动");
            _process.Dispose();
            _process = null;
        }

        try
        {
            // Chromium 内核以 root 运行会因沙箱拒绝启动，这里补上开关
            var addNoSandbox = !OperatingSystem.IsWindows() && Environment.UserName == "root";
            var psi = BuildLaunchStartInfo(Executable, serverUrl, authToken, workspaceDir, addNoSandbox);

            _process = Process.Start(psi);
            if (_process is null)
            {
                message = "启动 Flux IDE 失败";
                AppLog.Error(message);
                return false;
            }

            message = "已打开 Flux IDE 窗口";
            AppLog.Info($"已启动 Flux IDE：{Executable} (pid={_process.Id})");
            return true;
        }
        catch (Exception ex)
        {
            message = $"启动 Flux IDE 失败：{ex.Message}";
            AppLog.Error(message, ex);
            return false;
        }
    }

    /// <summary>
    /// 构造 IDE 启动信息（不启动进程，便于单测）：
    /// 工作区走 ArgumentList，后端地址与令牌走环境变量，中文/空格不会被 shell 拆分。
    /// </summary>
    internal static ProcessStartInfo BuildLaunchStartInfo(
        string executable,
        string? serverUrl,
        string? authToken,
        string? workspaceDir,
        bool addNoSandbox)
    {
        var psi = new ProcessStartInfo
        {
            FileName = executable,
            WorkingDirectory = Path.GetDirectoryName(executable) ?? AppContext.BaseDirectory,
            UseShellExecute = false,
        };

        if (addNoSandbox)
        {
            psi.ArgumentList.Add("--no-sandbox");
        }

        if (!string.IsNullOrWhiteSpace(workspaceDir))
        {
            // VSCodium 接受把目录作为位置参数；ArgumentList 会自动处理引号与空格。
            psi.ArgumentList.Add(workspaceDir!);
        }

        if (!string.IsNullOrWhiteSpace(serverUrl))
        {
            psi.Environment["FLUX_SERVER_URL"] = serverUrl!;
        }

        if (!string.IsNullOrWhiteSpace(authToken))
        {
            psi.Environment["FLUX_AUTH_TOKEN"] = authToken!;
        }

        return psi;
    }

    /// <summary>跟踪的 IDE 进程是否还活着；已退出就丢掉引用，下次点击重新拉起。</summary>
    private static bool IsProcessAlive()
    {
        if (_process is null)
        {
            return false;
        }

        try
        {
            if (!_process.HasExited)
            {
                return true;
            }
        }
        catch
        {
            // 进程对象失效（已释放 / 无法查询）按已退出处理
        }

        _process.Dispose();
        _process = null;
        return false;
    }

    /// <summary>IDE 是否还有可见窗口；判定不了时按「有」处理，避免重复拉起。</summary>
    private static bool HasWindow()
    {
        if (_process is null)
        {
            return false;
        }

        if (OperatingSystem.IsWindows())
        {
            try
            {
                _process.Refresh();
                return _process.MainWindowHandle != IntPtr.Zero;
            }
            catch
            {
                return true;
            }
        }

        try
        {
            var psi = new ProcessStartInfo("xdotool")
            {
                UseShellExecute = false,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
            };
            psi.ArgumentList.Add("search");
            psi.ArgumentList.Add("--name");
            psi.ArgumentList.Add("Flux IDE");

            using var proc = Process.Start(psi);
            if (proc is null)
            {
                return true;
            }

            proc.WaitForExit(1000);
            return !proc.HasExited || proc.ExitCode == 0;
        }
        catch
        {
            return true;
        }
    }

    /// <summary>把已在运行的 IDE 窗口切到前台；做不到就返回 false（不影响调用方）。</summary>
    private static bool TryActivate()
    {
        if (!IsProcessAlive())
        {
            return false;
        }

        try
        {
            if (OperatingSystem.IsWindows())
            {
                _process!.Refresh();
                var handle = _process.MainWindowHandle;
                if (handle == IntPtr.Zero)
                {
                    return false;
                }

                ShowWindow(handle, SwRestore);
                return SetForegroundWindow(handle);
            }

            // Linux 没有统一的激活接口：优先 wmctrl，其次 xdotool，缺哪个跳过哪个
            if (RunActivate("wmctrl", new[] { "-a", "Flux IDE" }))
            {
                return true;
            }

            return RunActivate("xdotool", new[] { "search", "--name", "Flux IDE", "windowactivate", "%@" });
        }
        catch
        {
            return false;
        }
    }

    private static bool RunActivate(string fileName, string[] args)
    {
        try
        {
            var psi = new ProcessStartInfo(fileName)
            {
                UseShellExecute = false,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
            };
            foreach (var arg in args)
            {
                psi.ArgumentList.Add(arg);
            }

            using var proc = Process.Start(psi);
            if (proc is null)
            {
                return false;
            }

            proc.WaitForExit(1000);
            return proc.HasExited && proc.ExitCode == 0;
        }
        catch
        {
            return false;
        }
    }

    /// <summary>
    /// 解析 IDE 可执行文件。顺序固定为：应用目录 → 数据目录 → FLUX_IDE_PATH → PATH。
    /// 应用目录优先，保证便携包自带的 IDE 不被机器上旧版本覆盖。
    /// </summary>
    internal static string? Resolve(
        string baseDir,
        string dataDir,
        Func<string, string?> env,
        bool isWindows)
    {
        foreach (var candidate in Candidates(baseDir, dataDir, isWindows))
        {
            if (File.Exists(candidate))
            {
                return candidate;
            }
        }

        var explicitPath = env("FLUX_IDE_PATH");
        if (!string.IsNullOrWhiteSpace(explicitPath))
        {
            if (File.Exists(explicitPath))
            {
                return explicitPath;
            }

            // 允许用户指向解压后的 IDE 目录，而不是精确到 exe。
            if (Directory.Exists(explicitPath))
            {
                foreach (var name in ExecutableNames(isWindows))
                {
                    var direct = Path.Combine(explicitPath, name);
                    if (File.Exists(direct))
                    {
                        return direct;
                    }

                    var inBin = Path.Combine(explicitPath, "bin", name);
                    if (File.Exists(inBin))
                    {
                        return inBin;
                    }
                }
            }
        }

        return FromPath(env, isWindows);
    }

    internal static IEnumerable<string> Candidates(string baseDir, string dataDir, bool isWindows)
    {
        foreach (var relative in RelativeCandidates(isWindows))
        {
            // 相对候选本身已经用 Path.Combine 分段拼好；再规范一次，确保 baseDir
            // 里夹带的混合分隔符（如 "C:/app"）在 Windows 上也统一成 '\'。
            yield return Path.GetFullPath(Path.Combine(baseDir, relative));
            yield return Path.GetFullPath(Path.Combine(dataDir, "ide", relative));
        }
    }

    // 相对候选一律用 Path.Combine 的分段参数拼接，绝不在字符串里写字面 '/' 或 '\'，
    // 这样 Windows 与 Linux 都会得到各自原生的 Path.DirectorySeparatorChar。
    internal static string[] RelativeCandidates(bool isWindows) =>
        isWindows
            ? new[]
            {
                Path.Combine("flux-ide", "VSCodium.exe"),
                Path.Combine("flux-ide", "Flux.exe"),
                Path.Combine("flux-ide", "flux-ide.exe"),
                Path.Combine("flux-ide", "bin", "VSCodium.exe"),
                Path.Combine("flux-ide", "bin", "Flux.exe"),
                Path.Combine("flux-ide", "bin", "flux-ide.exe"),
            }
            : new[]
            {
                Path.Combine("flux-ide", "bin", "flux-ide"),
                Path.Combine("flux-ide", "bin", "codium"),
                Path.Combine("flux-ide", "flux-ide"),
            };

    internal static string[] ExecutableNames(bool isWindows) =>
        isWindows
            ? new[] { "VSCodium.exe", "Flux.exe", "flux-ide.exe" }
            : new[] { "flux-ide", "codium" };

    private static string? FromPath(Func<string, string?> env, bool isWindows)
    {
        var path = env("PATH") ?? "";
        foreach (var dir in path.Split(Path.PathSeparator))
        {
            if (string.IsNullOrWhiteSpace(dir))
            {
                continue;
            }

            foreach (var name in ExecutableNames(isWindows))
            {
                var candidate = Path.Combine(dir, name);
                if (File.Exists(candidate))
                {
                    return candidate;
                }
            }
        }

        return null;
    }

    private const int SwRestore = 9;

    [DllImport("user32.dll")]
    private static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);

    [DllImport("user32.dll")]
    private static extern bool SetForegroundWindow(IntPtr hWnd);
}
