/**
 * Solo 聊天面板（设计稿 v2 的 .chat-block）。
 *
 * 与设计稿一致的交互全部保留：面板内独立滚动、自绘滚动条（可拖动、轨道上滚轮照常滚聊天）、
 * 向上懒加载更早消息并按高度差修正位置、新消息滑入、affectUI ThinkingLoader 思考指示、
 * 悬停出现 affectUI MessageActions「复制」与「引用」、「— 已加载全部消息 —」分隔行、右下角「回到最新 ↓」。
 *
 * 数据全部是后端落库的真实消息（GET /tasks/{id}/messages，seq 游标分页），
 * 本组件不做任何本地伪造。
 */
import { Fragment, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";

import type { TaskMessage } from "../../api/types";
import { EmptyState } from "../aui/empty-state-clean";
import { MessageActions } from "../aui/message-actions-clean";
import { Loading, Skeleton } from "../aui/skeleton-clean";
import { Spinner } from "../aui/spinner-clean";
import { ThinkingLoader } from "../aui/thinking-loader-clean";
import { StreamTimeline } from "../stream/StreamTimeline";
import { dedupeStreamText, ensureRunningSnapshot, type StreamSnapshot } from "../stream/streamModel";
import { useRunCompletionNotify } from "../stream/useRunCompletionNotify";
import { presentMessage, StructuredMessageCard } from "./MessageCards";
import { TeamJobsCard } from "../team/TeamJobsCard";

const FLUX_AVATAR = (
  <svg viewBox="0 0 24 24">
    <path d="M12 2 22 12 12 22 2 12Z" fill="currentColor" />
  </svg>
);

/** 后端时间戳是 UTC 的 naive ISO 串，展示前补上时区标记再转本地时间 */
export function clockOf(iso: string): string {
  if (!iso) return "--:--";
  const hasZone = /(Z|[+-]\d{2}:?\d{2})$/.test(iso);
  const date = new Date(hasZone ? iso : `${iso}Z`);
  if (Number.isNaN(date.getTime())) return "--:--";
  return `${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`;
}

/**
 * 拆出用户消息里的「引用」前缀：落库格式为 `引用：「原文」\n\n正文`，
 * 展示时把引用内容单独渲染成气泡顶部的一行（与设计稿的 .quote-line 一致）。
 */
export function splitQuote(content: string): { quote: string | null; body: string } {
  if (!content.startsWith("引用：")) return { quote: null, body: content };
  const splitAt = content.indexOf("\n\n");
  if (splitAt === -1) return { quote: content.slice(3), body: "" };
  return { quote: content.slice(3, splitAt), body: content.slice(splitAt + 2) };
}

function ClarifyBlock({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  const [folded, setFolded] = useState(false);
  return (
    <div className={`clarify${folded ? " is-folded" : ""}`}>
      <button
        type="button"
        className="clarify-head"
        onClick={() => setFolded((prev) => !prev)}
      >
        <span>{title}</span>
        <i className="chev">⌄</i>
      </button>
      <ul className="clarify-list">{children}</ul>
    </div>
  );
}

interface Props {
  taskId: string | null;
  agentName?: string;
  messages: TaskMessage[];
  hasMore: boolean;
  loading: boolean;
  loadingOlder: boolean;
  error: string | null;
  sending: boolean;
  /** 当前任务的实时工作流（思考 / 命令 / 正文 + Working 状态行） */
  stream?: StreamSnapshot;
  /** 任务是否正在执行：还没有任何增量时也要显示 Working 状态行 */
  running?: boolean;
  onLoadOlder: () => void;
  onRetry?: () => Promise<void>;
  onCopy: (text: string) => void;
  onQuote: (text: string) => void;
}

export function SoloChat({
  taskId,
  agentName = "flux",
  messages,
  hasMore,
  loading,
  loadingOlder,
  error,
  sending,
  stream,
  running = false,
  onLoadOlder,
  onRetry,
  onCopy,
  onQuote,
}: Props) {
  const wrapRef = useRef<HTMLDivElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const trackRef = useRef<HTMLDivElement>(null);
  const thumbRef = useRef<HTMLElement>(null);
  const chatRef = useRef<HTMLDivElement>(null);

  const [away, setAway] = useState(false);
  const [trackVisible, setTrackVisible] = useState(false);
  const [thumb, setThumb] = useState({ height: 0, top: 0 });
  const [retrying, setRetrying] = useState(false);

  const retry = async () => {
    if (!onRetry || retrying) return;
    setRetrying(true);
    try {
      await onRetry();
    } finally {
      setRetrying(false);
    }
  };

  // 向上加载前记录高度，插入更早消息后按高度差修正 scrollTop，保持可见内容不跳
  const heightBeforeRef = useRef<number | null>(null);
  const taskRef = useRef<string | null>(null);
  /** 已滚动到的最后一条消息 id（与设计稿一致：新消息到达即回到底部） */
  const lastIdRef = useRef<string | null>(null);
  const prevSendingRef = useRef(false);

  const updateThumb = useCallback(() => {
    const scroller = scrollRef.current;
    const wrap = wrapRef.current;
    if (!scroller || !wrap) return;
    const trackH = wrap.clientHeight - 10;
    const scrollH = scroller.scrollHeight;
    const clientH = scroller.clientHeight;
    if (trackH <= 0 || scrollH <= clientH + 1) {
      setTrackVisible(false);
      return;
    }
    setTrackVisible(true);
    const height = Math.max(30, Math.round((trackH * clientH) / scrollH));
    const top = Math.round((trackH - height) * (scroller.scrollTop / (scrollH - clientH)));
    setThumb({ height, top });
  }, []);

  const updateAway = useCallback(() => {
    const scroller = scrollRef.current;
    if (!scroller) return;
    const gap = scroller.scrollHeight - scroller.scrollTop - scroller.clientHeight;
    setAway(gap > 12);
  }, []);

  const scrollToBottom = useCallback((smooth: boolean) => {
    const scroller = scrollRef.current;
    if (!scroller) return;
    if (smooth) scroller.scrollTo({ top: scroller.scrollHeight, behavior: "smooth" });
    else scroller.scrollTop = scroller.scrollHeight;
    updateAway();
    updateThumb();
  }, [updateAway, updateThumb]);

  // 切换任务：回到最新一条
  useEffect(() => {
    if (taskRef.current === taskId) return;
    taskRef.current = taskId;
    requestAnimationFrame(() => scrollToBottom(false));
  }, [taskId, scrollToBottom]);

  // 消息变化：首次加载/新消息回到底部（与设计稿 scrollChatBottom 同口径）；
  // 懒加载插入更早消息时按高度差保持当前位置，不跳回底部
  useLayoutEffect(() => {
    const scroller = scrollRef.current;
    if (!scroller) return;
    if (heightBeforeRef.current !== null) {
      scroller.scrollTop += scroller.scrollHeight - heightBeforeRef.current;
      heightBeforeRef.current = null;
    } else {
      const last = messages[messages.length - 1]?.id ?? null;
      if (last !== null && last !== lastIdRef.current) {
        if (lastIdRef.current === null) scroller.scrollTop = scroller.scrollHeight;
        else scroller.scrollTo({ top: scroller.scrollHeight, behavior: "smooth" });
      }
      lastIdRef.current = last;
      // 发送瞬间（打字指示器出现）同样回到底部，保证自己的消息与进度可见
      if (sending && !prevSendingRef.current) {
        scroller.scrollTo({ top: scroller.scrollHeight, behavior: "smooth" });
      }
      prevSendingRef.current = sending;
    }
    updateAway();
    updateThumb();
  }, [messages, sending, updateAway, updateThumb]);

  // 本轮最终答复已落库成消息时，时间线尾部那段正文就不再重复画一遍
  const persistedReply = useMemo(() => {
    const resultId = stream?.resultMessageId;
    if (!resultId) return "";
    return messages.find((message) => message.id === resultId)?.content ?? "";
  }, [stream?.resultMessageId, messages]);
  const visibleStream = useMemo(() => {
    if (!stream) return stream;
    return ensureRunningSnapshot(dedupeStreamText(stream, persistedReply), running);
  }, [stream, persistedReply, running]);
  // 页面在后台时，本轮结束发系统通知（标题用最近一条用户消息）
  const notifyTitle = useMemo(() => {
    const lastUser = [...messages].reverse().find((m) => m.role === "user");
    return lastUser ? lastUser.content.slice(0, 40) : "当前对话";
  }, [messages]);
  useRunCompletionNotify(visibleStream, notifyTitle);
  const hasWorkflow = Boolean(
    visibleStream && (visibleStream.stages.length > 0 || visibleStream.errors.length > 0),
  );
  const workflow = hasWorkflow && visibleStream ? (
    <div className="msg is-in" key="stream-workflow">
      <span className="ava ava-flux">{FLUX_AVATAR}</span>
      <div className="msg-body">
        <div className="msg-meta">Flux · 工作流</div>
        <StreamTimeline snapshot={visibleStream} showStatus={false} />
      </div>
    </div>
  ) : null;
  /**
   * 本轮最终答复落库后的那条消息：工作流挂在它上面，过程在前、结果在后。
   * 只认本轮真正落库的 message id（resultMessageId），避免把工作流错放到上一轮答复前。
   */
  const lastReplyId = useMemo(() => {
    const resultId = visibleStream?.resultMessageId;
    if (!resultId) return "";
    return messages.some((message) => message.id === resultId) ? resultId : "";
  }, [visibleStream?.resultMessageId, messages]);
  const finalReplyRendered = Boolean(workflow) && Boolean(lastReplyId);
  const streamRevision = visibleStream?.stages.length ?? 0;
  const streamTail = visibleStream?.stages[visibleStream.stages.length - 1];
  const streamTailSize =
    streamTail && streamTail.type !== "tool" ? streamTail.text.length : streamTail ? streamTail.step.output.length : 0;
  // 流式时间线更新：贴在底部时继续跟随；用户上翻后不抢滚动位置
  useLayoutEffect(() => {
    const scroller = scrollRef.current;
    if (!scroller) return;
    if (!away) scroller.scrollTop = scroller.scrollHeight;
    updateThumb();
  }, [streamRevision, streamTailSize, away, updateThumb]);

  // 内容高度变化（图片/输入指示器/窗口缩放）时同步滑块
  useEffect(() => {
    const chat = chatRef.current;
    if (!chat || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => updateThumb());
    observer.observe(chat);
    return () => observer.disconnect();
  }, [updateThumb]);

  // 轨道上滚轮照常滚聊天（React 的 onWheel 是 passive，必须用原生监听才能 preventDefault）
  useEffect(() => {
    const track = trackRef.current;
    const scroller = scrollRef.current;
    if (!track || !scroller) return;
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      scroller.scrollTop += event.deltaY;
    };
    track.addEventListener("wheel", onWheel, { passive: false });
    return () => track.removeEventListener("wheel", onWheel);
  }, []);

  // 拖动滑块滚动
  useEffect(() => {
    const thumbEl = thumbRef.current;
    const track = trackRef.current;
    const scroller = scrollRef.current;
    if (!thumbEl || !track || !scroller) return;
    let drag: { y: number; top: number } | null = null;

    const onMove = (event: MouseEvent) => {
      if (!drag) return;
      const trackH = track.clientHeight;
      const height = thumbEl.offsetHeight;
      const top = Math.min(Math.max(0, drag.top + event.clientY - drag.y), trackH - height);
      const max = scroller.scrollHeight - scroller.clientHeight;
      scroller.scrollTop = max * (top / Math.max(1, trackH - height));
    };
    const onUp = () => {
      drag = null;
      track.classList.remove("is-dragging");
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
    const onDown = (event: MouseEvent) => {
      event.preventDefault();
      drag = { y: event.clientY, top: thumbEl.offsetTop };
      track.classList.add("is-dragging");
      window.addEventListener("mousemove", onMove);
      window.addEventListener("mouseup", onUp);
    };

    thumbEl.addEventListener("mousedown", onDown);
    return () => {
      thumbEl.removeEventListener("mousedown", onDown);
      window.removeEventListener("mousemove", onMove);
      window.removeEventListener("mouseup", onUp);
    };
  }, [trackVisible]);

  const handleScroll = () => {
    const scroller = scrollRef.current;
    if (!scroller) return;
    if (scroller.scrollTop <= 24 && hasMore && !loadingOlder) {
      heightBeforeRef.current = scroller.scrollHeight;
      onLoadOlder();
    }
    updateAway();
    updateThumb();
  };


  return (
    <div className="chat-wrap" ref={wrapRef}>
      <div className="chat-scroll" ref={scrollRef} onScroll={handleScroll}>
        <div className="chat" ref={chatRef}>
          {loading ? (
            <Loading
              label="正在加载任务消息"
              style={{ display: "grid", gap: 18, padding: "18px 0" }}
            >
              {[0, 1, 2].map((index) => (
                <div className="msg" key={index}>
                  <Skeleton width={28} height={28} radius="50%" />
                  <div className="msg-body" style={{ display: "grid", gap: 8 }}>
                    <Skeleton line width={86} height={9} />
                    <Skeleton line width={`${92 - index * 14}%`} height={10} />
                    <Skeleton line width={`${64 - index * 10}%`} height={10} />
                  </div>
                </div>
              ))}
            </Loading>
          ) : error ? (
            <div className="chat-hint err" role="alert">
              <span>{error}</span>
              {onRetry ? <button type="button" className="link" disabled={retrying} onClick={() => void retry()}>{retrying ? "正在重新读取…" : "重新读取"}</button> : null}
            </div>
          ) : messages.length === 0 && !sending ? (
            <EmptyState
              bare
              icon={null}
              title="还没有消息"
              text="在下方输入框描述目标，Flux 会在这里开始工作并实时展示过程。"
            />
          ) : (
            <div
              className={`chat-done${hasMore ? " is-hidden" : ""}`}
              id="soloChatDone"
            >
              — 已加载全部消息 —
            </div>
          )}

          {messages.flatMap((message) => {
            if (message.kind === "summary" || message.kind === "handoff") {
              return null;
            }
            const isFinalReply = Boolean(workflow) && message.id === lastReplyId;
            const isUser = message.role === "user";
            const card = taskId ? presentMessage(message, taskId) : null;
            const clarify = message.payload?.clarify ?? [];
            const questions = message.payload?.questions ?? [];
            const confirmation = message.payload?.confirmation ?? [];
            const steps = message.payload?.steps ?? [];
            // 截图消息带 data_url：直接在会话里预览真实画面，不跳到「创作」。
            const shotUrl = message.kind === "screenshot" ? message.payload?.data_url : undefined;
            const shotLabel = message.payload?.label ?? "";
            const { quote, body } = isUser ? splitQuote(message.content) : { quote: null, body: message.content };
            const node = (
              <div
                className="msg is-in"
                key={message.id}
                data-ui-message={isUser ? undefined : ""}
              >
                {isUser ? (
                  <span className="ava ava-user">孟</span>
                ) : (
                  <span className="ava ava-flux">{FLUX_AVATAR}</span>
                )}
                <div className="msg-body">
                  <div className="msg-meta">
                    {isUser ? "你" : agentName} · {clockOf(message.created_at)}
                  </div>
                  {card ? (
                    <StructuredMessageCard card={card} content={message.content} />
                  ) : isUser ? (
                    <div className="bubble">
                      {quote ? <span className="quote-line">{quote}</span> : null}
                      {body}
                    </div>
                  ) : (
                    <div className="msg-text">{message.content}</div>
                  )}
                  {typeof shotUrl === "string" && shotUrl ? (
                    <figure className="msg-shot">
                      <img
                        className="msg-shot-img"
                        src={shotUrl}
                        alt={message.content || "截图"}
                        loading="lazy"
                      />
                      <figcaption>
                        {message.payload?.width && message.payload?.height
                          ? `${message.payload.width} × ${message.payload.height}`
                          : "截图"}
                        {shotLabel ? ` · ${shotLabel}` : ""}
                      </figcaption>
                    </figure>
                  ) : null}
                  {confirmation.length > 0 ? (
                    <ClarifyBlock title={`需求确认（${confirmation.length} 个维度）`}>
                      {confirmation.map((item) => (
                        <li key={`${message.id}-cf-${item.label}`}>
                          <span className="ck">✓</span>
                          <b>{item.label}：</b>
                          {item.value}
                        </li>
                      ))}
                    </ClarifyBlock>
                  ) : null}
                  {questions.length > 0 ? (
                    <ClarifyBlock title={`需要你补充（${questions.length} 项）`}>
                      {questions.map((question, index) => (
                        <li key={`${message.id}-q-${index}`}>
                          <span className="ask">?</span>
                          {question}
                        </li>
                      ))}
                    </ClarifyBlock>
                  ) : null}
                  {clarify.length > 0 ? (
                    <ClarifyBlock title="需求澄清结果">
                      {clarify.map((item) => (
                        <li key={`${message.id}-${item.label}`}>
                          <span className="ck">✓</span>
                          <b>{item.label}：</b>
                          {item.value}
                        </li>
                      ))}
                    </ClarifyBlock>
                  ) : null}
                  {steps.length > 0 ? (
                    <ClarifyBlock title={`执行计划（${steps.length} 步）`}>
                      {steps.map((step, index) => (
                        <li key={`${message.id}-step-${index}`}>
                          <span className="idx">{String(index + 1).padStart(2, "0")}</span>
                          {step}
                        </li>
                      ))}
                    </ClarifyBlock>
                  ) : null}
                </div>
                <div className={`msg-actions${isUser ? "" : " is-ai"}`}>
                  {isUser ? (
                    <>
                      <button
                        type="button"
                        className="msg-act"
                        title="复制"
                        onClick={() => onCopy(message.content)}
                      >
                        复制
                      </button>
                      <button
                        type="button"
                        className="msg-act"
                        title="引用"
                        onClick={() => onQuote(message.content)}
                      >
                        引用
                      </button>
                    </>
                  ) : (
                    <>
                      <MessageActions
                        text={message.content}
                        actions={["copy"]}
                        onCopy={() => onCopy(message.content)}
                        label="消息操作"
                      />
                      <button
                        type="button"
                        className="msg-act"
                        title="引用"
                        onClick={() => onQuote(message.content)}
                      >
                        引用
                      </button>
                    </>
                  )}
                </div>
              </div>
            );
            return isFinalReply ? [<Fragment key="workflow">{workflow}</Fragment>, node] : [node];
          })}

          {!finalReplyRendered && workflow ? workflow : null}

          {taskId ? <TeamJobsCard taskId={taskId} /> : null}

          {sending && !(visibleStream?.live ?? false) ? (
            <div className="msg msg-typing">
              <span className="ava ava-flux">{FLUX_AVATAR}</span>
              <div className="msg-body">
                <div className="msg-meta">{agentName}</div>
                <ThinkingLoader variant="plain" size="sm" phases={["正在思考"]} />
              </div>
            </div>
          ) : null}
        </div>
      </div>

      <div className={`chat-loading${loadingOlder ? "" : " is-hidden"}`}>
        <Spinner size={11} /> 正在加载更早的消息…
      </div>
      <div
        className={`chat-sb${trackVisible ? "" : " is-hidden"}`}
        ref={trackRef}
        aria-hidden="true"
      >
        <i className="chat-sb-thumb" ref={thumbRef} style={{ height: thumb.height, top: thumb.top }} />
      </div>
      <button
        type="button"
        className={`chat-jump${away ? "" : " is-hidden"}`}
        onClick={() => scrollToBottom(true)}
      >
        回到最新 ↓
      </button>
    </div>
  );
}
