/**
 * 把 TaskStreamStore 接进 React：返回当前快照与停止 / 收尾 / 重置三个操作。
 *
 * 订阅用 useSyncExternalStore：只有 store 真正提交新快照时才重渲染，
 * 增量文本先攒在 store 的缓冲里，按帧合并，不会一条 SSE 触发一次渲染。
 */
import { useCallback, useEffect, useMemo, useRef, useSyncExternalStore } from "react";

import { getAuth, sameAccount } from "../../api/auth";
import { streamTaskEvents } from "../../api/taskEvents";
import { TaskStreamStore, type StreamSnapshot } from "./streamModel";

export interface TaskStreamState {
  snapshot: StreamSnapshot;
  stop: () => void;
  settle: (status?: "completed" | "failed" | "cancelled") => void;
  reset: () => void;
}

export function useTaskStream(
  taskId: string | null,
  options?: {
    /** 额外事件回调（如刷新改动列表）：不参与时间线渲染 */
    onEvent?: (type: string) => void;
  },
): TaskStreamState {
  const storeRef = useRef<TaskStreamStore | null>(null);
  if (storeRef.current === null) storeRef.current = new TaskStreamStore();
  const store = storeRef.current;
  const onEventRef = useRef(options?.onEvent);
  onEventRef.current = options?.onEvent;

  const snapshot = useSyncExternalStore(store.subscribe, store.getSnapshot, store.getSnapshot);

  useEffect(() => {
    store.resetTask();
  }, [store, taskId]);

  useEffect(() => {
    if (!taskId) return;
    const controller = new AbortController();
    const owner = getAuth();
    const canReconnect = () => !controller.signal.aborted && sameAccount(owner, getAuth());
    let reconnect: number | undefined;
    // 断线退避：2s → 4s → 8s → 15s 封顶；收到任何一帧就回到 2s。
    // 账号云中转承载不了 SSE 时不会因此每 4 秒打一次后端。
    let attempt = 0;
    const connect = () => {
      if (!canReconnect()) return;
      void streamTaskEvents(taskId, controller.signal, (type, event) => {
        attempt = 0;
        if (event) store.apply(event);
        onEventRef.current?.(type);
      }, store.lastEventSeq)
        .catch(() => undefined)
        .finally(() => {
          if (!canReconnect()) return;
          const delay = Math.min(15_000, 2_000 * 2 ** Math.min(attempt, 3));
          attempt += 1;
          reconnect = window.setTimeout(connect, delay);
        });
    };
    connect();
    return () => {
      controller.abort();
      window.clearTimeout(reconnect);
    };
  }, [store, taskId]);

  const stop = useCallback(() => store.markStopped(), [store]);
  const settle = useCallback(
    (status: "completed" | "failed" | "cancelled" = "completed") => store.settle(status),
    [store],
  );
  const reset = useCallback(() => store.resetActivity(), [store]);

  return useMemo(
    () => ({ snapshot, stop, settle, reset }),
    [snapshot, stop, settle, reset],
  );
}
