using System;
using System.ComponentModel;

namespace Flux.Desktop.ViewModels;

/// <summary>
/// 连通性探测的时代守卫（纯逻辑，SettingsViewModel 与自测共用）。
///
/// 切到另一条 key、切到新建或取消时进入新一代；过期探测结果不得再写回
/// KeyProbeRows / KeyStatus。保存后留在同一条 key 的编辑态不算切走。
/// </summary>
public sealed class KeyProbeGuard
{
    private long _generation;
    private string? _targetKeyId;
    private bool _hasTarget;

    public long Generation => _generation;

    /// <summary>切到目标表单（新建传 null）。目标未变不算切走，返回 false 且不换代号。</summary>
    public bool SetTarget(string? keyId)
    {
        var normalized = Normalize(keyId);
        if (_hasTarget && _targetKeyId == normalized)
        {
            return false;
        }

        _hasTarget = true;
        _targetKeyId = normalized;
        _generation++;
        return true;
    }

    /// <summary>作废所有在途探测（再次保存 / 关闭表单），返回新一代代号。</summary>
    public long InvalidateInFlight()
    {
        _generation++;
        return _generation;
    }

    /// <summary>开始一次探测，返回它的代号。</summary>
    public long BeginProbe() => ++_generation;

    /// <summary>代号仍是当前一代且目标 key 未变，探测结果才可以写回。</summary>
    public bool IsCurrent(long token, string? keyId)
        => token == _generation && Normalize(keyId) == _targetKeyId;

    /// <summary>只校验代号（用于保存流程自身，不绑定目标 key）。</summary>
    public bool IsCurrent(long token) => token == _generation;

    private static string? Normalize(string? keyId)
        => string.IsNullOrWhiteSpace(keyId) ? null : keyId.Trim();
}

/// <summary>
/// 密钥库的 busy 计数：列表读取与保存/探测分开计数。
///
/// LoadKeysAsync 结束只减少列表计数，不会把仍在进行的保存/探测 busy 清掉，
/// 因此「保存」按钮在整个保存+探测期间保持不可点。
/// </summary>
public sealed class KeyBusyTracker : INotifyPropertyChanged
{
    private int _listCount;
    private int _saveCount;

    public bool IsBusy => _listCount > 0 || _saveCount > 0;

    public bool IsSaveBusy => _saveCount > 0;

    public event PropertyChangedEventHandler? PropertyChanged;

    public IDisposable BeginList() => Begin(() => _listCount++, () => _listCount--);

    public IDisposable BeginSave() => Begin(() => _saveCount++, () => _saveCount--);

    private IDisposable Begin(Action enter, Action exit)
    {
        enter();
        Raise();
        return new Scope(() =>
        {
            exit();
            Raise();
        });
    }

    private void Raise()
    {
        PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(nameof(IsBusy)));
        PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(nameof(IsSaveBusy)));
    }

    private sealed class Scope : IDisposable
    {
        private Action? _exit;

        public Scope(Action exit) => _exit = exit;

        public void Dispose()
        {
            var exit = _exit;
            _exit = null;
            exit?.Invoke();
        }
    }
}
