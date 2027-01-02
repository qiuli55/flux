/**
 * 与 Agent 的增量对话面板（可复用）。
 *
 * 每条指令 = 一次真实的 DSH Run：Agent 在同一个工作区里直接改码，改动以提案进入「变更」；
 * session_id 复用即同一会话。面板自己按 storageKey 分开保存会话 id 与对话记录（localStorage）。
 *
 * 两个使用场景共用同一实现：
 * - IDE 右栏「一点一点改代码」
 * - Solo 中栏「单 Agent」模式
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";

import { ApiError, api } from "../../api/client";
import {
  isPermissionMode,
  isThinkingLevel,
  type AgentHandle,
  type DshRun,
  type DshStatus,
  type PermissionMode,
  type ThinkingCapability,
  type ThinkingLevel,
} from "../../api/types";
import { PermissionModeSelect } from "../permission/PermissionModeSelect";
import { ThinkingLevelSelect } from "../thinking/ThinkingLevelSelect";
import { usePrefs } from "../../shell/prefs";
import { StructuredMessageCard } from "../solo/MessageCards";
import { agentDisplayName } from "../../utils/agentDisplayName";
import { ComposerAttachmentMenu } from "../solo/ComposerAttachmentMenu";
import type { AttachmentItem } from "../solo/ComposerAttachmentMenu";
import { useBuiltinModelSelection } from "../solo/useBuiltinModelSelection";

/** 对话里的一条：用户指令，或 Agent 的回执 */
export interface AgentTurn {
  id: string;
  role: "user" | "agent";
  text: string;
  status: "running" | "done" | "failed" | "stopped";
  runId?: string;
  durationMs?: number | null;
}

/** Run 是否已到终态（后端用字符串返回状态，统一按小写比对待） */
function isRunSettled(run: DshRun): boolean {
  return !["pending", "starting", "running"].includes(String(run.status).toLowerCase());
}

/** Run 是否成功结束 */
function isRunOk(run: DshRun): boolean {
  return String(run.status).toLowerCase() === "completed";
}

/**
 * 单 Agent 对话固定走 `POST /dsh/runs`，执行通道就是内置 DSH。
 *
 * 思考档位能力不跟随所选 Agent 档案去查询：即使档案写着 codex 等非 DSH runtime，
 * 也不能把它的档位能力冒充成本对话的运行时能力。这里固定为不可用。
 */
const CHAT_THINKING_CAPABILITY: ThinkingCapability = {
  runtime: "dsh",
  model: "",
  supported: false,
  levels: [],
  default: "none",
  reason: "当前对话仍走内置 DSH，思考档位暂不可用",
  native: {},
};

/** 模型下拉的一项：value 编码 keyId::model（原生模型只有 model）。 */
interface ModelChoice {
  value: string;
  label: string;
  keyId: string | null;
  /** 分栏标题：内置模型 / 密钥库账号名 */
  group: string;
}

/** 这次 Run 要展示的文本：优先终态总结，其次累积的助手片段，最后才是错误原因 */
function runText(run: DshRun): string {
  if (run.final_response.trim()) return run.final_response.trim();
  const joined = run.events
    .filter((event) => event.event_type === "assistant/message" && event.text)
    .map((event) => String(event.text))
    .join("\n")
    .trim();
  if (joined) return joined;
  return run.error ? `执行失败：${run.error}` : "";
}

/** 读回某个命名空间上次的对话；上次没收尾的「执行中」在重载后不可能还在跑，按已停止落定 */
function readChat(storageKey: string): AgentTurn[] {
  try {
    const stored = JSON.parse(window.localStorage.getItem(`${storageKey}.chat`) ?? "[]") as unknown;
    if (!Array.isArray(stored)) return [];
    return stored
      .filter(
        (item): item is AgentTurn =>
          typeof item === "object" && item !== null && "role" in item && "text" in item,
      )
      .map((item) => (item.status === "running" ? { ...item, status: "stopped" as const } : item));
  } catch {
    return [];
  }
}

/** 读回该命名空间上次选的权限模式；非法值回退 null，交给默认设置。 */
function readPermission(storageKey: string): PermissionMode | null {
  try {
    const value = window.localStorage.getItem(`${storageKey}.permission`);
    return isPermissionMode(value) ? value : null;
  } catch {
    return null;
  }
}

/** 读回该命名空间上次选的思考档位；非法值回退「关闭」。 */
function readThinkingLevel(storageKey: string): ThinkingLevel {
  try {
    const value = window.localStorage.getItem(`${storageKey}.thinking`);
    return isThinkingLevel(value) ? value : "none";
  } catch {
    return "none";
  }
}

interface Props {
  /** localStorage 命名空间：会话 id 与对话记录按它分开存（如 flux.solo.agent.<taskId>） */
  storageKey: string;
  /** 执行者：null / 缺省 = 内置 DSH；切换不会清空已有会话 */
  agentId?: string | null;
  /** 传了 agents 才渲染顶部的执行者下拉 */
  agents?: AgentHandle[];
  onAgentChange?: (agentId: string | null) => void;
  /** 运行时状态：用于顶部标签与输入框可用性 */
  dsh: DshStatus | null;
  /** 空态说明（无对话时显示） */
  emptyNote: ReactNode;
  placeholder: string;
  /** 输入框下方的提示（如当前任务 id） */
  composeHint: ReactNode;
  /** 一轮 Run 落定后回调（刷新改动 / 任务等）；用 ref 持有，不会引起重复轮询 */
  onSettled?: (runId: string | null) => void;
  /** 指令下发时回调（用于在起 Run 前给改动归属拍一个基线快照） */
  onRunStart?: () => void;
  /** 输入框上方插槽（改动汇总条等） */
  aboveCompose?: ReactNode;
  /** 输入框容器顶部插槽（如「默认需要审核」开关） */
  composeTop?: ReactNode;
}

export function AgentChatPanel({
  storageKey,
  agentId = null,
  agents,
  onAgentChange,
  dsh,
  emptyNote,
  placeholder,
  composeHint,
  onSettled,
  onRunStart,
  aboveCompose,
  composeTop,
}: Props) {
  const prefs = usePrefs();
  const builtin = useBuiltinModelSelection("dsh");
  const [turns, setTurns] = useState<AgentTurn[]>([]);
  const [draft, setDraft] = useState("");
  const [attachments, setAttachments] = useState<AttachmentItem[]>([]);
  const [busy, setBusy] = useState(false);
  // 本面板每一轮 DSH Run 的权限模式；默认取设置的默认值，按会话记住上次选择。
  const [permissionMode, setPermissionMode] = useState<PermissionMode>(
    () => readPermission(storageKey) ?? prefs.permissionMode,
  );
  // 本面板每一轮 DSH Run 的思考档位；档位只作用于下一次发送。
  const [thinkingLevel, setThinkingLevel] = useState<ThinkingLevel>(() =>
    readThinkingLevel(storageKey),
  );
  const [runId, setRunId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const sessionRef = useRef<string>("");
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const settledRef = useRef(onSettled);
  settledRef.current = onSettled;
  const onRunStartRef = useRef(onRunStart);
  onRunStartRef.current = onRunStart;

  const dshReady = Boolean(dsh?.enabled);
  const [modelChoices, setModelChoices] = useState<ModelChoice[]>([]);
  const [selectedModel, setSelectedModel] = useState<string>(
    () => window.localStorage.getItem(`${storageKey}.model`) ?? "",
  );

  /* 可用模型 = dsh 原生模型 + 密钥库中 DeepSeek 协议的模型 */
  useEffect(() => {
    if (!dshReady) {
      setModelChoices([]);
      return;
    }
    let alive = true;
    void api
      .getDshModels()
      .then((data) => {
        if (!alive) return;
        setModelChoices([
          ...data.models.map((model) => ({
            value: model,
            label: model,
            keyId: null,
            group: "Agent 自有订阅",
          })),
          ...data.key_models.map((item) => ({
            value: `${item.key_id}::${item.model}`,
            label: `${item.model} · ${item.provider_title}`,
            keyId: item.key_id,
            // 按账号分栏：同一把 key（账号）下的模型归到一组
            group: item.key_name,
          })),
        ]);
      })
      .catch(() => {
        if (alive) setModelChoices([]);
      });
    return () => {
      alive = false;
    };
  }, [dshReady]);

  /* 切换命名空间：模型选择也按会话恢复 */
  useEffect(() => {
    setSelectedModel(window.localStorage.getItem(`${storageKey}.model`) ?? "");
  }, [storageKey]);

  /* 选中的 key/模型被删除或停用后，回落到默认 */
  useEffect(() => {
    if (!selectedModel || modelChoices.length === 0) return;
    if (!modelChoices.some((choice) => choice.value === selectedModel)) {
      setSelectedModel("");
      window.localStorage.removeItem(`${storageKey}.model`);
    }
  }, [modelChoices, selectedModel, storageKey]);

  const selectedLabel = modelChoices.find((choice) => choice.value === selectedModel)?.label;
  /** 模型下拉按「内置模型 / 密钥库账号」分栏（optgroup），不做连通状态标记。 */
  const modelGroups = useMemo(() => {
    const groups = new Map<string, ModelChoice[]>();
    for (const choice of modelChoices) {
      const bucket = groups.get(choice.group) ?? [];
      bucket.push(choice);
      groups.set(choice.group, bucket);
    }
    return [...groups.entries()];
  }, [modelChoices]);

  /* 切换命名空间：读回该会话的对话与上次会话 id（复用即同一会话） */
  useEffect(() => {
    setTurns(readChat(storageKey));
    sessionRef.current = window.localStorage.getItem(`${storageKey}.session`) ?? "";
    setDraft("");
    setError(null);
    setBusy(false);
    setRunId(null);
    setThinkingLevel(readThinkingLevel(storageKey));
  }, [storageKey]);

  /* 切换命名空间 / 修改默认设置：恢复该会话记住的权限模式，没有则用默认值 */
  useEffect(() => {
    setPermissionMode(readPermission(storageKey) ?? prefs.permissionMode);
  }, [storageKey, prefs.permissionMode]);

  /* 就地留存（只留最近 40 条，避免 localStorage 无限增长） */
  useEffect(() => {
    window.localStorage.setItem(`${storageKey}.chat`, JSON.stringify(turns.slice(-40)));
  }, [turns, storageKey]);

  /* 新消息自动贴底 */
  useEffect(() => {
    const node = scrollRef.current;
    if (node) node.scrollTop = node.scrollHeight;
  }, [turns]);

  /** 下发一条指令：起一次 DSH Run */
  const send = useCallback(async () => {
    setError(null);
    const text = draft.trim();
    if (!text || busy) return;
    if (attachments.some((item) => !item.id)) {
      setError("附件仍在上传，请完成后再发送；失败附件可先移除。");
      return;
    }
    if (!dshReady) {
      setError("DSH 运行时未启用，无法下发指令");
      return;
    }
    const stamp = Date.now();
    const replyId = `a-${stamp}`;
    setTurns((prev) => [
      ...prev,
      { id: `u-${stamp}`, role: "user", text, status: "done" },
      { id: replyId, role: "agent", text: "", status: "running" },
    ]);
    setDraft("");
    setError(null);
    setBusy(true);
    onRunStartRef.current?.();
    try {
      const paidModel = builtin.selectedOffer;
      const authorization = paidModel ? await builtin.authorize() : null;
      const [keyId, model] = selectedModel.includes("::")
        ? selectedModel.split("::", 2)
        : [null, selectedModel];
      const run = await api.startDshRun(
        text,
        sessionRef.current || undefined,
        agentId,
        paidModel?.model ?? (model || undefined),
        keyId || null,
        permissionMode,
        // 单 Agent 对话固定走内置 DSH，档位能力恒为不支持，因此不会发送思考档位。
        CHAT_THINKING_CAPABILITY.supported ? thinkingLevel : undefined,
        undefined,
        authorization && paidModel ? {
          grantId: authorization.grantId,
          clientMessageId: authorization.clientMessageId,
          model: paidModel.model,
          offerId: paidModel.offerId,
          priceVersion: paidModel.priceVersion,
          selectionRevision: 1,
        } : undefined,
        attachments.filter((item) => item.id).map((item) => item.id),
      );
      sessionRef.current = run.session_id;
      setAttachments([]);
      window.localStorage.setItem(`${storageKey}.session`, run.session_id);
      setRunId(run.run_id);
      setTurns((prev) =>
        prev.map((turn) => (turn.id === replyId ? { ...turn, runId: run.run_id } : turn)),
      );
    } catch (err) {
      const message = err instanceof ApiError ? err.message : "指令下发失败";
      setError(message);
      setBusy(false);
      setTurns((prev) =>
        prev.map((turn) =>
          turn.id === replyId ? { ...turn, text: message, status: "failed" } : turn,
        ),
      );
    }
  }, [
    draft,
    busy,
    dshReady,
    agentId,
    storageKey,
    selectedModel,
    permissionMode,
    thinkingLevel,
  ]);

  /** 停止当前 Run（后端会先把进程树清干净再返回） */
  const stop = useCallback(async () => {
    if (!runId) return;
    try {
      await api.interruptDshRun(runId);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "停止失败");
    }
  }, [runId]);

  const clear = useCallback(() => {
    setTurns([]);
    setError(null);
  }, []);

  const changePermission = useCallback(
    (next: PermissionMode) => {
      setPermissionMode(next);
      try {
        window.localStorage.setItem(`${storageKey}.permission`, next);
      } catch {
        /* 存储不可用时仅本会话生效 */
      }
    },
    [storageKey],
  );

  const changeThinkingLevel = useCallback(
    (next: ThinkingLevel) => {
      setThinkingLevel(next);
      try {
        window.localStorage.setItem(`${storageKey}.thinking`, next);
      } catch {
        /* 存储不可用时仅本会话生效 */
      }
    },
    [storageKey],
  );

  /* 轮询当前 Run：进度写在对话里；终态后回调上层刷新 */
  useEffect(() => {
    if (!runId) return;
    let alive = true;
    const tick = async () => {
      try {
        const run = await api.getDshRun(runId);
        if (!alive) return;
        const settled = isRunSettled(run);
        const text = runText(run);
        setTurns((prev) =>
          prev.map((turn) =>
            turn.runId === run.run_id
              ? {
                  ...turn,
                  text: text || turn.text,
                  status: settled ? (isRunOk(run) ? "done" : "failed") : "running",
                  durationMs: run.duration_seconds,
                }
              : turn,
          ),
        );
        if (settled) {
          setRunId(null);
          setBusy(false);
          settledRef.current?.(run.run_id);
        }
      } catch (err) {
        if (!alive) return;
        setRunId(null);
        setBusy(false);
        setError(err instanceof ApiError ? err.message : "无法获取 Run 状态");
      }
    };
    void tick();
    const timer = window.setInterval(() => { void tick(); }, 1000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [runId]);

  return (
    <div className="agent-panel">
      {agents && onAgentChange ? (
        <div className="agent-pick">
          <span className="ap-label">执行 Agent</span>
          <select
            className="ap-select"
            value={agentId ?? ""}
            disabled={busy}
            onChange={(event) => onAgentChange(event.target.value || null)}
          >
            <option value="">内置 DSH（默认）</option>
            {agents.map((agent) => (
              <option key={agent.id} value={agent.id}>
                {agentDisplayName(agent.spec.name)}
                {agent.spec.runtime && agent.spec.runtime !== "dsh" ? ` · ${agent.spec.runtime}` : ""}
              </option>
            ))}
          </select>
          <span className="ap-model">{dsh?.enabled ? `${dsh.provider}/${dsh.model}` : "DSH 未启用"}</span>
        </div>
      ) : null}

      <div className="ag-chat" ref={scrollRef}>
        <div className="ag-chat-head">
          <span>增量改码</span>
          <span className="ag-chat-sub">
            {selectedLabel ?? (dsh?.enabled ? `${dsh.provider}/${dsh.model}` : "DSH 运行时未启用")}
          </span>
          {turns.length > 0 ? (
            <button type="button" className="link" onClick={clear}>
              清空
            </button>
          ) : null}
        </div>
        {turns.length === 0 ? (
          <div className="ag-note">{emptyNote}</div>
        ) : (
          turns.map((turn) => (
            <div key={turn.id} className={`ag-turn is-${turn.role}`}>
              <div className="ag-turn-meta">
                {turn.role === "user" ? "你" : "Agent"}
                {turn.status === "running" ? " · 执行中…" : null}
                {turn.status === "done" && turn.durationMs ? ` · ${turn.durationMs.toFixed(1)}s` : null}
              </div>
              {turn.role === "user" ? (
                <div className="ag-bubble">{turn.text}</div>
              ) : turn.status === "failed" || turn.status === "stopped" ? (
                <StructuredMessageCard
                  card={{ type: "run", status: turn.status === "failed" ? "failed" : "cancelled", runId: turn.runId ?? "" }}
                  content={turn.text}
                />
              ) : (
                <div className="ag-agent-text">{turn.text || (turn.status === "running" ? "正在执行…" : "")}</div>
              )}
            </div>
          ))
        )}
      </div>

      {error ? <div className="ag-error">{error}</div> : null}

      {aboveCompose}

      <div className="ag-compose">
        {composeTop}
        <textarea
          aria-label="Agent 指令"
          className="ag-input"
          value={draft}
          placeholder={dshReady ? placeholder : "DSH 运行时未启用，无法下发指令"}
          disabled={!dshReady || busy}
          onChange={(event) => setDraft(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
              event.preventDefault();
              void send();
            }
          }}
        />
        <div className="ag-compose-foot">
        <div className="ag-compose-controls">
          <ComposerAttachmentMenu attachments={attachments} onChange={setAttachments} onOpenTools={() => document.querySelector<HTMLButtonElement>('[data-tools-open]')?.click()} modelSelect={<select aria-label="模型来源" className="ap-select" value={builtin.selectedOffer ? `flux:${builtin.selectedOffer.model}` : selectedModel} disabled={busy || builtin.loading} onChange={(event) => {
            const value = event.target.value;
            if (value.startsWith("flux:")) builtin.setSelectedModel(value.slice(5));
            else {
              builtin.setSelectedModel("");
              setSelectedModel(value);
              if (value) window.localStorage.setItem(`${storageKey}.model`, value);
              else window.localStorage.removeItem(`${storageKey}.model`);
            }
          }}>
            <option value="">默认模型</option>
            {builtin.offers.map((offer) => <option key={offer.offerId} value={`flux:${offer.model}`}>Flux · {offer.displayName}</option>)}
            {modelGroups.map(([group, choices]) => <optgroup key={group} label={group}>{choices.map((choice) => <option key={choice.value} value={choice.value}>{choice.label}</option>)}</optgroup>)}
          </select>} />
          <div className="ag-compose-tools">
          <ThinkingLevelSelect
            value={thinkingLevel}
            capability={CHAT_THINKING_CAPABILITY}
            onChange={changeThinkingLevel}
            disabled={busy}
          />
          <PermissionModeSelect
            value={permissionMode}
            onChange={changePermission}
            disabled={busy}
          />
          </div>
        </div>

          <span className="ag-compose-hint">{composeHint}</span>
          {busy && runId ? (
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => void stop()}>
              停止
            </button>
          ) : null}
          <button
            type="button"
            className="btn btn-primary btn-sm"
            disabled={!dshReady || busy || !draft.trim()}
            onClick={() => void send()}
          >
            <span aria-hidden="true">↑</span><span className="sr-only">发送</span>
          </button>
        </div>
      </div>
    </div>
  );
}
