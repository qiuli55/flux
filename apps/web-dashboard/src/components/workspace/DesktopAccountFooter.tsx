import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../../api/client";
import type { View } from "../../app/router";
import { Icon } from "../../shell/Icon";
import { DesktopUpdateButton } from "./DesktopUpdateButton";

const windows: Record<string, string> = {
  "rolling_5h": "5 小时", "daily": "每日", "weekly": "每周", "monthly": "每月",
  "5h": "5 小时", "1d": "每日", "7d": "每周", "1m": "每月",
};

export function DesktopAccountFooter({ taskId, navigate, compact = false }: {
  taskId: string | null;
  navigate: (view: View) => void;
  compact?: boolean;
}) {
  const [menu, setMenu] = useState<"account" | "usage" | null>(null);
  const container = useRef<HTMLDivElement>(null);
  const accountButton = useRef<HTMLButtonElement>(null);
  const usageButton = useRef<HTMLButtonElement>(null);
  const account = useQuery({
    queryKey: ["desktop-cloud-session"], queryFn: api.cloudSession,
    refetchInterval: 60_000, retry: false,
  });
  const usage = useQuery({
    queryKey: ["task-usage", taskId],
    queryFn: () => api.taskUsage(taskId!),
    enabled: Boolean(taskId),
    refetchInterval: 8_000,
    retry: false,
  });
  useEffect(() => {
    if (!menu) return;
    const outside = (event: PointerEvent) => {
      if (event.target instanceof Node && !container.current?.contains(event.target)) setMenu(null);
    };
    const escape = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      setMenu(null);
      (menu === "account" ? accountButton : usageButton).current?.focus();
    };
    document.addEventListener("pointerdown", outside);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("pointerdown", outside);
      document.removeEventListener("keydown", escape);
    };
  }, [menu]);
  const user = account.data?.authenticated ? account.data.user : null;
  const quota = usage.data?.quota;
  const official = quota?.windows[0];
  const used = official ? Math.min(100, Math.max(0, official.percent)) : null;
  const totals = usage.data?.totals;
  const formatter = new Intl.NumberFormat("zh-CN");
  const description = quota?.label ?? "对话用量";
  const status = !taskId ? "开始对话后显示用量"
    : usage.isPending ? "正在读取"
    : usage.isError ? "暂时无法读取"
    : used !== null ? `剩余 ${Math.round(100 - used)}%`
    : quota ? "官方额度暂不可用"
    : totals?.records ? `${formatter.format(totals.total_tokens)} tokens` : "暂无用量记录";

  function go(view: View) {
    setMenu(null);
    navigate(view);
  }

  return <div className={`desktop-account-footer${compact ? " is-compact" : ""}`} ref={container}>
    <DesktopUpdateButton />
    <button className="desktop-footer-button" type="button" ref={usageButton}
      aria-expanded={menu === "usage"} aria-label="查看当前对话用量" title={`${description} · ${status}`}
      onClick={() => setMenu(menu === "usage" ? null : "usage")}>
      <span className="desktop-usage-ring" aria-hidden="true" style={used === null ? undefined : { background: `conic-gradient(var(--tn-accent) ${used}%, var(--tn-line) 0)` }} />
      <span><strong>{description}</strong><small>{status}</small></span>
    </button>
    <button className="desktop-footer-button" type="button" ref={accountButton}
      aria-expanded={menu === "account"} aria-label="账户与设置" title={user?.username || "账户与设置"}
      onClick={() => setMenu(menu === "account" ? null : "account")}>
      <span className="desktop-account-avatar" aria-hidden="true">{user?.username?.trim().slice(0, 1).toUpperCase() || <Icon name="user" />}</span>
      <span><strong>{user?.username || "Flux 账号"}</strong>
        <small>{user ? "已登录" : account.isError ? "账户状态不可用" : account.isPending ? "正在读取账户" : "本地使用"}</small>
      </span>
      <Icon name="chevup" />
    </button>
    {menu === "account" ? <div className="desktop-footer-popover" aria-label="账户与设置选项">
      <strong>{user?.username || "Flux 账号"}</strong>
      <small>{user ? "已登录" : account.isError ? "账户状态不可用" : "本地使用"}</small>
      <button type="button" onClick={() => go("settings")}><Icon name="settings" /> 设置</button>
      <button type="button" onClick={() => go("billing")}><Icon name="chart" /> 成本中心</button>
      <button type="button" onClick={() => go("diagnostics")}><Icon name="activity" /> 系统诊断</button>
      {account.isError ? <button type="button" onClick={() => void account.refetch()}>重新读取账户</button> : null}
    </div> : null}
    {menu === "usage" ? <section className="desktop-footer-popover" aria-label="对话用量详情">
      <strong>{description}</strong>
      {quota?.windows.map((window) => <div key={window.key} className="desktop-usage-window">
        <span>{windows[window.key] ?? window.key} · 剩余 {Math.round(100 - Math.min(100, Math.max(0, window.percent)))}%</span>
        <progress max={100} value={Math.min(100, Math.max(0, window.percent))} aria-label="订阅已用百分比" />
        {window.resets_at ? <small>重置 {new Date(window.resets_at).toLocaleString()}</small> : null}
      </div>)}
      {quota?.error ? <small>{quota.error}</small> : null}
      {totals?.records ? <small>本对话 {formatter.format(totals.total_tokens)} tokens · 输入 {formatter.format(totals.input_tokens)} · 输出 {formatter.format(totals.output_tokens)}</small> : quota?.windows.length ? null : <small>{status}</small>}
      {usage.isError ? <button type="button" onClick={() => void usage.refetch()}>重试</button> : null}
    </section> : null}
  </div>;
}
