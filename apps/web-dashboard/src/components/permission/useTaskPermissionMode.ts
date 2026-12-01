/**
 * 任务对话的权限模式状态。
 *
 * 任务已有 id 时以接口返回值为权威：切换成功后用响应里的 `permission_mode` 更新 UI，
 * 失败（例如后端中文拒绝不支持的引擎）则回到任务当前值，绝不先乐观改成另一个模式。
 * 新任务还没有 id 时只改本地状态，创建任务时作为初始 `permission_mode` 传给后端。
 */
import { useCallback, useEffect, useState } from "react";

import { api } from "../../api/client";
import type { PermissionMode, Task } from "../../api/types";

interface Options {
  taskId: string | null;
  /** 当前任务上的模式；新任务为 null */
  taskPermissionMode?: PermissionMode | null;
  /** 新建任务时采用的默认模式（来自设置） */
  defaultMode: PermissionMode;
  /** 切换成功后把后端返回的任务写回列表 */
  onTaskUpdated?: (task: Task) => void;
  /** 切换失败回调；参数是后端返回的中文错误 */
  onError?: (error: unknown) => void;
}

export function useTaskPermissionMode({
  taskId,
  taskPermissionMode,
  defaultMode,
  onTaskUpdated,
  onError,
}: Options) {
  const [mode, setMode] = useState<PermissionMode>(
    taskPermissionMode ?? defaultMode,
  );
  const [busy, setBusy] = useState(false);

  // 任务切换 / 轮询刷新时，以任务上的真实值为准。
  useEffect(() => {
    if (taskId && taskPermissionMode) setMode(taskPermissionMode);
  }, [taskId, taskPermissionMode]);

  // 新任务：跟随设置里的默认权限；已建任务不被默认值覆盖。
  useEffect(() => {
    if (!taskId) setMode(defaultMode);
  }, [taskId, defaultMode]);

  const change = useCallback(
    async (next: PermissionMode) => {
      if (next === mode) return;
      if (!taskId) {
        setMode(next);
        return;
      }
      setBusy(true);
      try {
        const updated = await api.setPermissionMode(taskId, next);
        // 后端响应是权威：可能被拒绝（走 catch）或被规范化。
        setMode(updated.permission_mode ?? next);
        onTaskUpdated?.(updated);
      } catch (error) {
        // 不静默降级：保持任务原来的模式，把中文拒绝原因交给页面提示。
        setMode(taskPermissionMode ?? "normal");
        onError?.(error);
      } finally {
        setBusy(false);
      }
    },
    [mode, taskId, taskPermissionMode, onTaskUpdated, onError],
  );

  return { mode, busy, change };
}
