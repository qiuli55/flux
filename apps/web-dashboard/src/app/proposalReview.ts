import type { Change, ChangeStatus } from "../api/types";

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

export function canRepairProposal(change: Change): boolean {
  return change.status === "failed" && change.verification?.status === "failed"
    && change.verification.rollback === "restored";
}
