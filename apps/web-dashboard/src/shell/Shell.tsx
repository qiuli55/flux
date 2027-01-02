import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useLocation } from "react-router-dom";
import { api } from "../api/client";
import { openCommandPalette, queueIdeIntent } from "../app/commands";
import { useDesktopWorkspace } from "../app/DesktopWorkspace";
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
import { WorkspacePicker } from "../components/workspace/WorkspacePicker";
import { BrandMark } from "../brand/BrandMark";
import { toast } from "../app/toast";

export function Shell({
  view,
  navigate,
}: {
  view: View;
  navigate: (v: View) => void;
}) {
  const prefs = usePrefs();
  const workspace = useDesktopWorkspace();
  const desktop = Boolean(workspace);
  const embedded = view === "solo" || view === "ide";
  const desktopMode = desktop && embedded;
  const location = useLocation();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [appMenuOpen, setAppMenuOpen] = useState(false);
  const [extMenuOpen, setExtMenuOpen] = useState(false);
  const [nativeBusy, setNativeBusy] = useState(false);
  const navigationRef = useRef<HTMLElement>(null);
  const menuRef = useRef<HTMLButtonElement>(null);
  const appMenuBtnRef = useRef<HTMLButtonElement>(null);
  const extMenuBtnRef = useRef<HTMLButtonElement>(null);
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
    setAppMenuOpen(false);
    setExtMenuOpen(false);
    document.title = `${VIEW_LABEL[view]} · Flux`;
  }, [view]);
  useEffect(() => {
    const close = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setMobileOpen(false);
        if (appMenuOpen) {
          setAppMenuOpen(false);
          appMenuBtnRef.current?.focus();
        }
        if (extMenuOpen) {
          setExtMenuOpen(false);
          extMenuBtnRef.current?.focus();
        }
      }
    };
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [appMenuOpen, extMenuOpen]);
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
          {!desktop ? (
            <div className="flx-nav-group">
              <div className="flx-nav-caption">开始工作</div>
              {NAV_MODES.map(navButton)}
            </div>
          ) : null}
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
              <div className="flx-topbar-left">
                {desktopMode ? (
                  <div className="flx-pop-anchor">
                    <button
                      ref={appMenuBtnRef}
                      type="button"
                      className={`fx-iconbtn flx-app-trigger${appMenuOpen ? " is-open" : ""}`}
                      aria-label="打开工作台导航"
                      aria-expanded={appMenuOpen}
                      title="页面导航与 Flux 管理"
                      onClick={() => {
                        setExtMenuOpen(false);
                        setAppMenuOpen((prev) => !prev);
                      }}
                    >
                      <Icon name="grid" />
                      <span>导航</span>
                    </button>
                    {appMenuOpen ? (
                      <>
                        <button
                          type="button"
                          className="flx-pop-backdrop"
                          aria-label="关闭工作台导航"
                          onClick={() => setAppMenuOpen(false)}
                        />
                        <div className="flx-pop-menu flx-app-menu" role="menu" aria-label="页面导航与 Flux 管理">
                          {NAV_GROUPS.map((group) => (
                            <div className="flx-pop-section" key={group.label}>
                              <div className="flx-pop-caption">{group.label === "资源与管理" ? "Flux 管理" : group.label}</div>
                              {group.items.map((item) => (
                                <button
                                  key={item.id}
                                  type="button"
                                  role="menuitem"
                                  className={view === item.id ? "is-current" : ""}
                                  onClick={() => {
                                    setAppMenuOpen(false);
                                    go(item.id);
                                  }}
                                >
                                  <Icon name={item.icon} />
                                  <span>{item.label}</span>
                                </button>
                              ))}
                            </div>
                          ))}
                        </div>
                      </>
                    ) : null}
                  </div>
                ) : null}
                <nav className="flx-mode-switch" aria-label="工作模式">
                  <button type="button" aria-current={view === "solo" ? "page" : undefined} onClick={() => go("solo")}>
                    <Icon name="bot" /> Solo
                  </button>
                  <button type="button" aria-current={view === "ide" ? "page" : undefined} onClick={() => go("ide")}>
                    <Icon name="code" /> IDE
                  </button>
                </nav>
                <div className="flx-mode-project">
                  <WorkspacePicker onOverview={() => go("overview")} />
                </div>
              </div>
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
          <div className="flx-topbar-right">
            {desktop && view === "ide" && workspace ? (
              workspace.embeddedEnabled ? (
                <button
                  type="button"
                  className="btn btn-primary btn-xs"
                  aria-pressed={true}
                  onClick={() => workspace.setEmbeddedEnabled(false)}
                >
                  Flux 审核界面
                </button>
              ) : (
                <>
                  <div className="flx-layout-group" role="group" aria-label="面板布局">
                    <button
                      type="button"
                      className="fx-iconbtn"
                      aria-label="切换侧边栏"
                      aria-pressed={workspace.ideLayout.leftOpen}
                      title={`切换左侧边栏 (${platform.modifier}B)`}
                      onClick={workspace.ideActions.toggleLeft}
                    >
                      <Icon name="panelleft" />
                    </button>
                    <button
                      type="button"
                      className="fx-iconbtn"
                      aria-label="切换底部面板"
                      aria-pressed={workspace.ideLayout.bottomOpen}
                      title={`切换底部面板 (${platform.modifier}J)`}
                      onClick={workspace.ideActions.toggleBottom}
                    >
                      <Icon name="panelbottom" />
                    </button>
                    <button
                      type="button"
                      className="fx-iconbtn"
                      aria-label="Flux AI 对话"
                      aria-pressed={workspace.ideLayout.agentOpen}
                      title="切换右侧 Flux AI 面板"
                      onClick={workspace.ideActions.toggleAgent}
                    >
                      <Icon name="panelright" />
                    </button>
                  </div>
                  <div className="flx-pop-anchor">
                    <button
                      ref={extMenuBtnRef}
                      type="button"
                      className={`flx-ext-trigger${extMenuOpen ? " is-open" : ""}`}
                      aria-label="外部开发工具"
                      aria-expanded={extMenuOpen}
                      title="同窗 IDE、独立窗口与 Agent 终端"
                      onClick={() => {
                        setAppMenuOpen(false);
                        setExtMenuOpen((prev) => !prev);
                      }}
                    >
                      <Icon name="external" />
                      <span>外部工具</span>
                      <Icon name="chevdown" />
                    </button>
                    {extMenuOpen ? (
                      <>
                        <button
                          type="button"
                          className="flx-pop-backdrop"
                          aria-label="关闭外部工具菜单"
                          onClick={() => setExtMenuOpen(false)}
                        />
                        <div className="flx-pop-menu flx-ext-menu" role="menu" aria-label="外部开发工具">
                          {workspace.embeddedAvailable ? (
                            <button
                              type="button"
                              role="menuitem"
                              onClick={() => {
                                setExtMenuOpen(false);
                                workspace.setEmbeddedEnabled(true);
                              }}
                            >
                              <Icon name="code" />
                              <span>
                                同窗 IDE
                                <small>在当前窗口内打开 Code-OSS</small>
                              </span>
                            </button>
                          ) : null}
                          {platform.desktop?.openNativeIde ? (
                            <button
                              type="button"
                              role="menuitem"
                              disabled={nativeBusy}
                              onClick={async () => {
                                if (!platform.desktop?.openNativeIde || nativeBusy) return;
                                setExtMenuOpen(false);
                                setNativeBusy(true);
                                try {
                                  await platform.desktop.openNativeIde({
                                    projectId: workspace.projectId ?? undefined,
                                    taskId: workspace.taskId ?? undefined,
                                  });
                                } catch (error) {
                                  const message = error instanceof Error
                                    ? error.message.replace(/^Error invoking remote method .*?: Error: /, "")
                                    : "无法打开 Flux IDE";
                                  toast(message, "error");
                                } finally {
                                  setNativeBusy(false);
                                }
                              }}
                            >
                              <Icon name="external" />
                              <span>
                                打开 Flux IDE
                                <small>在独立 Code-OSS 窗口打开</small>
                              </span>
                            </button>
                          ) : null}
                          <button
                            type="button"
                            role="menuitem"
                            onClick={() => {
                              setExtMenuOpen(false);
                              openTerminalWindow();
                            }}
                          >
                            <Icon name="terminal" />
                            <span>
                              Agent 终端
                              <small>实时观察与接管 AI 命令</small>
                            </span>
                          </button>
                        </div>
                      </>
                    ) : null}
                  </div>
                </>
              )
            ) : (
              <button
                className="fx-iconbtn"
                aria-label="打开 Agent 终端"
                title="Agent 终端"
                onClick={openTerminalWindow}
              >
                <Icon name="terminal" />
              </button>
            )}
            {desktopMode ? (
              <button
                type="button"
                className="fx-iconbtn"
                aria-label="设置"
                title="设置"
                onClick={() => go("settings")}
              >
                <Icon name="settings" />
              </button>
            ) : null}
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
          </div>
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
        {prefs.statusbar && !(desktopMode && view === "ide") ? (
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
