/**
 * 设置 → 执行 Agent：本机 CLI 的完整管理面（R1 / R2）。
 *
 * - 本机状态（未安装 / 已安装未接入 / 已接入）与版本，可重新扫描；
 * - 接入 / 取消接入（取消接入只掉 Flux 登记，不卸载本机 CLI）；
 * - 安装 / 升级 / 卸载只在本机桌面端显示可执行按钮，Web 明确说明「请在桌面端安装」；
 *   安装过程日志实时展示，结束后重新扫描并按事实更新；
 * - 登录入口：ChatGPT / Codex 设备码、Claude Code setup-token，以及密钥与供应商深链。
 *
 * 内置 DSH 是 Flux 自带运行时，不在这里伪装成可安装的 CLI。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { ApiError, api, type SubscriptionProfile } from "../../api/client";
import type {
  AgentCapability,
  AgentCapabilityPatch,
  AgentLifecycleJob,
  Installation,
  RuntimeInventory,
  RuntimeInventoryItem,
} from "../../api/types";
import { platform } from "../../app/platform";
import { toast } from "../../app/toast";
import { Badge, Button, Card, Input, SectionTitle, Switch } from "../../shell/ui";
import { Modal } from "../../shell/Overlay";

type AgentName = "codex" | "opencode" | "claude-code";
type LoginKind = "codex" | "claude";

interface AgentMeta {
  name: AgentName;
  title: string;
  login?: LoginKind;
}

const AGENTS: AgentMeta[] = [
  { name: "codex", title: "Codex", login: "codex" },
  { name: "opencode", title: "OpenCode" },
  { name: "claude-code", title: "Claude Code", login: "claude" },
];

const STATUS_LABELS: Record<string, string> = {
  NOT_INSTALLED: "未安装",
  DISCOVERED: "已安装未接入",
  VERIFIED: "已安装未接入",
  CONNECTED: "已安装未接入",
  READY: "已接入",
};

function statusLabel(installation: Installation | null): string {
  if (!installation) return "未安装";
  return STATUS_LABELS[installation.status] ?? "已安装未接入";
}

function errorText(error: unknown): string {
  return error instanceof ApiError || error instanceof Error ? error.message : String(error);
}

interface AccountStatus {
  logged_in?: boolean;
  email?: string | null;
  plan?: string | null;
  created_at?: string | null;
  pending_login?: Record<string, unknown> | null;
}

function LoginDialog({ kind, onClose }: { kind: LoginKind; onClose: () => void }) {
  const title = kind === "codex" ? "登录 ChatGPT（Codex 订阅）" : "登录 Claude Code 订阅";
  const [profiles, setProfiles] = useState<SubscriptionProfile[]>([]);
  const [selected, select] = useState("");
  const [name, setName] = useState("");
  const [creating, setCreating] = useState(false);
  const [problem, setProblem] = useState("");
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    let active = true;
    api.subscriptionProfiles(kind)
      .then(rows => { if (active) setProfiles(rows); })
      .catch(err => { if (active) setProblem(errorText(err)); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [kind]);
  const add = async () => {
    if (!name.trim() || creating || loading) return;
    setCreating(true);
    setProblem("");
    try {
      const row = await api.createSubscriptionProfile(kind, name.trim());
      setProfiles(rows => [...rows, row]);
      select(row.id);
      setName("");
    } catch (err) {
      setProblem(errorText(err));
    } finally {
      setCreating(false);
    }
  };
  return (
    <Modal
      open
      title={title}
      onClose={onClose}
      footer={<Button onClick={onClose}>关闭</Button>}
    >
      <div className="fx-col fx-gap-3">
        <select aria-label="订阅账号" value={selected} disabled={creating}
          onChange={event => select(event.target.value)}>
          <option value="">默认账号</option>
          {profiles.map(row => <option key={row.id} value={row.id}>{row.name}</option>)}
        </select>
        <div style={{display: "flex", gap: 8}}>
          <Input aria-label="账号名称" placeholder="账号名称，例如工作账号" maxLength={128}
            value={name} onChange={event => setName(event.target.value)} />
          <Button disabled={!name.trim() || loading || creating} onClick={() => void add()}>添加账号</Button>
        </div>
        {problem && <div role="alert">{problem}</div>}
        <div className="fx-d">在这里管理登录。手机连接本机后，可在模型列表按账号选择，已有对话保持原来源。</div>
        <AccountLogin key={kind + selected} kind={kind} profile={selected || undefined} />
      </div>
    </Modal>
  );
}

function AccountLogin({kind, profile}: {kind: LoginKind; profile?: string}) {
  const [status, setStatus] = useState<AccountStatus | null>(null);
  const [session, setSession] = useState<Record<string, unknown> | null>(null);
  const [code, setCode] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);


  const refresh = useCallback(async () => {
    try {
      const data =
        kind === "codex" ? await api.getCodexAccount(profile) : await api.getClaudeAccount(profile);
      setStatus(data as AccountStatus);
      return data as AccountStatus;
    } catch (err) {
      setError(errorText(err));
      return null;
    }
  }, [kind, profile]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const start = async () => {
    setBusy(true);
    setError(null);
    try {
      const data =
        kind === "codex" ? await api.startCodexLogin(profile) : await api.startClaudeLogin(profile);
      setSession(data);
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const loginId = typeof session?.login_id === "string" ? session.login_id : "";
  const loginStatus = typeof session?.status === "string" ? session.status : "";
  useEffect(() => {
    if (busy || !loginId || loginStatus === "success" || loginStatus === "failed") return;
    let active = true;
    let polling = false;
    const timer = window.setInterval(async () => {
      if (polling) return;
      polling = true;
      try {
        const state = kind === "codex"
          ? await api.getCodexLogin(loginId, profile)
          : await api.getClaudeLogin(loginId, profile);
        if (!active) return;
        if (state.status === "success") {
          window.clearInterval(timer);
          const account = await refresh();
          if (active && account?.logged_in) {
            setSession(null);
            setCode("");
            toast(kind === "codex" ? "ChatGPT 账号已登录" : "Claude Code 订阅已登录");
          }
        } else {
          setSession(state);
        }
      } catch (err) {
        window.clearInterval(timer);
        if (active) setError(errorText(err));
      } finally {
        polling = false;
      }
    }, 1500);
    return () => {
      active = false;
      window.clearInterval(timer);
    };
  }, [busy, loginId, loginStatus, kind, profile, refresh]);

  const submitCode = async () => {
    if (!loginId || !code.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const data = await api.submitClaudeCode(loginId, code.trim(), profile);
      setSession(data.status === "success" ? null : data);
      setCode("");
      if (data.status === "success") await refresh();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const logout = async () => {
    setBusy(true);
    setError(null);
    try {
      if (kind === "codex") await api.logoutCodex(profile);
      else await api.logoutClaude(profile);
      setSession(null);
      setCode("");
      await refresh();
      toast("已退出登录");
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const url = typeof session?.url === "string" ? session.url : "";
  const deviceCode = typeof session?.code === "string" ? session.code : "";
  const pending = typeof session?.status === "string" ? session.status : "";

  return (
    <div className="fx-col fx-gap-3">
        {status?.logged_in ? (
          <div className="fx-info">
            <div className="fx-t">已登录</div>
            <div className="fx-d">
              {[status.email, status.plan].filter(Boolean).join(" · ") ||
                "订阅通道已可用"}
            </div>
          </div>
        ) : (
          <div className="fx-info">
            <div className="fx-t">未登录</div>
            <div className="fx-d">
              {kind === "codex"
                ? "使用官方设备码登录，授权后订阅额度可直接用于执行 Agent。"
                : "使用官方 setup-token 登录，授权码粘贴回这里即可。"}
            </div>
          </div>
        )}

        {!status?.logged_in ? (
          <div style={{ display: "flex", gap: 8 }}>
            <Button variant="primary" busy={busy} onClick={() => void start()}>
              {kind === "codex" ? "获取设备码" : "开始授权"}
            </Button>
          </div>
        ) : (
          <div style={{ display: "flex", gap: 8 }}>
            <Button variant="danger" busy={busy} onClick={() => void logout()}>
              退出登录
            </Button>
          </div>
        )}

        {url ? (
          <div className="fx-info">
            <div className="fx-t">在浏览器打开授权页</div>
            <div className="fx-d" style={{ wordBreak: "break-all" }}>
              <a href={url} target="_blank" rel="noreferrer">
                {url}
              </a>
            </div>
          </div>
        ) : null}
        {deviceCode ? (
          <div className="fx-info">
            <div className="fx-t">设备码</div>
            <div className="fx-d" style={{ fontFamily: "monospace" }}>
              {deviceCode}
            </div>
          </div>
        ) : null}
        {pending ? <div className="fx-d">登录状态：{pending}</div> : null}

        {kind === "claude" && loginId && !status?.logged_in ? (
          <div style={{ display: "flex", gap: 8, alignItems: "flex-end" }}>
            <Input
              aria-label="授权码"
              placeholder="粘贴授权页给出的 code#state"
              value={code}
              onChange={(event) => setCode(event.target.value)}
            />
            <Button busy={busy} onClick={() => void submitCode()}>
              提交授权码
            </Button>
          </div>
        ) : null}

        {error ? (
          <div role="alert" style={{ color: "var(--tn-danger)", fontSize: 12 }}>
            {error}
          </div>
        ) : null}
    </div>
  );
}

const CAPABILITY_FIELDS: {
  field: keyof AgentCapabilityPatch;
  label: string;
  desc: string;
}[] = [
  {
    field: "report_progress",
    label: "实时汇报进度",
    desc: "运行中持续给出额外进度；关闭时收敛中间进度汇报，时间线仍保留。",
  },
  {
    field: "pop_choices",
    label: "弹选择题",
    desc: "遇到可选方案时弹卡让你选；关闭后该 Agent 新会话按自动决策继续。",
  },
  {
    field: "builtin_browser",
    label: "操作内置浏览器",
    desc: "仅桌面端可用（Web 上需要电脑）：Agent 在独立的内置浏览器会话中阅读和操作页面；关闭后立即停止并拒绝后续浏览器操作。",
  },
  {
    field: "desktop_control",
    label: "操作桌面",
    desc: "仅桌面端可开；需用系统选择器分享一个窗口或一块屏幕，Agent 只能操作被分享范围。",
  },
  {
    field: "create_automations",
    label: "创建定时任务",
    desc: "允许该 Agent 把配置保存为自动化；关闭时 Agent 来源的创建会被拒绝。",
  },
];

function CapabilitySwitches({
  agent,
  capability,
  busy,
  isDesktop,
  active,
  onChange,
}: {
  agent: string;
  capability: AgentCapability | undefined;
  busy: boolean;
  isDesktop: boolean;
  active: boolean;
  onChange: (agent: string, field: keyof AgentCapabilityPatch, value: boolean) => void;
}) {
  return (
    <div
      style={{
        display: "grid",
        gap: 8,
        marginTop: 4,
        padding: "10px 12px",
        border: "1px solid var(--fx-line, #e5e5e0)",
        borderRadius: 10,
      }}
    >
      <div className="fx-d">附加能力（按该 Agent 独立保存，刷新后仍在）</div>
      {CAPABILITY_FIELDS.map((item) => {
        const on = Boolean(capability?.[item.field as keyof AgentCapability]);
        const desktopOnly = item.field === "desktop_control" && !isDesktop;
        return (
          <div key={item.field} style={{ display: "flex", gap: 10, alignItems: "center" }}>
            <div style={{ flex: 1 }}>
              <div className="fx-t">{item.label}</div>
              <div className="fx-d">
                {desktopOnly ? "仅桌面可用" : item.desc}
              </div>
            </div>
            <Switch
              label={`${agent} ${item.label}`}
              disabled={busy || desktopOnly}
              on={on}
              onChange={(value) => onChange(agent, item.field, value)}
            />
          </div>
        );
      })}
      {capability?.desktop_control ? (
        <div className="fx-d" role="note">
          {capability.desktop_control_available
            ? capability.desktop_control_reason ||
              "桌面控制已接通：控制前需要用系统选择器分享一个窗口或一块屏幕。"
            : capability.desktop_control_reason ||
              "需要电脑：桌面控制只在本机 Electron 桌面进程在线时可用。"}
        </div>
      ) : null}
      {active ? (
        <div className="fx-d" role="note">
          该 Agent 有正在进行的会话：打开开关将在下次对话生效；关闭「操作内置浏览器」或
          「操作桌面」会立即停止正在进行的操作。
        </div>
      ) : null}
    </div>
  );
}

const RUNTIME_STATE_LABELS: Record<string, string> = {
  ready: "运行时就绪",
  missing: "运行时缺失",
  disabled: "运行时已停用",
  broken: "运行时异常",
  unsupported: "运行时不支持",
  unknown: "运行时状态未知",
};

function RuntimeVersionRow({ item }: { item: RuntimeInventoryItem | undefined }) {
  if (!item) return null;
  const backend = { dsh: "内置 DSH", sdk: "官方 SDK", legacy_cli: "旧版 CLI", none: "无执行后端" }[item.execution_backend];
  const version = item.execution_backend === "sdk"
    ? `SDK ${item.sdk_version ?? "版本未知"}`
    : `CLI 诊断版本 ${item.cli_version ?? "未知"}`;
  return (
    <div className="fx-info" aria-label="运行时版本事实">
      <div className="fx-t">
        {backend} · {version}
      </div>
      <div className="fx-d">
        {item.catalog_state === "unconfigured" ? "版本目录未配置，无法判断是否最新。" : "版本目录已配置。"}
        {item.last_execution_at
          ? ` 最近执行 ${new Date(item.last_execution_at).toLocaleString()} · ${item.last_execution_version ?? "版本未知"}`
          : " 暂无版本可核对的历史执行。"}
        <br />检查时间 {new Date(item.checked_at).toLocaleString()}
      </div>
    </div>
  );
}

interface Props {
  /** 深链到设置里的「密钥库」页签 */
  onOpenKeyVault: () => void;
}

export function ExecAgentSettings({ onOpenKeyVault }: Props) {
  const isDesktop = platform.isDesktop;
  const [installations, setInstallations] = useState<Installation[]>([]);
  const [inventory, setInventory] = useState<RuntimeInventory | null>(null);
  const [inventoryUnsupported, setInventoryUnsupported] = useState(false);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [job, setJob] = useState<AgentLifecycleJob | null>(null);
  const [jobAgent, setJobAgent] = useState<AgentName | null>(null);
  const [login, setLogin] = useState<LoginKind | null>(null);
  const [confirmUninstall, setConfirmUninstall] = useState<AgentName | null>(null);
  const [capabilities, setCapabilities] = useState<Record<string, AgentCapability>>({});
  const [capabilityBusy, setCapabilityBusy] = useState<string | null>(null);
  const [activeRuntimes, setActiveRuntimes] = useState<Set<string>>(new Set());
  const pollRef = useRef<number | null>(null);

  const reload = useCallback(async (scan: boolean) => {
    setLoading(true);
    try {
      const [rows, currentInventory] = await Promise.all([
        scan ? api.scanInstallations() : api.listInstallations(),
        api.runtimeInventory().catch((error: unknown) => {
          if (error instanceof ApiError && error.status === 404) return null;
          throw error;
        }),
      ]);
      setInstallations(rows);
      setInventory(currentInventory);
      setInventoryUnsupported(currentInventory === null);
    } catch (error) {
      toast(errorText(error), "error");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void reload(true);
  }, [reload]);

  // R5：附加能力从后端读（刷新后仍在），并找出有进行中会话的 runtime。
  useEffect(() => {
    void (async () => {
      try {
        const rows = await api.listAgentCapabilities();
        setCapabilities(Object.fromEntries(rows.map((row) => [row.agent, row])));
      } catch (error) {
        toast(errorText(error), "error");
      }
      try {
        const [tasks, agents] = await Promise.all([
          api.listTasks({ status: "running", limit: 100 }),
          api.listAgents(),
        ]);
        const runtimeById = new Map(
          agents.map((agent) => [agent.id, agent.spec.runtime ?? "dsh"]),
        );
        const active = new Set<string>();
        for (const task of tasks) {
          active.add(task.agent_id ? runtimeById.get(task.agent_id) ?? "dsh" : "dsh");
        }
        setActiveRuntimes(active);
      } catch {
        // 会话探测失败不影响开关本身
      }
    })();
  }, []);

  const changeCapability = async (
    agent: string,
    field: keyof AgentCapabilityPatch,
    value: boolean,
  ) => {
    setCapabilityBusy(agent);
    try {
      const updated = await api.updateAgentCapability(agent, { [field]: value });
      setCapabilities((previous) => ({ ...previous, [agent]: updated }));
      if (field === "builtin_browser" || field === "desktop_control") {
        const label =
          CAPABILITY_FIELDS.find((item) => item.field === field)?.label ?? field;
        if (!value) {
          toast(`已关闭「${label}」：正在进行的操作已立即停止`);
        } else if (activeRuntimes.has(agent)) {
          toast(`已打开「${label}」：将在下次对话生效`);
        }
      }
    } catch (error) {
      toast(errorText(error), "error");
    } finally {
      setCapabilityBusy(null);
    }
  };

  const applyAll = async () => {
    const source = capabilities[AGENTS[0]?.name ?? "codex"];
    if (!source) return;
    setCapabilityBusy("all");
    try {
      const rows = await api.applyAllAgentCapabilities({
        report_progress: source.report_progress,
        pop_choices: source.pop_choices,
        builtin_browser: source.builtin_browser,
        desktop_control: source.desktop_control,
        create_automations: source.create_automations,
      });
      setCapabilities(Object.fromEntries(rows.map((row) => [row.agent, row])));
      toast("已应用到全部执行 Agent（仍按 Agent 逐行保存）");
    } catch (error) {
      toast(errorText(error), "error");
    } finally {
      setCapabilityBusy(null);
    }
  };

  // 安装任务轮询：日志实时展示；结束后按后端已重新扫描的事实刷新状态。
  useEffect(() => {
    if (!job || job.settled) return;
    pollRef.current = window.setInterval(async () => {
      try {
        const fresh = await api.getAgentLifecycleJob(job.job_id);
        setJob(fresh);
        if (fresh.settled) {
          if (pollRef.current) window.clearInterval(pollRef.current);
          pollRef.current = null;
          await reload(false);
          toast(
            fresh.status === "succeeded"
              ? fresh.action === "install"
                ? "安装完成，确认版本后可点「接入」"
                : `已通过官方安装器完成${
                    fresh.action === "upgrade" ? "升级" : "卸载"
                  }`
              : `操作失败：${fresh.error}`,
            fresh.status === "succeeded" ? "info" : "error",
          );
        }
      } catch (error) {
        toast(errorText(error), "error");
      }
    }, 600);
    return () => {
      if (pollRef.current) window.clearInterval(pollRef.current);
      pollRef.current = null;
    };
  }, [job?.job_id, job?.settled, reload]);

  const byName = useMemo(() => {
    const map = new Map<string, Installation>();
    installations.forEach((row) => map.set(row.name, row));
    return map;
  }, [installations]);

  const byRuntime = useMemo(() => {
    const map = new Map<string, RuntimeInventoryItem>();
    inventory?.items.forEach((item) => map.set(item.runtime_id, item));
    return map;
  }, [inventory]);

  const connect = async (name: AgentName) => {
    setBusy(name);
    try {
      await api.connectInstallation({ agent: name });
      await reload(false);
      toast(`已接入 ${name}`);
    } catch (error) {
      toast(errorText(error), "error");
    } finally {
      setBusy(null);
    }
  };

  const cancelConnect = async (name: AgentName) => {
    setBusy(name);
    try {
      await api.removeInstallation(name);
      await reload(false);
      toast("已取消接入（本机 CLI 仍在，不受影响）");
    } catch (error) {
      toast(errorText(error), "error");
    } finally {
      setBusy(null);
    }
  };

  const runLifecycle = async (name: AgentName, action: "install" | "upgrade" | "uninstall") => {
    setBusy(`${action}:${name}`);
    try {
      const started =
        action === "install"
          ? await api.installAgent(name)
          : action === "upgrade"
            ? await api.upgradeAgent(name)
            : await api.uninstallAgent(name);
      setJobAgent(name);
      setJob(started);
    } catch (error) {
      toast(errorText(error), "error");
    } finally {
      setBusy(null);
    }
  };

  return (
    <Card pad>
      <div className="fx-set-group-head">
        <SectionTitle>执行 Agent</SectionTitle>
        <div className="fx-section-sub">
          本机 CLI 的安装、接入与登录。安装 / 升级 / 卸载通过各 Agent 官方安装器执行，
          {isDesktop ? "当前是桌面端，可直接执行。" : "Web 端只能查看状态、扫描与接入；请在桌面端安装。"}
        </div>
      </div>

      <div style={{ display: "flex", gap: 8, margin: "12px 0", flexWrap: "wrap" }}>
        <Button variant="ghost" busy={loading} onClick={() => void reload(true)}>
          重新扫描
        </Button>
        <Button
          variant="ghost"
          busy={capabilityBusy === "all"}
          onClick={() => void applyAll()}
          disabled={!capabilities[AGENTS[0]?.name ?? "codex"]}
        >
          应用到全部
        </Button>
        <span className="fx-d" style={{ alignSelf: "center" }}>
          事实来自本机扫描，未安装的 Agent 不会显示为可用。
        </span>
      </div>

      <div className="fx-col fx-gap-3">
        {inventoryUnsupported ? (
          <div className="fx-info" role="note">
            当前节点尚未提供运行时版本管理，以下保留旧版 CLI 状态与安装操作。
          </div>
        ) : null}
        {AGENTS.map((meta) => {
          const row = byName.get(meta.name) ?? null;
          const runtime = byRuntime.get(meta.name);
          const status = row?.status ?? "NOT_INSTALLED";
          const installed = status !== "NOT_INSTALLED";
          const installationReady = status === "READY";
          const runtimeReady = runtime?.runtime_state === "ready";
          const usesLegacyCli = !runtime || runtime.execution_backend === "legacy_cli";
          const rowBusy = busy === meta.name;
          return (
            <div
              key={meta.name}
              className="card"
              style={{ padding: 16, display: "flex", flexDirection: "column", gap: 10 }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                <b style={{ fontSize: 14 }}>{meta.title}</b>
                <Badge tone={runtimeReady || (!runtime && installationReady) ? "green" : installed ? "orange" : "default"}>
                  {runtime ? RUNTIME_STATE_LABELS[runtime.runtime_state] ?? runtime.runtime_state : statusLabel(row)}
                </Badge>
                <span className="fx-d">
                  {row?.version
                    ? `${runtime?.execution_backend === "sdk" ? "CLI 诊断版本" : "CLI 版本"} ${row.version}`
                    : "CLI 版本未知"}
                  {row?.path ? ` · ${row.path}` : ""}
                </span>
              </div>

              <RuntimeVersionRow item={runtime} />

              <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                {installed && !installationReady ? (
                  <Button
                    variant="primary"
                    busy={rowBusy}
                    onClick={() => void connect(meta.name)}
                  >
                    接入
                  </Button>
                ) : null}
                {installationReady ? (
                  <Button
                    variant="ghost"
                    busy={rowBusy}
                    onClick={() => void cancelConnect(meta.name)}
                  >
                    取消接入
                  </Button>
                ) : null}

                {isDesktop ? (
                  <>
                    {!installed ? (
                      <Button
                        busy={busy === `install:${meta.name}`}
                        onClick={() => void runLifecycle(meta.name, "install")}
                      >
                        安装
                      </Button>
                    ) : (
                      <>
                        {usesLegacyCli ? (
                          <Button
                            busy={busy === `upgrade:${meta.name}`}
                            onClick={() => void runLifecycle(meta.name, "upgrade")}
                          >
                            升级 CLI
                          </Button>
                        ) : null}
                        <Button
                          variant="danger"
                          busy={busy === `uninstall:${meta.name}`}
                          onClick={() => setConfirmUninstall(meta.name)}
                        >
                          卸载
                        </Button>
                      </>
                    )}
                  </>
                ) : (
                  <span className="fx-d" role="note">
                    {installed ? "升级 / 卸载请在桌面端操作" : "请在桌面端安装"}
                  </span>
                )}
              </div>

              <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                {meta.login ? (
                  <Button variant="ghost" onClick={() => setLogin(meta.login ?? null)}>
                    {meta.login === "codex" ? "登录 ChatGPT 账号" : "登录 Claude 订阅"}
                  </Button>
                ) : null}
                <Button variant="ghost" onClick={onOpenKeyVault}>
                  密钥与供应商
                </Button>
              </div>

              <div className="fx-d">
                登录方式：官方订阅
                {meta.login === "codex"
                  ? "（ChatGPT 设备码）"
                  : meta.login === "claude"
                    ? "（Claude Code setup-token）"
                    : ""}
                ，或自定义接口 / 密钥库中的模型供应商。
              </div>

              <CapabilitySwitches
                agent={meta.name}
                capability={capabilities[meta.name]}
                busy={capabilityBusy === meta.name}
                isDesktop={isDesktop}
                active={activeRuntimes.has(meta.name)}
                onChange={(agent, field, value) =>
                  void changeCapability(agent, field, value)
                }
              />
            </div>
          );
        })}

        <div className="card" style={{ padding: 16 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <b style={{ fontSize: 14 }}>内置 DSH</b>
            <Badge tone="green">内置运行时</Badge>
          </div>
          <div className="fx-d" style={{ marginTop: 6 }}>
            内置运行时，无需安装；它不走本机官方安装器，也不能被卸载。
          </div>
          <CapabilitySwitches
            agent="dsh"
            capability={capabilities.dsh}
            busy={capabilityBusy === "dsh"}
            isDesktop={isDesktop}
            active={activeRuntimes.has("dsh")}
            onChange={(agent, field, value) => void changeCapability(agent, field, value)}
          />
        </div>
      </div>

      {confirmUninstall ? (
        <Modal
          open
          title={`卸载 ${confirmUninstall}`}
          onClose={() => setConfirmUninstall(null)}
          footer={
            <>
              <Button onClick={() => setConfirmUninstall(null)}>取消</Button>
              <Button
                variant="danger"
                onClick={() => {
                  const name = confirmUninstall;
                  setConfirmUninstall(null);
                  void runLifecycle(name, "uninstall");
                }}
              >
                确认卸载
              </Button>
            </>
          }
        >
          <p style={{ margin: 0, color: "var(--fx-text-2)", fontSize: 13 }}>
            将通过该 Agent 的官方方式卸载本机 CLI；卸载成功后会重新扫描并清除 Flux
            的接入登记。取消接入不等同于卸载。
          </p>
        </Modal>
      ) : null}

      {job ? (
        <Modal
          open
          title={`${jobAgent ?? job.agent} · ${
            job.action === "install" ? "安装" : job.action === "upgrade" ? "升级" : "卸载"
          }日志`}
          onClose={() => setJob(null)}
          footer={<Button onClick={() => setJob(null)}>关闭</Button>}
        >
          <div className="fx-d" style={{ marginBottom: 8 }}>
            命令：{job.command} · 来源：{job.source} · 状态：{job.status}
          </div>
          <pre
            role="log"
            style={{
              maxHeight: 280,
              overflow: "auto",
              background: "var(--fx-panel-2, #f6f6f4)",
              border: "1px solid var(--fx-line, #e5e5e0)",
              borderRadius: 8,
              padding: 10,
              fontSize: 12,
              whiteSpace: "pre-wrap",
            }}
          >
            {job.logs.join("\n") || "正在启动官方安装器…"}
          </pre>
          {job.status === "failed" ? (
            <div role="alert" style={{ color: "var(--tn-danger)", fontSize: 12 }}>
              {job.error}
            </div>
          ) : null}
        </Modal>
      ) : null}

      {login ? <LoginDialog kind={login} onClose={() => setLogin(null)} /> : null}
    </Card>
  );
}
