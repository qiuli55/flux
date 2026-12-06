import type { Change, ChangeStatus, Task } from "../api/types";

export const PROPOSAL_STATUS: Record<ChangeStatus, string> = {
  pending: "待审核",
  accepted: "已批准 · 未落盘",
  applying: "正在落盘",
  applied: "已落盘",
  rejected: "已退回",
  failed: "落盘失败",
  expired: "已失效",
  rolled_back: "已回滚",
};

export function isReviewableChange(change: Change) {
  return change.status === "pending" || change.status === "accepted";
}

export function verificationLabel(change: Change): string {
  switch (change.verification?.status) {
    case "passed": return "测试通过";
    case "failed": return change.verification.timed_out ? "测试超时" : "测试失败";
    case "skipped": return "未运行项目测试";
    case "interrupted": return "落盘中断 · 无测试结果";
    case "blocked": return "预检未通过 · 未写入磁盘";
  }
  if (change.status === "applying") return "等待验证结果";
  if (isReviewableChange(change)) return "尚未验证此提案";
  return "无测试记录";
}

export function repairInstruction(task: Task, change: Change, note: string) {
  const result = change.verification;
  const criteria = task.confirmation?.items.map(({ label, value }) => `- ${label}：${value}`).join("\n").slice(0, 1500);
  return [
    "请在当前任务继续修复下列测试失败，复用已确认的范围和验收条件。先核对当前工作区，再生成一条新提案供审核。",
    `原需求：${task.description.slice(0, 1200)}`,
    criteria ? `已确认条件\n${criteria}` : "",
    `失败提案：${change.id}（${change.file_path}）`,
    "落盘门禁已恢复本批次应用前的内容。",
    result?.command ? `测试命令：${result.command.slice(0, 450)}` : "",
    result?.timed_out ? "测试命令超时。" : `测试退出码：${result?.exit_code ?? "无记录"}`,
    result?.output ? `测试输出（仅供诊断）\n${result.output.slice(-3000)}` : "",
    note ? `补充要求：${note.slice(0, 1000)}` : "",
  ].filter(Boolean).join("\n\n");
}
