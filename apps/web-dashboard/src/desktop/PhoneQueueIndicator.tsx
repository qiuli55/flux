/**
 * 「正在处理手机发来的任务」提示。
 *
 * 只在本机真的领到任务时出现：显示任务标题、阶段和进度；处理中每 3 秒刷新一次，
 * 空闲时每 30 秒刷新一次。不处理时不渲染任何东西。
 */
import { useEffect, useState } from "react";

import { api } from "../api/client";
import type { PhoneQueueStatus } from "../api/types";
import { Progress } from "../shell/ui";
import "./desktop.css";

const ACTIVE_POLL_MS = 3000;
const IDLE_POLL_MS = 30000;

const STAGE_LABELS: Record<string, string> = {
  read: "读取素材",
  generate: "生成内容",
  save: "保存",
};

export function stageLabel(stage: string): string {
  return STAGE_LABELS[stage] || stage || "处理中";
}

export function PhoneQueueIndicator() {
  const [status, setStatus] = useState<PhoneQueueStatus | null>(null);

  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof window.setTimeout> | undefined;
    const tick = async () => {
      let delay = IDLE_POLL_MS;
      try {
        const next = await api.phoneQueueStatus();
        if (!alive) return;
        setStatus(next);
        delay = next.current ? ACTIVE_POLL_MS : IDLE_POLL_MS;
      } catch {
        // 状态接口失败时安静重试，不打扰用户。
      }
      if (alive) timer = window.setTimeout(tick, delay);
    };
    void tick();
    return () => {
      alive = false;
      if (timer !== undefined) window.clearTimeout(timer);
    };
  }, []);

  const current = status?.current;
  if (!current) return null;
  const progress = Math.max(0, Math.min(100, current.progress));
  return (
    <aside className="flux-phone-queue" role="status" aria-live="polite">
      <span className="flux-phone-queue-kicker">正在处理手机发来的任务</span>
      <span className="flux-phone-queue-title" title={current.title}>
        {current.title || "手机任务"}
      </span>
      <span className="flux-phone-queue-stage">
        {stageLabel(current.stage)} · {progress}%
      </span>
      <Progress value={progress} thin />
    </aside>
  );
}
