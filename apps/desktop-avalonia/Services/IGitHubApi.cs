using System.Threading;
using System.Threading.Tasks;
using Flux.Desktop.Models;

namespace Flux.Desktop.Services;

/// <summary>
/// GitHub 连接所需的最小 API 面。
///
/// 抽出来只为让 <see cref="ViewModels.MainWindowViewModel"/> 的连接 / 轮询 / 断开
/// 状态机可单测：测试注入假实现，不启动真窗口、也不做真实 OAuth。
/// </summary>
public interface IGitHubApi
{
    Task<ApiEnvelope<GitHubStatus>?> GitHubStatusAsync(CancellationToken ct = default);

    Task<ApiEnvelope<GitHubOAuthStart>?> StartGitHubOAuthAsync(
        string clientKind = "desktop",
        CancellationToken ct = default);

    Task<ApiEnvelope<GitHubLogoutResult>?> LogoutGitHubAsync(CancellationToken ct = default);
}
