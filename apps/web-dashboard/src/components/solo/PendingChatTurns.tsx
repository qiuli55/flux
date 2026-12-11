import type { ChatTurnQueue } from "../../api/types";

interface Props {
  queue: ChatTurnQueue;
  onWithdraw: (turnId: string) => void;
  onResume: (retryTurnId?: string) => void;
}

export function PendingChatTurns({ queue, onWithdraw, onResume }: Props) {
  const pending = queue.turns.filter(({ state }) =>
    state === "pending" || state === "waiting_interrupt" || state === "failed",
  );
  if (!pending.length) return null;
  const summary = queue.paused ? "待发送队列已暂停" :
    pending.some(({ state }) => state === "waiting_interrupt")
      ? "等待当前轮收尾" : `待发送 ${pending.length} 条`;
  return (
    <details className="s-compose-card" aria-label="待发送消息">
      <summary>{summary}</summary>
      <ol>
        {pending.map((turn) => (
          <li key={turn.turn_id}>
            {turn.content || "附件消息"}{" "}
            {turn.state === "failed" ? (
              <button type="button" className="link" disabled={!queue.paused}
                onClick={() => onResume(turn.turn_id)}>重试</button>
            ) : (
              <button type="button" className="link" onClick={() => onWithdraw(turn.turn_id)}>撤回</button>
            )}
          </li>
        ))}
      </ol>
      {queue.paused && pending.some(({ state }) => state !== "failed") ? (
        <button type="button" className="link" onClick={() => onResume()}>继续待发送消息</button>
      ) : null}
    </details>
  );
}
