/**
 * 设置页：界面偏好（即时生效、本地持久化）+ 工作区事实（只读）+ 关于。
 * 偏好经 src/shell/prefs.ts 读写，改动会同步到外壳（侧栏宽度、状态栏、减少动效）。
 */
import { useEffect, useState, type ReactNode } from "react";

import { API_BASE, api, ApiError } from "../api/client";
import type { ChatSendPreferences } from "../api/types";
import { toast } from "../app/toast";
import { ExecAgentSettings } from "../components/agent/ExecAgentSettings";
import { KeyVaultPanel } from "../components/KeyVaultPanel";
import { PERMISSION_MODE_OPTIONS } from "../components/permission/PermissionModeSelect";
import { Icon } from "../shell/Icon";
import { resetPrefs, setPref, usePrefs } from "../shell/prefs";
import { useSection } from "../app/router";
import {
  Button,
  Card,
  PageHead,
  SectionTitle,
  Switch,
  Segmented,
} from "../shell/ui";
import { Modal } from "../shell/Overlay";

type Tab = "account" | "appearance" | "agent" | "workspace" | "keys" | "about";

const TABS: { id: Tab; label: string; icon: string }[] = [
  { id: "account", label: "账号", icon: "user" },
  { id: "appearance", label: "外观", icon: "eye" },
  { id: "agent", label: "执行 Agent", icon: "cpu" },
  { id: "workspace", label: "工作区", icon: "folder" },
  { id: "keys", label: "密钥库", icon: "key" },
  { id: "about", label: "关于", icon: "book" },
];

function Row({
  title,
  desc,
  children,
}: {
  title: string;
  desc: string;
  children: ReactNode;
}) {
  return (
    <div className="fx-set-row">
      <div className="fx-info">
        <div className="fx-t">{title}</div>
        <div className="fx-d">{desc}</div>
      </div>
      <div className="fx-ctl">{children}</div>
    </div>
  );
}

function Kv({ k, v }: { k: string; v: string }) {
  return (
    <>
      <span className="fx-k">{k}</span>
      <span className="fx-v fx-ellipsis" title={v}>
        {v}
      </span>
    </>
  );
}

function ChatSendSettings() {
  const [preferences, setPreferences] = useState<ChatSendPreferences | null>(null);
  const [status, setStatus] = useState("正在读取账号设置…");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let current = true;
    void api.chatSendPreferences().then((value) => {
      if (!current) return;
      setPreferences(value);
      setStatus("");
    }).catch(() => { if (current) setStatus("暂时无法读取账号发送设置"); });
    return () => { current = false; };
  }, []);

  return <Card pad>
    <Row title="执行中发送消息" desc="排队会依次发送。插队会等待当前执行到达可交接的时点。">
      <select aria-label="执行中发送消息" value={preferences?.send_while_running ?? ""}
        disabled={!preferences || saving}
        onChange={(event) => {
          if (!preferences) return;
          const mode = event.target.value as ChatSendPreferences["send_while_running"];
          setSaving(true);
          void api.setChatSendPreferences({ ...preferences, send_while_running: mode })
            .then((value) => { setPreferences(value); setStatus(""); })
            .catch(() => setStatus("设置未同步，请刷新后再试"))
            .finally(() => setSaving(false));
        }}>
        <option value="" disabled>选择发送方式</option>
        <option value="queue">排队</option>
        <option value="interrupt">插队</option>
      </select>
      {status ? <span role="status">{status}</span> : null}
    </Row>
  </Card>;
}

export function SettingsPage() {
  const [tab, setTab] = useSection<Tab>(
    ["appearance", "account", "agent", "workspace", "keys", "about"],
    "appearance",
  );
  const [root, setRoot] = useState<string>("—");
  const [confirmReset, setConfirmReset] = useState(false);
  const prefs = usePrefs();

  useEffect(() => {
    void (async () => {
      try {
        const data = await api.getWorkspaceRoot();
        setRoot(data.root);
      } catch (e) {
        if (e instanceof ApiError) setRoot(`获取失败：${e.message}`);
      }
    })();
  }, []);

  return (
    <>
      <PageHead
        title="设置"
        desc="界面偏好即时生效并保存在本机；工作区信息来自后端，只读。"
      />

      <div className="fx-settings-wrap">
        <div className="fx-set-nav">
          {TABS.map((t) => (
            <button
              key={t.id}
              aria-current={t.id === tab ? "page" : undefined}
              className={t.id === tab ? "fx-active" : ""}
              onClick={() => setTab(t.id)}
            >
              <Icon name={t.icon} className="fx-icon-sm" />
              {t.label}
            </button>
          ))}
        </div>

        <div className="fx-col fx-gap-4">
          {tab === "account" ? <ChatSendSettings /> : null}
          {tab === "appearance" ? (
            <Card pad>
              <div className="fx-set-group-head">
                <SectionTitle>外观</SectionTitle>
                <div className="fx-section-sub">
                  这些选项会立即作用到当前界面。
                </div>
              </div>
              <Row title="界面主题" desc="工作区、编辑器和终端同步切换。">
                <Segmented
                  value={prefs.theme}
                  options={[
                    { value: "light", label: "浅色" },
                    { value: "dark", label: "深色" },
                  ]}
                  onChange={(v) => setPref("theme", v)}
                />
              </Row>
              <Row title="展开侧栏" desc="显示导航项文字；关闭则只显示图标。">
                <Switch
                  label="展开侧栏"
                  on={prefs.wide}
                  onChange={(v) => setPref("wide", v)}
                />
              </Row>
              <Row
                title="显示底部状态栏"
                desc="展示后端健康、引擎模型与工作区路径。"
              >
                <Switch
                  label="显示底部状态栏"
                  on={prefs.statusbar}
                  onChange={(v) => setPref("statusbar", v)}
                />
              </Row>
              <Row
                title="减少动效"
                desc="关闭淡入、脉冲等动画，适合弱设备或晕动敏感。"
              >
                <Switch
                  label="减少动效"
                  on={prefs.reduceMotion}
                  onChange={(v) => setPref("reduceMotion", v)}
                />
              </Row>
            </Card>
          ) : null}

          {tab === "agent" ? (
            <>
              <ExecAgentSettings onOpenKeyVault={() => setTab("keys")} />
              <Card pad>
                <div className="fx-set-group-head">
                  <SectionTitle>默认权限模式</SectionTitle>
                  <div className="fx-section-sub">
                    新建对话和任务时会采用；单次对话可在输入栏旁临时调整。
                  </div>
                </div>
                <Row
                  title="默认权限模式"
                  desc="新建对话 / 任务时采用；单次对话可在输入栏旁临时覆盖。"
                >
                  <Segmented
                    value={prefs.permissionMode}
                    options={PERMISSION_MODE_OPTIONS}
                    onChange={(value) => setPref("permissionMode", value)}
                  />
                </Row>
                <p className="fx-d" style={{ marginTop: 10 }}>
                  Plan · 只读不会执行 shell 或改代码；免审核会放行全部审批，请只在明确离开设备时使用。
                </p>
              </Card>
            </>
          ) : null}

          {tab === "workspace" ? (
            <Card pad>
              <div className="fx-set-group-head">
                <SectionTitle>工作区</SectionTitle>
                <div className="fx-section-sub">
                  由后端环境变量决定，前端只读。
                </div>
              </div>
              <div className="fx-kv" style={{ marginTop: 12 }}>
                <Kv k="工作区根" v={root} />
                <Kv k="API 前缀" v={API_BASE} />
                <Kv k="认证方式" v="单一共享 Token（本地单用户）" />
              </div>
            </Card>
          ) : null}

          {tab === "keys" ? (
            <>
              <div className="fx-set-row" style={{ marginBottom: 12 }}>
                <div className="fx-info">
                  <div className="fx-t">执行 Agent</div>
                  <div className="fx-d">
                    密钥与模型供应商归属于执行 Agent；可从这里返回执行 Agent 卡片。
                  </div>
                </div>
                <div className="fx-ctl">
                  <Button variant="ghost" onClick={() => setTab("agent")}>
                    返回执行 Agent
                  </Button>
                </div>
              </div>
              <KeyVaultPanel />
            </>
          ) : null}

          {tab === "about" ? (
            <Card pad>
              <div className="fx-set-group-head">
                <SectionTitle>关于</SectionTitle>
                <div className="fx-section-sub">
                  Flux · 从任务到代码审查的研发工作空间。
                </div>
              </div>
              <div
                className="fx-kv"
                style={{ marginTop: 12, marginBottom: 16 }}
              >
                <Kv k="界面" v="Flux Workspace" />
                <Kv k="前端" v="React + TypeScript + Vite / Electron" />
                <Kv
                  k="默认视图"
                  v="概览 / Solo 执行 / IDE 工作台 / 任务 / Skills / 系统诊断"
                />
              </div>
              <div className="fx-set-row">
                <div className="fx-info">
                  <div className="fx-t">重置本地界面偏好</div>
                  <div className="fx-d">
                    清除本机保存的主题、侧栏宽度、状态栏与动效设置，恢复默认。不影响任务和项目数据。
                  </div>
                </div>
                <div className="fx-ctl">
                  <Button
                    variant="danger"
                    icon="trash"
                    onClick={() => setConfirmReset(true)}
                  >
                    重置
                  </Button>
                </div>
              </div>
            </Card>
          ) : null}
        </div>
      </div>

      <Modal
        open={confirmReset}
        title="重置界面偏好"
        onClose={() => setConfirmReset(false)}
        footer={
          <>
            <Button onClick={() => setConfirmReset(false)}>取消</Button>
            <Button
              variant="danger"
              onClick={() => {
                resetPrefs();
                setConfirmReset(false);
                toast("已恢复默认界面设置");
              }}
            >
              确认重置
            </Button>
          </>
        }
      >
        <p style={{ margin: 0, color: "var(--fx-text-2)", fontSize: 13 }}>
          将清除本机保存的界面偏好设置（不影响任务、项目或任何后端数据）。
        </p>
      </Modal>
    </>
  );
}
