import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useLocation } from "react-router-dom";
import { api } from "../api/client";
import { openCommandPalette, queueIdeIntent } from "../app/commands";
import { platform } from "../app/platform";
import type { View } from "../app/router";
import { queueSoloIntent } from "../app/soloIntent";
import { openTerminalWindow } from "../app/terminalWindow";
import { Icon } from "./Icon";
import {
  NAV_GROUPS,
  NAV_MODES,
  VIEW_GROUP,
  VIEW_LABEL,
  type NavItem,
} from "./nav";
import { setPref, usePrefs } from "./prefs";
import { WorkspaceContent } from "./WorkspaceContent";
import { useDesktopWorkspace } from "../app/DesktopWorkspace";
import { WorkspacePicker } from "../components/workspace/WorkspacePicker";
import { BrandMark } from "../brand/BrandMark";

export function Shell({
  view,
  navigate,
}: {
  view: View;
  navigate: (v: View) => void;
}) {
  const prefs = usePrefs();
  const desktop = Boolean(useDesktopWorkspace());
  const embedded = view === "solo" || view === "ide";
  const desktopMode = desktop && embedded;
  const location = useLocation();
  const [mobileOpen, setMobileOpen] = useState(false);
  const navigationRef = useRef<HTMLElement>(null);
  const menuRef = useRef<HTMLButtonElement>(null);
  const health = useQuery({
    queryKey: ["health"],
    queryFn: api.health,
    refetchInterval: 30_000,
  });
  const dsh = useQuery({
    queryKey: ["dsh-status"],
    queryFn: api.dshStatus,
    refetchInterval: 30_000,
  });

  useEffect(() => {
    setMobileOpen(false);
    document.title = `${VIEW_LABEL[view]} · Flux`;
  }, [view]);
  useEffect(() => {
    const close = (event: KeyboardEvent) => {
      if (event.key === "Escape") setMobileOpen(false);
    };
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, []);
  useEffect(() => {
    if (!mobileOpen) return;
    const navigation = navigationRef.current;
    const controls = () => [
      ...(navigation?.querySelectorAll<HTMLButtonElement>(
        "button:not(:disabled)",
      ) ?? []),
    ];
    controls()[0]?.focus();
    const containFocus = (event: KeyboardEvent) => {
      if (event.key !== "Tab") return;
      const buttons = controls();
      const first = buttons[0],
        last = buttons[buttons.length - 1];
      if (event.shiftKey && document.activeElement === first) {
        event.preventDefault();
        last?.focus();
      } else if (!event.shiftKey && document.activeElement === last) {
        event.preventDefault();
        first?.focus();
      }
    };
    window.addEventListener("keydown", containFocus);
    return () => {
      window.removeEventListener("keydown", containFocus);
      if (navigation?.contains(document.activeElement))
        menuRef.current?.focus();
    };
  }, [mobileOpen]);
  useEffect(() => {
    document.getElementById("workspace-content")?.scrollTo(0, 0);
    document
      .getElementById("workspace-content")
      ?.focus({ preventScroll: true });
  }, [location.pathname, location.search]);

  const go = (next: View) => {
    setMobileOpen(false);
    navigate(next);
  };
  const navButton = (item: NavItem) => (
    <button
      key={item.id}
      type="button"
      className={`flx-nav ${view === item.id ? "is-current" : ""}`}
      aria-current={view === item.id ? "page" : undefined}
      title={item.label}
      onClick={() => go(item.id)}
    >
      <Icon name={item.icon} />
      <span>{item.label}</span>
      {view === item.id ? <i /> : null}
    </button>
  );
  return (
    <div
      className={`fx-root flx-app ${prefs.wide ? "is-wide" : "is-compact"} ${mobileOpen ? "nav-open" : ""}${desktopMode ? " flx-desktop-mode" : ""}`}
    >
      <a className="flx-skip" href="#workspace-content">
        跳到主要内容
      </a>
      {mobileOpen ? (
        <button
          className="flx-nav-scrim"
          aria-label="关闭导航"
          onClick={() => setMobileOpen(false)}
        />
      ) : null}
      {!desktopMode ? <aside
        ref={navigationRef}
        className="flx-sidebar"
        aria-label="主导航"
        role={mobileOpen ? "dialog" : undefined}
        aria-modal={mobileOpen || undefined}
      >
        <button
          className="flx-brand"
          onClick={() => go("overview")}
          aria-label="Flux 工作概览"
        >
          <span className="flx-mark">
            <BrandMark />
          </span>
          <span className="flx-brand-name">
            flux<span>WORKSPACE</span>
          </span>
        </button>
        <div className="flx-workspace-id">
          <Icon name="folder" />
          <span>
            我的工作空间<small>项目 · 任务 · 变更</small>
          </span>
        </div>
        <nav className="flx-navigation">
          <div className="flx-nav-group">
            <div className="flx-nav-caption">开始工作</div>
            {!desktop ? NAV_MODES.map(navButton) : null}
          </div>
          {NAV_GROUPS.map((group) => (
            <div className="flx-nav-group" key={group.label}>
              <div className="flx-nav-caption">{group.label}</div>
              {group.items.map(navButton)}
            </div>
          ))}
        </nav>
        <div className="flx-sidebar-foot">
          <button
            className="flx-nav"
            onClick={() => setPref("wide", !prefs.wide)}
            aria-label={prefs.wide ? "收起侧栏" : "展开侧栏"}
          >
            <Icon name="grid" />
            <span>收起导航</span>
          </button>
          <div className="flx-instance">
            <span className="flx-instance-avatar"><BrandMark /></span>
            <span>
              Flux 工作台
              <small>
                {platform.label} ·{" "}
                {health.data
                  ? "已连接"
                  : health.isPending
                    ? "正在连接"
                    : "连接中断"}
              </small>
            </span>
            <i className={health.data ? "is-online" : ""} />
          </div>
        </div>
      </aside> : null}
      <div className="flx-body" inert={mobileOpen}>
        <header className="flx-topbar">
          {!desktopMode ? <button
            ref={menuRef}
            className="flx-mobile-menu fx-iconbtn"
            aria-label="打开导航"
            aria-expanded={mobileOpen}
            onClick={() => setMobileOpen(!mobileOpen)}
          >
            <Icon name="grid" />
          </button> : null}
          {desktop ? (
            <>
              {desktopMode && (
                <button type="button" className="flx-mode-brand" aria-label="Flux 工作概览" onClick={() => go("overview")}>
                  <BrandMark /><span>Flux</span>
                </button>
              )}
              <nav className="flx-mode-switch" aria-label="工作模式">
                <button type="button" aria-current={view === "solo" ? "page" : undefined} onClick={() => go("solo")}>
                  <Icon name="bot" /> Solo
                </button>
                <button type="button" aria-current={view === "ide" ? "page" : undefined} onClick={() => go("ide")}>
                  <Icon name="code" /> IDE
                </button>
              </nav>
              <div className="flx-mode-project"><WorkspacePicker onOverview={() => go("overview")} /></div>
            </>
          ) : <div className="flx-breadcrumb">
            <span>{VIEW_GROUP[view]}</span>
            <Icon name="chevron" />
            <strong>{VIEW_LABEL[view]}</strong>
          </div>}
          <button className="flx-search" aria-label="搜索页面或命令" onClick={openCommandPalette}>
            <Icon name="search" />
            <span>搜索页面或命令</span>
            <kbd>{platform.modifier} K</kbd>
          </button>
          {!desktopMode ? <button
            className="fx-iconbtn"
            aria-label="打开 Agent 终端"
            title="Agent 终端"
            onClick={openTerminalWindow}
          >
            <Icon name="terminal" />
          </button> : null}
          <button
            className="fx-iconbtn"
            aria-label={
              prefs.theme === "light" ? "切换深色主题" : "切换浅色主题"
            }
            title="切换主题"
            onClick={() =>
              setPref("theme", prefs.theme === "light" ? "dark" : "light")
            }
          >
            <Icon name={prefs.theme === "light" ? "moon" : "sun"} />
          </button>
        </header>
        {embedded && !desktopMode ? (
          <div className="flx-contextbar">
            <div className="flx-context-title">
              {view === "ide" ? (
                <WorkspacePicker />
              ) : (
                <>
                  <Icon name="play" />
                  <strong>任务工作区</strong>
                  <span>从需求到可审查的变更</span>
                </>
              )}
            </div>
            <div className="flx-context-actions">
              {view === "solo" ? (
                <>
                  <button onClick={() => queueSoloIntent("projects")}>
                    <Icon name="folder" />
                    项目
                  </button>
                  <button onClick={() => queueSoloIntent("agents")}>
                    <Icon name="bot" />
                    Agents
                  </button>
                  <button
                    title="工具与上下文"
                    onClick={() => queueSoloIntent("tools")}
                  >
                    <Icon name="layers" />
                    工具
                  </button>
                  <button onClick={() => go("ide")}>
                    <Icon name="code" />
                    查看代码
                  </button>
                </>
              ) : (
                <>
                  <button onClick={() => queueIdeIntent("files")}>
                    <Icon name="files" />
                    文件
                  </button>
                  <button onClick={() => queueIdeIntent("search")}>
                    <Icon name="search" />
                    搜索
                  </button>
                  <button onClick={() => queueIdeIntent("changes")}>
                    <Icon name="diff" />
                    变更
                  </button>
                  <button onClick={() => queueIdeIntent("git")}>
                    <Icon name="git" />
                    Git
                  </button>
                  <button onClick={() => queueIdeIntent("bottom")}>
                    <Icon name="terminal" />
                    面板
                  </button>
                </>
              )}
            </div>
          </div>
        ) : null}
        <main
          id="workspace-content"
          tabIndex={-1}
          className={`fx-content ${embedded ? "fx-nopad" : "flx-page"}`}
        >
          <WorkspaceContent view={view} navigate={navigate} />
        </main>
        {prefs.statusbar ? (
          <footer className="flx-status">
            <span>
              <i className={health.data ? "is-online" : "is-warning"} />
              {health.data
                ? `后端正常 · ${health.data.env}`
                : health.isPending
                  ? "正在连接后端…"
                  : "后端未连接"}
            </span>
            {dsh.data ? (
              <span className="flx-status-model">
                {dsh.data.provider} / {dsh.data.model}
              </span>
            ) : null}
            <span className="flx-status-path" title={dsh.data?.workspace}>
              {dsh.data?.workspace || "Flux Workspace"}
            </span>
          </footer>
        ) : null}
      </div>
    </div>
  );
}
