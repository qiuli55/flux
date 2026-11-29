using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.IO;
using System.Net;
using System.Net.Http;
using System.Net.Http.Headers;
using System.Net.Sockets;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace Flux.Desktop.Services;

/// <summary>
/// 以子进程方式拉起本地 Python 后端（uvicorn），并等待 /api/v1/health 就绪。
/// 端口随机分配，避免与本机常驻实例（8801）冲突。
/// 进程参数一律通过 <see cref="ProcessStartInfo.ArgumentList"/> 传递，
/// 环境变量通过 <see cref="ProcessStartInfo.Environment"/> 传递，避免手工拼命令行时
/// 中文、空格或引号被 shell 解释。
/// </summary>
public sealed class BackendHost : IDisposable
{
    private const int HealthTimeoutSeconds = 90;

    private readonly object _logLock = new();
    private readonly Queue<string> _logTail = new();

    private Process? _process;

    public int Port { get; private set; }

    public string BaseUrl => $"http://127.0.0.1:{Port}";

    /// <summary>
    /// 本次会话的后端访问令牌（32 字节随机数的 64 位小写 hex）。
    /// 只经 <see cref="ProcessStartInfo.Environment"/> 交给 uvicorn 子进程，
    /// 不进命令行、不写日志；桌面端 HTTP 客户端与 IDE 子进程也复用它。
    /// </summary>
    public string AuthToken { get; private set; } = "";

    public string LogTail
    {
        get
        {
            lock (_logLock)
            {
                return string.Join(Environment.NewLine, _logTail);
            }
        }
    }

    public async Task StartAsync(string? cloudReturnUrl, CancellationToken ct = default)
    {
        // 上次启动若在健康检查 / 迁移阶段失败，可能留下仍在监听的 uvicorn。
        // 先清掉旧引用，避免这次直接覆盖 _process 把旧进程变成无人管理的残留。
        Dispose();
        AuthToken = string.Empty;

        if (!File.Exists(AppPaths.PythonExecutable))
        {
            throw new FileNotFoundException(
                BuildMissingPythonMessage(AppPaths.PythonExecutable, AppPaths.IsPackagedLayout));
        }

        if (!File.Exists(AppPaths.BackendEntryPoint))
        {
            throw new FileNotFoundException(
                $"未找到后端代码：{AppPaths.BackendEntryPoint}{Environment.NewLine}" +
                "便携包请确认 backend 目录与 Flux.Desktop.exe 位于同一目录；" +
                "开发环境请用 FLUX_REPO_ROOT 指向仓库根。");
        }

        var dataDir = EnsureDataDir();
        // 全新机器上库文件可能是空的；后端不会自己建表，必须先迁移到 head
        await RunMigrationsAsync(dataDir, ct).ConfigureAwait(false);
        Port = GetFreePort();
        AuthToken = GenerateAuthToken();

        var psi = CreateUvicornStartInfo(
            AppPaths.PythonExecutable,
            AppPaths.BackendDir,
            dataDir,
            Port,
            cloudReturnUrl,
            AuthToken);

        _process = new Process { StartInfo = psi, EnableRaisingEvents = true };
        _process.OutputDataReceived += (_, e) => AppendLog(e.Data);
        _process.ErrorDataReceived += (_, e) => AppendLog(e.Data);

        try
        {
            _process.Start();
            _process.BeginOutputReadLine();
            _process.BeginErrorReadLine();

            await WaitForHealthAsync(ct).ConfigureAwait(false);
        }
        catch
        {
            // 健康检查失败时先杀掉已经拉起的进程，避免它在随机端口上继续监听。
            Dispose();
            throw;
        }
    }

    /// <summary>每次拉起后端生成一颗新的会话令牌（32 字节 → 64 位小写 hex）。</summary>
    internal static string GenerateAuthToken()
        => Convert.ToHexString(RandomNumberGenerator.GetBytes(32)).ToLowerInvariant();

    /// <summary>
    /// 构造 uvicorn 启动信息（不启动进程，便于单测检查参数与环境变量）。
    /// </summary>
    internal static ProcessStartInfo CreateUvicornStartInfo(
        string python,
        string backendDir,
        string dataDir,
        int port,
        string? cloudReturnUrl,
        string authToken,
        Func<string, string?>? envReader = null)
    {
        var psi = new ProcessStartInfo
        {
            FileName = python,
            WorkingDirectory = backendDir,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8,
        };

        // 便携 embeddable Python 的 ._pth 会关闭环境变量（isolated 模式），
        // PYTHONUTF8 不再生效，因此显式加 -X utf8 保证中文路径 / 日志不乱码。
        foreach (var arg in new[]
                 {
                     "-X", "utf8",
                     "-m", "uvicorn", "flux.main:create_app", "--factory",
                     "--host", "127.0.0.1", "--port", port.ToString(CultureInfo.InvariantCulture),
                 })
        {
            psi.ArgumentList.Add(arg);
        }

        ApplyBackendEnvironment(psi, backendDir, dataDir, port, authToken, envReader);

        if (!string.IsNullOrWhiteSpace(cloudReturnUrl))
        {
            psi.Environment["FLUX_CLOUD_RETURN_URL"] = cloudReturnUrl!;
        }

        return psi;
    }

    /// <summary>
    /// 统一注入后端子进程环境。Python 必须强制 UTF-8：Windows 默认代码页会让
    /// 中文路径 / 日志 / 模型输出在子进程里乱码甚至抛 UnicodeEncodeError。
    /// </summary>
    internal static void ApplyBackendEnvironment(
        ProcessStartInfo psi,
        string backendDir,
        string dataDir,
        int port,
        string authToken,
        Func<string, string?>? envReader = null)
    {
        var env = psi.Environment;
        envReader ??= Environment.GetEnvironmentVariable;

        env["PYTHONPATH"] = backendDir;
        env["PYTHONUTF8"] = "1";
        env["PYTHONIOENCODING"] = "utf-8";
        // 令牌只走子进程环境：每个桌面会话一颗，重启即换。
        // 同时关掉后端的回环免鉴权例外，强制同机请求也带 Bearer。
        env["FLUX_AUTH_TOKEN"] = authToken;
        env["FLUX_ALLOW_LOOPBACK_NO_AUTH"] = "false";
        env["FLUX_DATA_DIR"] = dataDir;
        env["FLUX_DATABASE_URL"] = BuildDatabaseUrl(dataDir);
        env["FLUX_WORKSPACE_ROOT"] = Env(envReader, "FLUX_WORKSPACE_ROOT") ?? Path.Combine(dataDir, "workspace");
        env["FLUX_LOG_DIR"] = Env(envReader, "FLUX_LOG_DIR") ?? Path.Combine(dataDir, "logs");
        env["FLUX_CLOUD_LOGIN_REQUIRED"] = Env(envReader, "FLUX_CLOUD_LOGIN_REQUIRED") ?? "1";
        // 端口是随机分配的，DSH 的 MCP 端点默认指向 8000 会连不上自己的后端，
        // 导致每次 Run 都以「flux-mcp 初始化失败」告终。这里显式指回本进程拉起的后端。
        env["FLUX_DSH_MCP_URL"] = Env(envReader, "FLUX_DSH_MCP_URL") ?? $"http://127.0.0.1:{port}/mcp";

        // 子进程会继承当前进程的 HTTP(S)_PROXY。若它指向失效代理（本机常见）或与
        // 账号云不兼容的代理，后端回源 flux.qiuli55.top 的 httpx 调用会直接连接失败，
        // 表现为 /cloud/exchange 报「登录码兑换失败：All connection attempts failed」。
        // 账号云是境内直连可达的，这里清掉继承来的代理设置，让后端直连。
        foreach (var key in new[]
                 {
                     "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
                     "http_proxy", "https_proxy", "all_proxy",
                 })
        {
            env.Remove(key);
        }

        env["NO_PROXY"] = "127.0.0.1,localhost";
        env["no_proxy"] = "127.0.0.1,localhost";
    }

    /// <summary>
    /// 生成 SQLite 连接串。
    /// 关键点：SQLAlchemy 不会对 SQLite 数据库路径做 percent-decode。把中文或空格
    /// 编码成 <c>%E5%BC%A0</c> / <c>%20</c> 会让它去找一个名字里带百分号的文件，
    /// 所以这里保留中文与空格原样，只归一分隔符（Windows 反斜杠 → 正斜杠、去掉尾部斜杠）。
    /// Windows 文件名不允许 <c>?</c>，因此无需处理 URL query 分隔符。
    /// </summary>
    internal static string BuildDatabaseUrl(string dataDir)
    {
        var normalized = NormalizeUrlPath(dataDir);
        return $"sqlite+aiosqlite:///{normalized}/flux.db";
    }

    internal static string NormalizeUrlPath(string path)
    {
        var normalized = path.Replace('\\', '/');
        while (normalized.Length > 1 && normalized.EndsWith("/", StringComparison.Ordinal))
        {
            normalized = normalized[..^1];
        }

        return normalized;
    }

    internal static string BuildMissingPythonMessage(string pythonPath, bool packagedLayout) =>
        packagedLayout
            ? $"未找到便携 Python 运行时：{pythonPath}{Environment.NewLine}" +
              "请重新解压完整的 Flux 安装包（runtime\\python 与 backend 必须和 Flux.Desktop.exe 位于同一目录）。"
            : $"未找到后端 Python 解释器：{pythonPath}{Environment.NewLine}" +
              "开发环境请先在仓库根创建 .venv 并安装 backend/requirements.txt；" +
              "也可用 FLUX_PYTHON 指定解释器，或用 FLUX_REPO_ROOT 指定仓库根。";

    /// <summary>构造数据库迁移启动信息（不启动进程，便于单测）。</summary>
    internal static ProcessStartInfo CreateMigrationStartInfo(
        string python,
        string backendDir,
        string dataDir,
        Func<string, string?>? envReader = null)
    {
        var dbUrl = BuildDatabaseUrl(dataDir);
        var psi = new ProcessStartInfo
        {
            FileName = python,
            WorkingDirectory = backendDir,
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8,
        };

        foreach (var arg in new[] { "-X", "utf8", "-m", "alembic", "-x", $"db_url={dbUrl}", "upgrade", "head" })
        {
            psi.ArgumentList.Add(arg);
        }

        psi.Environment["PYTHONPATH"] = backendDir;
        psi.Environment["PYTHONUTF8"] = "1";
        psi.Environment["PYTHONIOENCODING"] = "utf-8";
        psi.Environment["FLUX_DATA_DIR"] = dataDir;
        psi.Environment["FLUX_DATABASE_URL"] = dbUrl;
        return psi;
    }

    /// <summary>用仓库内的 alembic 把用户数据目录的 SQLite 迁到 head（幂等）。</summary>
    private static async Task RunMigrationsAsync(string dataDir, CancellationToken ct)
    {
        var psi = CreateMigrationStartInfo(AppPaths.PythonExecutable, AppPaths.BackendDir, dataDir);

        using var process = Process.Start(psi)
            ?? throw new InvalidOperationException("无法启动数据库迁移进程");
        var stdout = process.StandardOutput.ReadToEndAsync(ct);
        var stderr = process.StandardError.ReadToEndAsync(ct);
        await process.WaitForExitAsync(ct).ConfigureAwait(false);
        if (process.ExitCode != 0)
        {
            throw new InvalidOperationException(
                $"数据库迁移失败（退出码 {process.ExitCode}）。{Environment.NewLine}" +
                $"{await stdout.ConfigureAwait(false)}{Environment.NewLine}{await stderr.ConfigureAwait(false)}");
        }
    }

    public async Task WaitForHealthAsync(CancellationToken ct = default)
    {
        var deadline = DateTime.UtcNow.AddSeconds(HealthTimeoutSeconds);
        // 探活走本机回环，必须显式关闭代理：HttpClient 默认读取 HTTP_PROXY/HTTPS_PROXY，
        // 且不会自动绕过 127.0.0.1，机器上失效的代理会让探活恒失败。
        using var handler = new HttpClientHandler { UseProxy = false };
        using var http = new HttpClient(handler) { Timeout = TimeSpan.FromSeconds(5) };
        // 桌面分发版关闭了回环免鉴权，探活也必须带本会话令牌。
        http.DefaultRequestHeaders.Authorization =
            new AuthenticationHeaderValue("Bearer", AuthToken);

        while (DateTime.UtcNow < deadline)
        {
            ct.ThrowIfCancellationRequested();

            if (_process is { HasExited: true })
            {
                throw new InvalidOperationException(
                    $"后端进程已退出（退出码 {_process.ExitCode}）。{Environment.NewLine}{LogTail}");
            }

            try
            {
                using var res = await http.GetAsync($"{BaseUrl}/api/v1/health", ct).ConfigureAwait(false);
                if (res.IsSuccessStatusCode)
                {
                    var body = await res.Content.ReadAsStringAsync(ct).ConfigureAwait(false);
                    if (body.Replace(" ", string.Empty).Contains("\"success\":true", StringComparison.Ordinal))
                    {
                        return;
                    }
                }
            }
            catch (OperationCanceledException) when (ct.IsCancellationRequested)
            {
                throw;
            }
            catch
            {
                // 后端还没起来，继续轮询
            }

            await Task.Delay(300, ct).ConfigureAwait(false);
        }

        throw new TimeoutException(
            $"后端在 {HealthTimeoutSeconds} 秒内未就绪。{Environment.NewLine}{LogTail}");
    }

    private static string EnsureDataDir()
    {
        var dataDir = AppPaths.DataDir;
        Directory.CreateDirectory(dataDir);
        Directory.CreateDirectory(Path.Combine(dataDir, "workspace"));
        Directory.CreateDirectory(Path.Combine(dataDir, "backups"));
        return dataDir;
    }

    private static string? Env(Func<string, string?> envReader, string key)
    {
        var value = envReader(key);
        return string.IsNullOrWhiteSpace(value) ? null : value;
    }

    private static int GetFreePort()
    {
        var probe = new TcpListener(IPAddress.Loopback, 0);
        probe.Start();
        var port = ((IPEndPoint)probe.LocalEndpoint).Port;
        probe.Stop();
        return port;
    }

    private void AppendLog(string? line)
    {
        if (string.IsNullOrEmpty(line))
        {
            return;
        }

        lock (_logLock)
        {
            _logTail.Enqueue(line);
            while (_logTail.Count > 200)
            {
                _logTail.Dequeue();
            }
        }
    }

    public void Dispose()
    {
        var process = _process;
        _process = null;
        if (process is null)
        {
            return;
        }

        try
        {
            if (!process.HasExited)
            {
                // 优先用 .NET 自带的整棵树终止，Windows 上也适用。
                try
                {
                    process.Kill(entireProcessTree: true);
                    process.WaitForExit(5000);
                }
                catch
                {
                    // 极少数情况下整树终止失败（句柄权限 / 进程树已变化），
                    // 再退回 taskkill；必须用 SystemDirectory 拼绝对路径，禁止裸文件名。
                    if (OperatingSystem.IsWindows())
                    {
                        KillWithTaskkill(process.Id);
                    }
                }
            }
        }
        catch
        {
            // 退出清理失败不影响关闭流程
        }
        finally
        {
            process.Dispose();
        }
    }

    private static void KillWithTaskkill(int processId)
    {
        var systemDir = Environment.SystemDirectory;
        if (string.IsNullOrWhiteSpace(systemDir))
        {
            return;
        }

        var taskkill = Path.Combine(systemDir, "taskkill.exe");
        if (!File.Exists(taskkill))
        {
            return;
        }

        try
        {
            var killInfo = new ProcessStartInfo(taskkill)
            {
                UseShellExecute = false,
                CreateNoWindow = true,
            };
            foreach (var arg in new[] { "/PID", processId.ToString(CultureInfo.InvariantCulture), "/T", "/F" })
            {
                killInfo.ArgumentList.Add(arg);
            }

            using var killer = Process.Start(killInfo);
            killer?.WaitForExit(5000);
        }
        catch
        {
            // 兜底清理失败不影响关闭流程
        }
    }
}
