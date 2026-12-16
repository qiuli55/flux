/**
 * 对话内的团队协同进度卡片（Research run 风格）。
 *
 * 数据来源是后端真实记录：GET /team/tasks/{id}/jobs；子任务状态在协同进行中
 * 轮询 GET /tasks/{childId} 补齐。没有任何协同记录时不渲染。
 */
import { useEffect, useState } from "react";

import { api } from "../../api/client";
import type { TeamJob } from "../../api/types";
import "./team.css";

const TERMINAL = new Set(["completed", "failed", "cancelled"]);

function memberStatusLabel(status: string | undefined): { text: string; cls: string } {
  switch (status) {
    case "completed":
      return { text: "完成", cls: "is-ok" };
    case "failed":
      return { text: "失败", cls: "is-fail" };
    case "cancelled":
      return { text: "已停止", cls: "is-fail" };
    case "running":
      return { text: "运行中", cls: "is-run" };
    default:
      return { text: "排队中", cls: "is-wait" };
  }
}

export function TeamJobsCard({ taskId }: { taskId: string }) {
  const [jobs, setJobs] = useState<TeamJob[]>([]);
  const [statuses, setStatuses] = useState<Record<string, string>>({});

  useEffect(() => {
    let cancelled = false;
    let timer = 0;

    const poll = async () => {
      try {
        const rows = await api.listTeamJobs(taskId);
        if (cancelled) return;
        setJobs(rows);
        const running = rows.filter((job) => job.status === "running");
        if (running.length > 0) {
          const ids = [...new Set(running.flatMap((job) => job.members.map((m) => m.task_id)))];
          const tasks = await Promise.all(ids.map((id) => api.getTask(id).catch(() => null)));
          if (cancelled) return;
          setStatuses((prev) => {
            const next = { ...prev };
            for (const task of tasks) {
              if (task) next[task.id] = task.status;
            }
            return next;
          });
        }
        // 有协同在跑时 4s 一轮；全部终态后降到 20s（只等下一次 spawn）
        timer = window.setTimeout(() => void poll(), running.length > 0 ? 4000 : 20000);
      } catch {
        if (!cancelled) timer = window.setTimeout(() => void poll(), 20000);
      }
    };

    setJobs([]);
    setStatuses({});
    void poll();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [taskId]);

  if (jobs.length === 0) return null;

  return (
    <>
      {jobs.map((job) => {
        const running = job.status === "running";
        const doneCount = job.members.filter((m) => TERMINAL.has(statuses[m.task_id] ?? "")).length;
        return (
          <div className={`tm-card${running ? " is-live" : ""}`} key={job.id}>
            <div className="tm-card-head">
              <span className={`tm-pulse${running ? "" : " is-done"}`} aria-hidden="true" />
              <span className="tm-card-title">团队协同 · {job.members.length} 个子 Agent</span>
              <span className={`tm-badge${running ? " is-run" : job.status === "completed" ? " is-ok" : " is-fail"}`}>
                {running ? "并行运行中" : job.status === "completed" ? "已完成" : "有子任务失败"}
              </span>
            </div>
            <div className="tm-card-sub">
              {running ? `已完成 ${doneCount}/${job.members.length}` : "结果已汇总到当前对话"}
            </div>
            <ul className="tm-list">
              {job.members.map((member) => {
                const status = running ? statuses[member.task_id] : job.status === "completed" ? "completed" : statuses[member.task_id];
                const view = memberStatusLabel(status);
                return (
                  <li className="tm-item" key={member.task_id}>
                    <span className={`tm-item-dot ${view.cls}`} aria-hidden="true" />
                    <span className="tm-item-title">{member.label || member.title}</span>
                    {member.model ? <span className="tm-item-model">{member.model}</span> : null}
                    <span className={`tm-item-status ${view.cls}`}>{view.text}</span>
                  </li>
                );
              })}
            </ul>
          </div>
        );
      })}
    </>
  );
}
