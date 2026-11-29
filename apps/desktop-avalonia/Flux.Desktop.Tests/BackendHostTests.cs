using System;
using System.Linq;
using Flux.Desktop.Services;
using Xunit;

namespace Flux.Desktop.Tests;

public class BackendHostTests
{
    private static readonly Func<string, string?> EmptyEnv = _ => null;

    [Fact]
    public void UvicornStartInfoUsesArgumentListAndNoShell()
    {
        const string python = @"C:\Users\张三\Desktop\Flux 桌面\runtime\python\python.exe";
        const string backend = @"C:\Users\张三\Desktop\Flux 桌面\backend";
        const string dataDir = @"C:\Users\张三\Desktop\Flux 桌面\.flux";

        var psi = BackendHost.CreateUvicornStartInfo(
            python,
            backend,
            dataDir,
            43210,
            "http://127.0.0.1:5555/auth/callback",
            "session-token-abc",
            EmptyEnv);

        Assert.Equal(python, psi.FileName);
        Assert.Equal(backend, psi.WorkingDirectory);
        Assert.False(psi.UseShellExecute);
        Assert.True(psi.CreateNoWindow);

        Assert.Contains("-X", psi.ArgumentList);
        Assert.Contains("utf8", psi.ArgumentList);
        Assert.Contains("-m", psi.ArgumentList);
        Assert.Contains("uvicorn", psi.ArgumentList);
        Assert.Equal("43210", psi.ArgumentList[^1]);
        // 中文/空格路径不能出现在手工拼接的命令行里，必须逐项传给 ArgumentList
        Assert.DoesNotContain(psi.ArgumentList, arg => arg.Contains("--port 43210", StringComparison.Ordinal));

        Assert.Equal("1", psi.Environment["PYTHONUTF8"]);
        Assert.Equal("utf-8", psi.Environment["PYTHONIOENCODING"]);
        Assert.Equal(backend, psi.Environment["PYTHONPATH"]);
        Assert.Equal(dataDir, psi.Environment["FLUX_DATA_DIR"]);
        Assert.Equal("http://127.0.0.1:43210/mcp", psi.Environment["FLUX_DSH_MCP_URL"]);
        Assert.Equal("http://127.0.0.1:5555/auth/callback", psi.Environment["FLUX_CLOUD_RETURN_URL"]);
        Assert.Equal(
            "sqlite+aiosqlite:///C:/Users/张三/Desktop/Flux 桌面/.flux/flux.db",
            psi.Environment["FLUX_DATABASE_URL"]);

        // 本机会话令牌只经环境变量传给后端，同时关闭回环免鉴权。
        Assert.Equal("session-token-abc", psi.Environment["FLUX_AUTH_TOKEN"]);
        Assert.Equal("false", psi.Environment["FLUX_ALLOW_LOOPBACK_NO_AUTH"]);
        // 令牌绝不能出现在命令行参数里（进程列表可见）。
        Assert.DoesNotContain(
            psi.ArgumentList,
            arg => arg.Contains("session-token-abc", StringComparison.Ordinal));
    }

    [Fact]
    public void GeneratedAuthTokenIs64LowercaseHexCharsAndChangesPerSession()
    {
        var first = BackendHost.GenerateAuthToken();
        var second = BackendHost.GenerateAuthToken();

        Assert.Matches("^[0-9a-f]{64}$", first);
        Assert.NotEqual(first, second);
    }

    [Fact]
    public void MigrationStartInfoAlsoUsesUtf8AndDatabaseUrl()
    {
        const string python = @"C:\工具\python.exe";
        const string backend = @"C:\工具\backend";
        const string dataDir = @"C:\Users\张三\Desktop\Flux 桌面\.flux";

        var psi = BackendHost.CreateMigrationStartInfo(python, backend, dataDir, EmptyEnv);

        Assert.False(psi.UseShellExecute);
        Assert.True(psi.CreateNoWindow);
        Assert.Equal("1", psi.Environment["PYTHONUTF8"]);
        Assert.Equal("utf-8", psi.Environment["PYTHONIOENCODING"]);
        Assert.Equal("sqlite+aiosqlite:///C:/Users/张三/Desktop/Flux 桌面/.flux/flux.db",
            psi.Environment["FLUX_DATABASE_URL"]);
        Assert.Contains(psi.ArgumentList, arg => arg.StartsWith("db_url=sqlite+aiosqlite:///", StringComparison.Ordinal));
        Assert.Contains("-X", psi.ArgumentList);
        Assert.Contains("utf8", psi.ArgumentList);
        Assert.Contains("alembic", psi.ArgumentList);
        Assert.Contains("upgrade", psi.ArgumentList);
        Assert.Contains("head", psi.ArgumentList);
    }

    [Theory]
    [InlineData(
        @"C:\Users\张三\Desktop\Flux 桌面\.flux\",
        "sqlite+aiosqlite:///C:/Users/张三/Desktop/Flux 桌面/.flux/flux.db")]
    [InlineData(
        "/home/张三/Flux 桌面/.flux/",
        "sqlite+aiosqlite:////home/张三/Flux 桌面/.flux/flux.db")]
    public void DatabaseUrlKeepsUnicodeAndSpacesLiteral(string dataDir, string expected)
    {
        var url = BackendHost.BuildDatabaseUrl(dataDir);

        Assert.Equal(expected, url);
        // SQLAlchemy 不解码 SQLite 路径的 percent-encoding，编码反而会指向错误的文件名。
        Assert.DoesNotContain("%20", url);
        Assert.DoesNotContain("%E5", url);
    }

    [Fact]
    public void DatabaseUrlNormalisesSeparatorsAndTrailingSlashes()
    {
        Assert.Equal(
            "sqlite+aiosqlite:///C:/Users/flux/.flux/flux.db",
            BackendHost.BuildDatabaseUrl(@"C:\Users\flux\.flux\"));
        Assert.Equal("/", BackendHost.NormalizeUrlPath("/"));
        Assert.Equal("/home/flux/.flux", BackendHost.NormalizeUrlPath("/home/flux/.flux///"));
    }

    [Fact]
    public void MissingPythonMessageDiffersForPackagedAndDeveloperLayouts()
    {
        var packaged = BackendHost.BuildMissingPythonMessage("x", packagedLayout: true);
        Assert.Contains("便携", packaged);
        Assert.Contains("runtime", packaged);

        var developer = BackendHost.BuildMissingPythonMessage("x", packagedLayout: false);
        Assert.Contains(".venv", developer);
        Assert.Contains("FLUX_PYTHON", developer);
        Assert.Contains("FLUX_REPO_ROOT", developer);
    }
}
