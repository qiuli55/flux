import type { Change } from "../../api/types";
import { verificationLabel } from "../../app/proposalReview";

export function ProposalVerification({ change }: { change: Change }) {
  const result = change.verification;
  const log = result?.rollback === "incomplete" ? change.apply_error : result?.output || (change.status === "failed" ? change.apply_error : null);
  return (
    <div className="proposal-verification">
      <div className="proposal-verification-status">
        <strong>{verificationLabel(change)}</strong>
        {result?.rollback === "restored" ? <span>{result.status === "interrupted" ? "该文件与落盘前一致" : "工作区已恢复至落盘前"}</span> : null}
        {result?.rollback === "incomplete" ? <strong className="t-err">回滚未完成，请先核对工作区</strong> : null}
        {result ? <span title={change.id}>提案 {change.id.slice(0, 8)} · 批次 {result.batch_id.slice(0, 8)}</span> : null}
      </div>
      {result?.note ? <p>{result.note}</p> : null}
      {change.rejection_reason ? <p>退回原因：{change.rejection_reason}</p> : null}
      {result?.command || log ? (
        <details>
          <summary>查看验证详情</summary>
          {result?.command ? <div><code>{result.command}</code> · 退出码 {result.exit_code}</div> : null}
          {log ? <pre className="apply-log">{log}</pre> : null}
          {result?.output_truncated ? <div>显示测试输出末尾</div> : null}
        </details>
      ) : null}
    </div>
  );
}
