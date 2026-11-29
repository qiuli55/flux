using System.Runtime.CompilerServices;

// 桌面自测工程需要构造带可测缝的 MainWindowViewModel（不启动窗口、不跑真实 OAuth）。
[assembly: InternalsVisibleTo("Flux.Desktop.Tests")]
