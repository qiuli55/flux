import { useState } from "react";
import { useDesktopWorkspace } from "../../app/DesktopWorkspace";
import { platform } from "../../app/platform";
import { toast } from "../../app/toast";
import { Icon } from "../../shell/Icon";

export function NativeIdeButton({ changeId }: { changeId?: string }) {
  const workspace = useDesktopWorkspace();
  const open = platform.desktop?.openNativeIde;
  const [busy, setBusy] = useState(false);
  if (!open || !workspace) return null;

  return (
    <button
      type="button"
      className="btn btn-ghost btn-xs native-ide-open"
      onClick={async () => {
        if (busy) return;
        setBusy(true);
        try {
          await open({ projectId: workspace.projectId, taskId: workspace.taskId, changeId });
        } catch (error) {
          const message = error instanceof Error ? error.message.replace(/^Error invoking remote method .*?: Error: /, "") : "无法打开 Flux IDE";
          toast(message, "error");
        } finally {
          setBusy(false);
        }
      }}
      disabled={busy}
      title="在独立的 Code - OSS 工作台打开"
    >
      <Icon name="external" />
      {busy ? "正在打开…" : changeId ? "在 Flux IDE 查看 Diff" : "打开 Flux IDE"}
    </button>
  );
}
