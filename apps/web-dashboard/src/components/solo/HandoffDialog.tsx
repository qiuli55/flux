import { useEffect, useRef, useState } from "react";
import { api } from "../../api/client";
import type { Task, TaskHandoff } from "../../api/types";
import { Modal } from "../../shell/Overlay";

export function HandoffDialog({ task, onClose, onCreated }: {
  task: Task;
  onClose: () => void;
  onCreated: (task: Task) => void;
}) {
  const [handoff, setHandoff] = useState<TaskHandoff | null>(null);
  const [description, setDescription] = useState("");
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [creating, setCreating] = useState(false);
  const live = useRef(false);
  const creatingRef = useRef(false);

  useEffect(() => {
    live.current = true;
    return () => { live.current = false; };
  }, []);

  useEffect(() => {
    let cancelled = false;
    setHandoff(null);
    setError("");
    void api.createTaskHandoff(task.id).then((result) => {
      if (!cancelled) setHandoff(result);
    }).catch((reason: unknown) => {
      if (!cancelled) setError(reason instanceof Error ? reason.message : "暂时无法准备交接，请重试");
    });
    return () => { cancelled = true; };
  }, [task.id, attempt]);

  async function submit() {
    const text = description.trim();
    if (creatingRef.current || !handoff || !text) return;
    creatingRef.current = true;
    setCreating(true);
    setError("");
    try {
      const created = await api.createTask({
        description: text,
        source_ref: handoff.source_ref,
        project_id: task.project_id,
        agent_id: task.agent_id,
        model: task.model,
        key_id: task.api_key_id,
        decision_mode: task.decision_mode,
        permission_mode: task.permission_mode ?? undefined,
        start: false,
      });
      if (live.current) onCreated(created);
    } catch (reason) {
      if (live.current) setError(reason instanceof Error ? reason.message : "暂时无法新建对话，请重试");
    } finally {
      creatingRef.current = false;
      if (live.current) setCreating(false);
    }
  }

  const formId = "context-handoff-form";
  return (
    <Modal open title="新建并带上下文" onClose={() => { if (!creatingRef.current) onClose(); }}
      footer={<>
        <button type="button" className="btn btn-ghost" disabled={creating} onClick={onClose}>取消</button>
        <button type="submit" className="btn btn-primary" form={formId}
          disabled={!handoff || !description.trim() || creating}>
          {creating ? "正在新建…" : "新建对话"}
        </button>
      </>}
    >
      <form id={formId} onSubmit={(event) => { event.preventDefault(); void submit(); }}>
        {handoff ? (
          <details>
            <summary>交接上下文预览</summary>
            <pre style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere", maxHeight: "20vh", overflow: "auto" }}>
              {handoff.preview}
            </pre>
          </details>
        ) : !error ? <p role="status">正在准备交接…</p> : null}
        {error ? (
          <div>
            <p role="alert" className="t-err">{error}</p>
            <button type="button" className="btn btn-ghost" onClick={() => setAttempt((value) => value + 1)}>
              重新读取交接
            </button>
          </div>
        ) : null}
        <label htmlFor="context-handoff-request">接下来要做什么？</label>
        <textarea id="context-handoff-request" className="fx-textarea" value={description}
          rows={4} maxLength={8000} disabled={creating}
          onChange={(event) => setDescription(event.target.value)} />
      </form>
    </Modal>
  );
}
