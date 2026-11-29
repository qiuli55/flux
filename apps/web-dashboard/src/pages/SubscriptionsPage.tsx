/**
 * 订阅与账号（对齐 Android 同名页面）：ChatGPT、Claude Code、Gemini。
 *
 * - ChatGPT / Claude Code 接现有 /codex-account、/claude-account；
 * - Gemini 企业登录走 /gemini 的 Google Cloud OAuth（授权页新标签打开，回跳后轮询）；
 * - 个人 Gemini 不做 OAuth：引导去 Google AI Studio 申请 API Key，存进密钥库。
 *
 * 页面只展示账号 / 项目等展示字段，后端从不把任何 token 下发到浏览器。
 */
import { useCallback, useEffect, useState } from "react";

import { ApiError } from "../api/client";
import {
  subscriptionsApi,
  type ClaudeAccountStatus,
  type ClaudeLoginSession,
  type CodexAccountStatus,
  type CodexLoginSession,
  type GeminiAccountStatus,
  type GeminiLoginSession,
} from "../api/subscriptions";
import { queueKeyVaultProvider } from "../app/keyVaultIntent";
import { Badge, Button, Card, Input, PageHead, SectionTitle } from "../shell/ui";

function reason(err: unknown): string {
  return err instanceof ApiError ? err.message : err instanceof Error ? err.message : "操作失败";
}

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function openExternal(url: string): void {
  if (!url) return;
  window.open(url, "_blank", "noopener,noreferrer");
}

export function SubscriptionsPage({ navigate }: { navigate: (view: "settings") => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const [codex, setCodex] = useState<CodexAccountStatus | null>(null);
  const [codexLogin, setCodexLogin] = useState<CodexLoginSession | null>(null);
  const [claude, setClaude] = useState<ClaudeAccountStatus | null>(null);
  const [claudeLogin, setClaudeLogin] = useState<ClaudeLoginSession | null>(null);
  const [claudeCode, setClaudeCode] = useState("");
  const [gemini, setGemini] = useState<GeminiAccountStatus | null>(null);
  const [geminiLogin, setGeminiLogin] = useState<GeminiLoginSession | null>(null);
  const [projectId, setProjectId] = useState("");
  const [location, setLocation] = useState("global");

  const applyGemini = useCallback((status: GeminiAccountStatus) => {
    setGemini(status);
    setProjectId(status.project_id ?? "");
    setLocation(status.location || status.default_location || "global");
  }, []);

  const refresh = useCallback(async () => {
    setBusy(true);
    const results = await Promise.allSettled([
      subscriptionsApi.codexStatus(),
      subscriptionsApi.claudeStatus(),
      subscriptionsApi.geminiStatus(),
    ]);
    const errors: string[] = [];
    const [codexResult, claudeResult, geminiResult] = results;
    if (codexResult.status === "fulfilled") setCodex(codexResult.value);
    else errors.push(`ChatGPT：${reason(codexResult.reason)}`);
    if (claudeResult.status === "fulfilled") setClaude(claudeResult.value);
    else errors.push(`Claude Code：${reason(claudeResult.reason)}`);
    if (geminiResult.status === "fulfilled") applyGemini(geminiResult.value);
    else errors.push(`Gemini：${reason(geminiResult.reason)}`);
    setError(errors.join("；"));
    setBusy(false);
  }, [applyGemini]);

  useEffect(() => { void refresh(); }, [refresh]);

  // --- ChatGPT ---

  const pollCodex = useCallback(async (loginId: string) => {
    for (let i = 0; i < 450; i += 1) {
      await sleep(2000);
      try {
        const session = await subscriptionsApi.codexLoginState(loginId);
        setCodexLogin(session);
        if (session.status === "success") {
          setCodex(await subscriptionsApi.codexStatus());
          return;
        }
        if (session.status !== "pending" && session.status !== "starting") return;
      } catch {
        // 瞬时网络错误忽略，下个周期再试。
      }
    }
  }, []);

  const startCodex = async () => {
    setBusy(true);
    setError("");
    try {
      const session = await subscriptionsApi.startCodexLogin();
      setCodexLogin(session);
      openExternal(session.url);
      void pollCodex(session.login_id);
    } catch (err) {
      setError(`ChatGPT 登录失败：${reason(err)}`);
    } finally {
      setBusy(false);
    }
  };

  const logoutCodex = async () => {
    try {
      await subscriptionsApi.logoutCodex();
      setCodex(await subscriptionsApi.codexStatus());
      setCodexLogin(null);
    } catch (err) {
      setError(`退出 ChatGPT 失败：${reason(err)}`);
    }
  };

  // --- Claude Code ---

  const pollClaude = useCallback(async (loginId: string) => {
    for (let i = 0; i < 450; i += 1) {
      await sleep(2000);
      try {
        const session = await subscriptionsApi.claudeLoginState(loginId);
        setClaudeLogin(session);
        if (session.status === "success") {
          setClaude(await subscriptionsApi.claudeStatus());
          return;
        }
        if (session.status !== "pending" && session.status !== "starting") return;
      } catch {
        // 忽略瞬时错误。
      }
    }
  }, []);

  const startClaude = async () => {
    setBusy(true);
    setError("");
    try {
      const session = await subscriptionsApi.startClaudeLogin();
      setClaudeLogin(session);
      openExternal(session.url);
      void pollClaude(session.login_id);
    } catch (err) {
      setError(`Claude Code 登录失败：${reason(err)}`);
    } finally {
      setBusy(false);
    }
  };

  const submitClaudeCode = async () => {
    if (!claudeLogin) return;
    if (!claudeCode.trim()) {
      setError("请先粘贴授权页给出的授权码");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const session = await subscriptionsApi.submitClaudeCode(claudeLogin.login_id, claudeCode.trim());
      setClaudeLogin(session);
      setClaudeCode("");
      if (session.status === "success") setClaude(await subscriptionsApi.claudeStatus());
      else void pollClaude(session.login_id);
    } catch (err) {
      setError(`提交授权码失败：${reason(err)}`);
    } finally {
      setBusy(false);
    }
  };

  const logoutClaude = async () => {
    try {
      await subscriptionsApi.logoutClaude();
      setClaude(await subscriptionsApi.claudeStatus());
      setClaudeLogin(null);
    } catch (err) {
      setError(`退出 Claude Code 失败：${reason(err)}`);
    }
  };

  // --- Gemini ---

  const pollGemini = useCallback(async (loginId: string) => {
    for (let i = 0; i < 300; i += 1) {
      await sleep(2000);
      try {
        const session = await subscriptionsApi.geminiLoginState(loginId);
        setGeminiLogin(session);
        if (session.status === "success" || session.status === "failed") {
          applyGemini(await subscriptionsApi.geminiStatus());
          return;
        }
      } catch {
        // 忽略瞬时错误。
      }
    }
  }, [applyGemini]);

  const startGemini = async () => {
    setBusy(true);
    setError("");
    try {
      const session = await subscriptionsApi.startGeminiLogin();
      setGeminiLogin(session);
      openExternal(session.authorize_url);
      void pollGemini(session.login_id);
    } catch (err) {
      setError(`企业 Google Cloud 登录失败：${reason(err)}`);
    } finally {
      setBusy(false);
    }
  };

  const saveProject = async () => {
    if (!projectId.trim()) {
      setError("请填写 Google Cloud 项目 ID");
      return;
    }
    setBusy(true);
    setError("");
    try {
      applyGemini(await subscriptionsApi.saveGeminiProject(projectId, location));
    } catch (err) {
      setError(`保存项目失败：${reason(err)}`);
    } finally {
      setBusy(false);
    }
  };

  const logoutGemini = async () => {
    try {
      const result = await subscriptionsApi.logoutGemini();
      applyGemini(result.status);
      setGeminiLogin(null);
    } catch (err) {
      setError(`退出 Gemini 企业账号失败：${reason(err)}`);
    }
  };

  const openKeyVault = () => {
    queueKeyVaultProvider("gemini");
    navigate("settings");
  };

  return (
    <>
      <PageHead
        title="订阅与账号"
        desc="在任一端登录后，电脑上的 Agent 用这份订阅跑任务；登录态保存在 Flux 隔离目录，界面与日志都不展示令牌。"
      >
        <Button icon="refresh" busy={busy} onClick={() => void refresh()}>刷新</Button>
      </PageHead>

      {error ? <div className="ag-error" style={{ marginBottom: 16 }}>{error}</div> : null}

      <div className="fx-col fx-gap-4" style={{ maxWidth: 880 }}>
        {/* ---------------- ChatGPT ---------------- */}
        <Card pad>
          <div className="fx-between" style={{ marginBottom: 10 }}>
            <div>
              <SectionTitle>ChatGPT 账号</SectionTitle>
              <div className="fx-section-sub">
                {codex?.logged_in
                  ? codex.email || "已连接 · 电脑上的 Codex 会使用这份订阅"
                  : "未连接 · 登录后使用 ChatGPT 订阅额度"}
              </div>
            </div>
            {codex?.logged_in ? <Badge tone="green" dot>已连接</Badge> : <Badge>未连接</Badge>}
          </div>
          <div className="fx-row fx-gap-2">
            {codex?.logged_in ? (
              <Button variant="danger" icon="close" onClick={() => void logoutCodex()}>退出 ChatGPT</Button>
            ) : (
              <Button variant="primary" icon="plug" busy={busy} onClick={() => void startCodex()}>
                登录 ChatGPT
              </Button>
            )}
            {codexLogin?.url ? (
              <Button icon="globe" onClick={() => openExternal(codexLogin.url)}>打开授权页</Button>
            ) : null}
          </div>
          {codexLogin ? (
            <div style={{ marginTop: 10 }}>
              {codexLogin.code ? (
                <div className="mono" style={{ fontSize: 20, fontWeight: 600 }}>{codexLogin.code}</div>
              ) : null}
              <div className="fx-section-sub">
                {codexLogin.message || "授权完成后这里会自动更新，无需手动刷新。"}
              </div>
            </div>
          ) : null}
        </Card>

        {/* ---------------- Claude Code ---------------- */}
        <Card pad>
          <div className="fx-between" style={{ marginBottom: 10 }}>
            <div>
              <SectionTitle>Claude Code</SectionTitle>
              <div className="fx-section-sub">
                {claude?.logged_in
                  ? "已连接 · 电脑上的 Claude Code 会使用这份订阅"
                  : claudeLogin?.status === "pending"
                    ? "等待浏览器授权…"
                    : "未连接 · 登录后使用 Claude 订阅额度"}
              </div>
            </div>
            {claude?.logged_in ? <Badge tone="green" dot>已连接</Badge> : <Badge>未连接</Badge>}
          </div>
          <div className="fx-row fx-gap-2">
            {claude?.logged_in ? (
              <Button variant="danger" icon="close" onClick={() => void logoutClaude()}>退出 Claude Code</Button>
            ) : (
              <Button variant="primary" icon="plug" busy={busy} onClick={() => void startClaude()}>
                登录 Claude Code
              </Button>
            )}
            {claudeLogin?.url ? (
              <Button icon="globe" onClick={() => openExternal(claudeLogin.url)}>打开授权页</Button>
            ) : null}
          </div>
          {claudeLogin && !claude?.logged_in ? (
            <div style={{ marginTop: 10 }}>
              {claudeLogin.message ? <div className="fx-section-sub">{claudeLogin.message}</div> : null}
              {claudeLogin.needs_code && claudeLogin.status !== "failed" ? (
                <div className="fx-row fx-gap-2" style={{ marginTop: 8 }}>
                  <Input
                    placeholder="粘贴授权码（形如 code#state）"
                    value={claudeCode}
                    onChange={(event) => setClaudeCode(event.target.value)}
                  />
                  <Button busy={busy} onClick={() => void submitClaudeCode()}>提交授权码</Button>
                </div>
              ) : null}
            </div>
          ) : null}
        </Card>

        {/* ---------------- Gemini ---------------- */}
        <Card pad>
          <div className="fx-between" style={{ marginBottom: 10 }}>
            <div>
              <div className="fx-row fx-gap-2">
                <SectionTitle>Gemini</SectionTitle>
                <Badge>{gemini?.status === "connected" ? "已连接" : gemini?.status === "needs_project" ? "待填写项目" : gemini?.status === "unavailable" ? "企业登录未配置" : "未连接"}</Badge>
                {gemini?.has_api_key ? <Badge tone="blue">已存 API Key</Badge> : null}
              </div>
              <div className="fx-section-sub">
                {gemini?.message || "个人用户请使用 Google AI Studio API Key；企业用户登录 Google Cloud 账号。"}
              </div>
            </div>
          </div>

          <div style={{ background: "var(--fx-panel-3, rgba(255,255,255,.04))", padding: 12, borderRadius: 6, marginBottom: 12 }}>
            <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 4 }}>
              个人用户：Google AI Studio API Key
            </div>
            <div className="fx-section-sub">
              {gemini?.personal_path?.message
                || "个人 Google AI Free / Pro / Ultra 与 Antigravity 订阅不能在这里登录；请使用 Google AI Studio API Key（保存到密钥库）。"}
            </div>
            <div className="fx-row fx-gap-2" style={{ marginTop: 8 }}>
              <Button icon="globe" onClick={() => openExternal(gemini?.personal_path?.docs_url || "https://aistudio.google.com/apikey")}>
                打开 Google AI Studio
              </Button>
              <Button icon="key" onClick={openKeyVault}>打开密钥库保存 API Key</Button>
            </div>
            <div className="fx-dim" style={{ fontSize: 11, marginTop: 6 }}>
              {gemini?.quota?.message || "尚未接入官方额度接口，不显示任何估算数字。"}
            </div>
          </div>

          <div className="fx-row fx-gap-2">
            {gemini?.logged_in ? (
              <Button variant="danger" icon="close" onClick={() => void logoutGemini()}>退出 Gemini 企业账号</Button>
            ) : (
              <Button variant="primary" icon="plug" busy={busy} onClick={() => void startGemini()}>
                登录企业 Google Cloud 账号
              </Button>
            )}
            {geminiLogin?.authorize_url ? (
              <Button icon="globe" onClick={() => openExternal(geminiLogin.authorize_url)}>重新打开授权页</Button>
            ) : null}
          </div>
          {geminiLogin && !gemini?.logged_in ? (
            <div className="fx-section-sub" style={{ marginTop: 8 }}>
              {geminiLogin.message || "请在浏览器完成企业 Google Cloud 授权，回跳后这里会自动更新。"}
            </div>
          ) : null}

          {gemini?.status === "needs_project" ? (
            <div style={{ marginTop: 12 }}>
              <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 6 }}>
                填写 Google Cloud 项目（企业通道就绪所必需）
              </div>
              <div className="fx-row fx-gap-2">
                <Input
                  placeholder="项目 ID，例如 my-gemini-project"
                  value={projectId}
                  onChange={(event) => setProjectId(event.target.value)}
                />
                <Input
                  placeholder="location，例如 global / us-central1"
                  value={location}
                  onChange={(event) => setLocation(event.target.value)}
                />
                <Button variant="primary" busy={busy} onClick={() => void saveProject()}>保存</Button>
              </div>
            </div>
          ) : null}
        </Card>
      </div>
    </>
  );
}
