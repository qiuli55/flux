using Avalonia.Media;
using Avalonia.Media.Immutable;

namespace Flux.Desktop.Services;

/// <summary>
/// Retained native view-model brushes, matching App.axaml and the shared web light theme.
/// User design-canvas colors are content and must not be remapped through this palette.
/// </summary>
public static class UiPalette
{
    public static readonly IBrush Accent = Brush("#B54832");
    public static readonly IBrush Info = Brush("#3E647B");
    public static readonly IBrush Success = Brush("#3F6B52");
    public static readonly IBrush Warning = Brush("#8B621E");
    public static readonly IBrush Danger = Brush("#B33736");
    public static readonly IBrush Text = Brush("#292724");
    public static readonly IBrush TextSecondary = Brush("#57524B");
    public static readonly IBrush Muted = Brush("#716B62");
    public static readonly IBrush LineStrong = Brush("#B9B1A4");
    public static readonly IBrush SuccessSoft = Brush("#EDF4EE");
    public static readonly IBrush DangerSoft = Brush("#FBEBEA");

    private static IBrush Brush(string hex) => new ImmutableSolidColorBrush(Color.Parse(hex));
}
