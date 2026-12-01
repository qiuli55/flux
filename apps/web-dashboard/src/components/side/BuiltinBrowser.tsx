/**
 * Solo 侧栏的内置浏览器（R8）。
 *
 * - 桌面端：由 Electron 主进程用 WebContentsView 叠在这个容器位置上，是真正的浏览器，
 *   独立 session（persist:flux-user-browser），可打开任意 http/https 页面；
 * - Web 端：只保留地址栏并如实说明「需要电脑」。真实浏览器与 Agent 独立会话只在
 *   已连接的 Electron 桌面端运行，当前工作台页面不会用 iframe 冒充浏览器。
 */
import { useCallback, useEffect, useRef, useState } from "react";

import type { DesktopBrowserState } from "../../desktop/types";
import {
  BROWSER_HOME,
  currentWorkbenchOrigin,
  displayAddress,
  resolveBrowserAddress,
} from "./browserAddress";

const EMPTY_STATE: DesktopBrowserState = {
  url: "",
  title: "",
  can_go_back: false,
  can_go_forward: false,
  loading: false,
};

function boundsOf(element: HTMLElement | null) {
  if (!element) return null;
  const rect = element.getBoundingClientRect();
  if (rect.width <= 0 || rect.height <= 0) return null;
  return { x: rect.left, y: rect.top, width: rect.width, height: rect.height };
}

export function BuiltinBrowser() {
  const bridge = window.fluxDesktop;
  const userBrowser = bridge?.userBrowser;
  const isDesktop = Boolean(bridge?.isDesktop && userBrowser);
  const hostRef = useRef<HTMLDivElement | null>(null);
  const [address, setAddress] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [state, setState] = useState<DesktopBrowserState>(EMPTY_STATE);

  useEffect(() => {
    if (!userBrowser) return;
    return userBrowser.onState((next) => setState(next));
  }, [userBrowser]);

  useEffect(() => {
    if (!userBrowser) return;
    setAddress(displayAddress(state.url));
  }, [state.url, userBrowser]);

  const syncBounds = useCallback(() => {
    if (!userBrowser) return;
    userBrowser.setBounds(boundsOf(hostRef.current));
  }, [userBrowser]);

  useEffect(() => {
    if (!userBrowser) return;
    syncBounds();
    const element = hostRef.current;
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(syncBounds);
    if (element && observer) observer.observe(element);
    window.addEventListener("resize", syncBounds);
    window.addEventListener("scroll", syncBounds, true);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", syncBounds);
      window.removeEventListener("scroll", syncBounds, true);
      userBrowser.setBounds(null);
    };
  }, [userBrowser, syncBounds]);

  const submit = useCallback(
    async (event?: React.FormEvent) => {
      event?.preventDefault();
      const resolved = resolveBrowserAddress(address, [currentWorkbenchOrigin()]);
      if (resolved.kind === "error") {
        setError(resolved.message ?? "地址无效");
        return;
      }
      if (!isDesktop) {
        // Web 工作台不内嵌网页，也不假装浏览器已打开；真正的浏览器只在桌面端运行。
        setError(
          "内置浏览器只在本机 Electron 桌面端运行，当前 Web 工作台页面不能打开网页；打开浏览器需要电脑。",
        );
        return;
      }
      setError(null);
      const target = resolved.url ?? BROWSER_HOME;
      const result = await userBrowser!.navigate(target);
      if (!result.ok) setError(result.message ?? "无法打开该地址");
      else if (result.url) setState((previous) => ({ ...previous, url: result.url ?? "" }));
    },
    [address, isDesktop, userBrowser],
  );

  const action = useCallback(
    (name: "back" | "forward" | "reload" | "home") => {
      if (!isDesktop) return;
      void userBrowser!.action(name);
    },
    [isDesktop, userBrowser],
  );

  return (
    <section className="card side-card sb-browser">
      <div className="side-head">
        <b>{isDesktop ? "内置浏览器" : "浏览器"}</b>
        <span className="chip chip-dim">{isDesktop ? "桌面端" : "需要电脑"}</span>
      </div>

      <form className="sb-address" role="search" onSubmit={(event) => void submit(event)}>
        <input
          aria-label="地址栏"
          className="sb-address-input"
          placeholder="输入网址或搜索词"
          value={address}
          onChange={(event) => setAddress(event.target.value)}
          onFocus={(event) => event.currentTarget.select()}
          spellCheck={false}
        />
        {isDesktop ? (
          <span className="sb-address-actions">
            <button type="button" title="后退" onClick={() => action("back")} disabled={!state.can_go_back}>←</button>
            <button type="button" title="前进" onClick={() => action("forward")} disabled={!state.can_go_forward}>→</button>
            <button type="button" title="刷新" onClick={() => action("reload")}>⟳</button>
            <button type="button" title="主页" onClick={() => action("home")}>⌂</button>
          </span>
        ) : null}
        <button type="submit" className="btn btn-xs btn-primary">打开</button>
      </form>

      {error ? (
        <div className="empty-note" role="alert">{error}</div>
      ) : null}

      {isDesktop ? (
        <>
          <div className="sb-browser-frame" ref={hostRef} aria-label="内置浏览器视图" />
          <div className="sb-browser-meta">
            <span>{state.title || "尚未打开页面"}</span>
            <span>{state.loading ? "加载中…" : state.url}</span>
          </div>
          <p className="ext-agent-note">
            这是本机桌面端的真实浏览器（独立会话，不与系统浏览器共用登录态）。
            打开「操作内置浏览器」后 Agent 才能阅读和操作它；关掉后立即拒绝。
          </p>
        </>
      ) : (
        <>
          <div className="sb-browser-empty">
            真实浏览器只在本机 Electron 桌面端运行，当前 Web 工作台不会内嵌网页。
          </div>
          <div className="sb-browser-meta">
            <span>未打开页面</span>
          </div>
          <p className="ext-agent-note">
            打开浏览器需要电脑：内置浏览器和 Agent 的独立浏览器会话只在已连接的桌面端运行。
            当前 Web 工作台页面不会用 iframe 打开网页，也不能在这里操作浏览器。
          </p>
        </>
      )}
    </section>
  );
}

/** Agent 自己的浏览器会话：用户可见，单独标注，不与上面的用户浏览器混用。 */
export function AgentBrowserPanel() {
  const bridge = window.fluxDesktop;
  const agentBrowser = bridge?.agentBrowser;
  const hostRef = useRef<HTMLDivElement | null>(null);
  const [active, setActive] = useState(false);
  const [state, setState] = useState<DesktopBrowserState>(EMPTY_STATE);

  useEffect(() => {
    if (!agentBrowser) return;
    return agentBrowser.onState((next) => {
      setActive(next.active);
      setState(next);
    });
  }, [agentBrowser]);

  const syncBounds = useCallback(() => {
    agentBrowser?.setBounds(boundsOf(hostRef.current));
  }, [agentBrowser]);

  useEffect(() => {
    if (!agentBrowser) return;
    syncBounds();
    const element = hostRef.current;
    const observer = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(syncBounds);
    if (element && observer) observer.observe(element);
    window.addEventListener("resize", syncBounds);
    window.addEventListener("scroll", syncBounds, true);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", syncBounds);
      window.removeEventListener("scroll", syncBounds, true);
      // 侧栏不再可见：通知主进程。主进程必须立刻弹出可见的 Agent 浏览器窗口，
      // 而不是先隐藏视图、等下一次 browser.* 命令再弹。
      agentBrowser.setBounds(null);
    };
  }, [agentBrowser, syncBounds]);

  if (!agentBrowser) {
    return (
      <section className="card side-card">
        <div className="side-head"><b>Agent 浏览器</b><span className="chip chip-dim">需要电脑</span></div>
        <div className="empty-note">
          Agent 的独立浏览器会话只在本机 Electron 桌面端运行，打开或操作它需要电脑。
          Web 工作台不会内嵌网页，也不能假装会话已打开。
        </div>
      </section>
    );
  }

  return (
    <section className="card side-card sb-browser">
      <div className="side-head">
        <b>Agent 浏览器</b>
        <span className={`tl-badge ${active ? "b-run" : ""}`}>{active ? "进行中" : "未打开"}</span>
      </div>
      <div className="sb-browser-frame" ref={hostRef} aria-label="Agent 浏览器视图" />
      <div className="sb-browser-meta">
        <span>{state.title || (active ? "加载中…" : "Agent 尚未打开浏览器会话")}</span>
        <span>{state.url || ""}</span>
      </div>
      <p className="ext-agent-note">
        这是 Agent 的独立浏览器会话，和用户自己的内置浏览器分开。
        只有当前执行 Agent 打开「操作内置浏览器」时才能使用；关闭后立即停止。
      </p>
    </section>
  );
}

export { BROWSER_HOME };
