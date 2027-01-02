import { useCallback, useEffect, useState } from "react";
import { botLinksApi, shareError, type FluxResolvedTask } from "../api/botLinks";

const STATUS_LABELS: Record<string, string> = {
  queued: "已排队",
  running: "正在处理",
  waiting_user: "需要你确认",
  verifying: "正在核对结果",
  completed: "已完成",
  partial: "部分完成",
  failed: "未完成",
  interrupted: "已中断",
  cancelled: "已停止",
};

export function BotWorkOpenPage({ openRef, onBack, onResolved }: {
  openRef: string;
  onBack: () => void;
  onResolved: (taskId: string) => void;
}) {
  const [task, setTask] = useState<FluxResolvedTask | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const resolved = await botLinksApi.resolve(openRef);
      setTask(resolved);
      onResolved(resolved.task_id);
    } catch (cause) {
      setTask(null);
      setError(shareError(cause));
    } finally {
      setLoading(false);
    }
  }, [onResolved, openRef]);
  useEffect(() => { void load(); }, [load]);
  return (
    <main className="bot-work-open" aria-label="Flux 任务只读预览">
      <button type="button" className="btn btn-ghost" onClick={onBack}>返回</button>
      <h1>{task?.title || "来自 Flux Bot 的任务"}</h1>
      {loading ? <p role="status">正在核对任务与当前账号…</p> : null}
      {error ? <><p role="alert">这个定位码不可用、已过期，或不属于当前账号。</p><p>{error}</p><button type="button" className="btn btn-ghost" onClick={() => void load()}>重新核对</button></> : null}
      {task ? <section className="card">
        <p>{task.summary || "原任务已找到。这里仅展示分享的状态与验收事实。"}</p>
        <dl><dt>状态</dt><dd>{STATUS_LABELS[task.status] ?? "状态待核实"}</dd>{task.checks ? <><dt>验收</dt><dd>{task.checks.passed} / {task.checks.total} 项通过</dd></> : null}</dl>
        <p>定位预览不会应用变更、批准、取消或启动执行。</p>
      </section> : null}
    </main>
  );
}
