/**
 * 对话内的 Swarm 协同卡片（Members / Board 双视图）。
 *
 * - Members：每个 worker 的真实状态（协同进行中每 4s 轮询子任务）。
 * - Board：共享消息板（协调者 / 用户发给 worker 的广播与定向指令），
 *   可直接在这里给全部或某个 worker 追加指令（steer：写板 + 唤醒续跑）。
 * 数据来源全部是后端真实记录；没有协同记录时不渲染。
 */
import { useEffect, useState } from "react";

import { api } from "../../api/client";
import type { TeamJob, TeamMessage } from "../../api/types";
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

function clockOf(iso: string | null): string {
  if (!iso) return "";
  const hasZone = /(Z|[+-]\d{2}:?\d{2})$/.test(iso);
  const date = new Date(hasZone ? iso : `${iso}Z`);
  if (Number.isNaN(date.getTime())) return "";
  return `${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`;
}

export function TeamJobsCard({ taskId }: { taskId: string }) {
  const [jobs, setJobs] = useState<TeamJob[]>([]);
  const [statuses, setStatuses] = useState<Record<string, string>>({});
  const [expandedJob, setExpandedJob] = useState<string | null>(null);
  const [tab, setTab] = useState<"members" | "board">("members");
  const [messages, setMessages] = useState<Record<string, TeamMessage[]>>({});
  const [draft, setDraft] = useState("");
  const [target, setTarget] = useState("all");
  const [sending, setSending] = useState(false);

  // 切换对话时才清空；展开/收起卡片不能清空列表，否则卡片会闪没。
  useEffect(() => {
    setJobs([]);
    setStatuses({});
    setExpandedJob(null);
  }, [taskId]);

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
        // 展开的 Board 一起轮询，发完 steer 也能及时看到自己与协调者的消息
        if (expandedJob) {
          const board = await api.listTeamMessages(expandedJob).catch(() => null);
          if (!cancelled && board) {
            setMessages((prev) => ({ ...prev, [expandedJob]: board }));
          }
        }
        timer = window.setTimeout(() => void poll(), running.length > 0 || expandedJob ? 4000 : 20000);
      } catch {
        if (!cancelled) timer = window.setTimeout(() => void poll(), 20000);
      }
    };

    void poll();
    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [taskId, expandedJob]);
  if (jobs.length === 0) return null;

  const sendSteer = async (jobId: string) => {
    const instruction = draft.trim();
    if (!instruction || sending) return;
    setSending(true);
    try {
      await api.steerTeamJob(jobId, instruction, target);
      setDraft("");
      const board = await api.listTeamMessages(jobId);
      setMessages((prev) => ({ ...prev, [jobId]: board }));
    } finally {
      setSending(false);
    }
  };

  return (
    <>
      {jobs.map((job) => {
        const running = job.status === "running";
        const doneCount = job.members.filter((m) => TERMINAL.has(statuses[m.task_id] ?? "")).length;
        const expanded = expandedJob === job.id;
        const board = messages[job.id] ?? [];
        return (
          <div className={`tm-card${running ? " is-live" : ""}`} key={job.id}>
            <button
              type="button"
              className="tm-card-head tm-card-toggle"
              aria-expanded={expanded}
              onClick={() => {
                setExpandedJob(expanded ? null : job.id);
                setTab("members");
              }}
            >
              <span className={`tm-pulse${running ? "" : " is-done"}`} aria-hidden="true" />
              <span className="tm-card-title">团队协同 · {job.members.length} 个子 Agent</span>
              <span className={`tm-badge${running ? " is-run" : job.status === "completed" ? " is-ok" : " is-fail"}`}>
                {running ? "并行运行中" : job.status === "completed" ? "已完成" : "有子任务失败"}
              </span>
              <span className={`tm-chev${expanded ? " is-open" : ""}`} aria-hidden="true">⌄</span>
            </button>
            <div className="tm-card-sub">
              {running ? `已完成 ${doneCount}/${job.members.length}` : "结果已汇总到当前对话"}
              {job.verify ? " · 含验证者" : ""}
              {!running && !job.verify ? " · 未请求复核" : ""}
            </div>
            {!running && job.verify ? (
              <div
                className={`tm-verdict${
                  (job.verdict ?? "").trimStart().startsWith("不通过") ? " is-fail" : " is-ok"
                }${job.verdict ? "" : " is-muted"}`}
              >
                复核结论 · {job.verdict ? job.verdict.split("\n")[0] : "未得出结论"}
              </div>
            ) : null}

            {!expanded ? (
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
            ) : (
              <div className="tm-expanded">
                <div className="tm-tabs" role="tablist">
                  <button
                    type="button"
                    role="tab"
                    aria-selected={tab === "members"}
                    className={tab === "members" ? "is-active" : ""}
                    onClick={() => setTab("members")}
                  >
                    成员
                  </button>
                  <button
                    type="button"
                    role="tab"
                    aria-selected={tab === "board"}
                    className={tab === "board" ? "is-active" : ""}
                    onClick={() => setTab("board")}
                  >
                    消息板{board.length > 0 ? `（${board.length}）` : ""}
                  </button>
                </div>

                {tab === "members" ? (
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
                ) : (
                  <div className="tm-board">
                    {board.length === 0 ? (
                      <div className="tm-board-empty">还没有消息。给 worker 追加指令会显示在这里。</div>
                    ) : (
                      <ul className="tm-board-list">
                        {board.map((message) => (
                          <li className={`tm-board-msg is-${message.author === "user" ? "user" : "coord"}`} key={message.id}>
                            <span className="tm-board-meta">
                              {message.author === "user" ? "你" : "协调者"}
                              {message.target !== "all" ? " · 定向" : " · 广播"} · {clockOf(message.created_at)}
                            </span>
                            <span className="tm-board-body">{message.body}</span>
                          </li>
                        ))}
                      </ul>
                    )}
                    <div className="tm-steer">
                      <select
                        className="fx-input tm-steer-target"
                        value={target}
                        onChange={(event) => setTarget(event.target.value)}
                      >
                        <option value="all">全部 worker</option>
                        {job.members.map((member) => (
                          <option key={member.task_id} value={member.task_id}>
                            {member.label || member.title}
                          </option>
                        ))}
                      </select>
                      <input
                        className="fx-input tm-steer-input"
                        value={draft}
                        placeholder="给 worker 追加指令（唤醒续跑）…"
                        onChange={(event) => setDraft(event.target.value)}
                        onKeyDown={(event) => {
                          if (event.key === "Enter") void sendSteer(job.id);
                        }}
                      />
                      <button
                        type="button"
                        className="tm-steer-send"
                        disabled={!draft.trim() || sending}
                        onClick={() => void sendSteer(job.id)}
                      >
                        {sending ? "…" : "发送"}
                      </button>
                    </div>
                  </div>
                )}
              </div>
            )}
          </div>
        );
      })}
    </>
  );
}
