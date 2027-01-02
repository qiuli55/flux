import { useCallback, useEffect, useRef, useState } from "react";
import { Modal } from "../../shell/Overlay";
import { botLinksApi, shareError, type BotLink, type PairedBotTarget } from "../../api/botLinks";

const SHARE_FIELDS = [
  ["status", "任务状态与进度计数"],
  ["checks", "验收通过数与待决定类别"],
  ["locator", "仅用于打开原任务的定位引用"],
] as const;

export function BotFollowDialog({ taskId, onClose }: { taskId: string; onClose: () => void }) {
  const [targets, setTargets] = useState<PairedBotTarget[]>([]);
  const [targetId, setTargetId] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [link, setLink] = useState<BotLink | null>(null);
  const [previewed, setPreviewed] = useState(false);
  const requestId = useRef(crypto.randomUUID());
  useEffect(() => {
    requestId.current = crypto.randomUUID();
  }, [taskId, targetId]);
  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const result = await botLinksApi.targets();
      setTargets(result.filter((target) => target.verified));
    } catch (cause) {
      setTargets([]);
      setError(shareError(cause));
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => { void load(); }, [load]);
  const create = async () => {
    if (!targetId || busy) return;
    setBusy(true);
    setError("");
    try {
      setLink(await botLinksApi.create({
        task_id: taskId,
        target_id: targetId,
        fields: SHARE_FIELDS.map(([id]) => id),
        expires_in: 7 * 24 * 60 * 60,
        client_request_id: requestId.current,
      }));
    } catch (cause) {
      setError(shareError(cause));
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal open title="让 Bot 跟进" onClose={onClose}>
      {link ? (
        <div className="bot-follow">
          <p>邀请已创建，有效期 5 分钟。请在 {link.bot_target.alias} 的「连接 Flux 任务」专用界面使用。</p>
          {link.invite ? <textarea aria-label="一次性邀请" readOnly value={link.invite} rows={3} /> : <p>邀请由服务端安全投递，无需复制。</p>}
          <button type="button" className="btn btn-ghost" onClick={() => void botLinksApi.revoke(link.link_ref).then(onClose).catch((cause) => setError(shareError(cause)))}>撤销这次分享</button>
        </div>
      ) : (
        <div className="bot-follow">
          <p>只分享这项工作的状态、验收计数和定位引用。Bot 不能批准、停止或开始执行。</p>
          {loading ? <p role="status">正在核对已配对的 Bot…</p> : targets.length ? (
            <>
              <label htmlFor="bot-follow-target">私聊对象</label>
              <select
                id="bot-follow-target"
                value={targetId}
                onChange={(event) => {
                  setTargetId(event.target.value);
                  setPreviewed(false);
                  setError("");
                }}
              >
                <option value="">选择已配对的 Bot</option>
                {targets.map((target) => <option key={target.id} value={target.id}>{target.alias}</option>)}
              </select>
              <fieldset><legend>分享内容 · 默认 7 天</legend>{SHARE_FIELDS.map(([id, label]) => <label key={id}><input type="checkbox" checked readOnly />{label}</label>)}</fieldset>
              <p>不包含项目路径、原始对话、文件或凭据。</p>
              {previewed ? <><p role="status">将向 {targets.find((target) => target.id === targetId)?.alias} 分享上述三项内容，有效期 7 天。</p><button type="button" className="btn btn-primary" disabled={!targetId || busy} onClick={() => void create()}>{busy ? "正在创建…" : "确认并创建邀请"}</button></> : <button type="button" className="btn btn-primary" disabled={!targetId} onClick={() => setPreviewed(true)}>预览分享内容</button>}
            </>
          ) : <p>当前没有已验证的 Bot 连接。请先完成账号和单台设备配对，再回来分享。</p>}
          {error ? <p role="alert">{error}<button type="button" className="link" onClick={() => void load()}>重新核对</button></p> : null}
        </div>
      )}
    </Modal>
  );
}
