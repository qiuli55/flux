/**
 * Solo 侧栏的内置浏览器（R8）。
 *
 * - 桌面端：由 Electron 主进程用 WebContentsView 叠在这个容器位置上，是真正的浏览器，
 *   独立 session（persist:flux-user-browser），可打开任意 http/https 页面；
 * - Web 端：地址栏 + 受控 iframe，诚实说明有的站点会拒绝被嵌入；
 *   Agent 在 Web 上不能操作浏览器（必须走电脑上的桌面端独立会话）。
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
  const [webUrl, setWebUrl] = useState("");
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
      setError(null);
      const target = resolved.url ?? BROWSER_HOME;
      if (!isDesktop) {
        setWebUrl(target);
        return;
      }
      const result = await userBrowser!.navigate(target);
      if (!result.ok) setError(result.message ?? "无法打开该地址");
      else if (result.url) setState((previous) => ({ ...previous, url: result.url ?? "" }));
    },
    [address, isDesktop, userBrowser],
  );

  const action = useCallback(
    (name: "back" | "forward" | "reload" | "home") => {
      if (isDesktop) void userBrowser!.action(name);
      else if (name === "home") setWebUrl("");
      else setError("Web 端嵌入浏览器的前进 / 后退受站点安全策略限制，可重新输入地址。");
    },
    [isDesktop, userBrowser],
  );

  const shownUrl = isDesktop ? state.url : webUrl;

  return (
    <section className="card side-card sb-browser">
      <div className="side-head">
        <b>{isDesktop ? "内置浏览器" : "浏览器"}</b>
        <span className="chip chip-dim">{isDesktop ? "桌面端" : "Web 嵌入"}</span>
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
            <span>{state.loading ? "加载中…" : shownUrl}</span>
          </div>
          <p className="ext-agent-note">
            这是本机桌面端的真实浏览器（独立会话，不与系统浏览器共用登录态）。
            打开「操作内置浏览器」后 Agent 才能阅读和操作它；关掉后立即拒绝。
          </p>
        </>
      ) : (
        <>
          {webUrl ? (
            <iframe
              key={webUrl}
              className="sb-browser-frame"
              title="内置浏览器页面"
              src={webUrl}
              referrerPolicy="no-referrer"
              sandbox="allow-scripts allow-same-origin allow-forms allow-popups"
            />
          ) : (
            <div className="sb-browser-empty">输入 http / https 地址开始浏览。</div>
          )}
          <div className="sb-browser-meta">
            <span>{webUrl || "未打开页面"}</span>
          </div>
          <p className="ext-agent-note">
            Web 端用受控 iframe 浏览；有的站点会拒绝被嵌入（例如设置了
            X-Frame-Options），此时请改用桌面端或系统浏览器。
            Agent 在 Web 上不能操作浏览器：它的独立浏览器会话只在本机电脑的桌面端运行。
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
          Agent 的独立浏览器会话只在本机 Electron 桌面端运行。Web 端不能假装打开或操作它。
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
