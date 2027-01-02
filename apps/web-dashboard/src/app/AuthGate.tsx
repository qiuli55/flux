import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { bootstrapAuth, buildLoginUrl, FLUX_AUTH_CHANGED, getAuth, loginWithPassword, type AuthBootstrap } from "../api/auth";
import { BrandMark } from "../brand/BrandMark";
import { StartupScreen } from "../desktop/StartupScreen";

const messageFrom = (reason: unknown) => reason instanceof Error ? reason.message : "登录暂时不可用，请重试";

export function AuthGate({ children }: { children: ReactNode }) {
  const [outcome, setOutcome] = useState<AuthBootstrap | null>(null);
  const [checking, setChecking] = useState(true);
  const [error, setError] = useState("");
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [visible, setVisible] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [opening, setOpening] = useState(false);
  const [browserWaiting, setBrowserWaiting] = useState(false);
  const alive = useRef(false);
  const submitLock = useRef(false);
  const browserLock = useRef(false);
  const desktop = window.fluxDesktop;

  useEffect(() => {
    alive.current = true;
    void bootstrapAuth().then((result) => { if (alive.current) setOutcome(result); })
      .catch((reason: unknown) => { if (alive.current) setError(messageFrom(reason)); })
      .finally(() => { if (alive.current) setChecking(false); });
    return () => { alive.current = false; };
  }, []);

  useEffect(() => {
    const sync = () => {
      if (!getAuth()) setOutcome("login-required");
      else if (outcome === "login-required") {
        void bootstrapAuth(true).then(setOutcome).catch((reason: unknown) => setError(messageFrom(reason)));
      }
    };
    const syncStorage = (event: StorageEvent) => { if (event.key === "flux.cloud.session") sync(); };
    window.addEventListener(FLUX_AUTH_CHANGED, sync);
    window.addEventListener("storage", syncStorage);
    return () => {
      window.removeEventListener(FLUX_AUTH_CHANGED, sync);
      window.removeEventListener("storage", syncStorage);
    };
  }, [outcome]);

  async function checkAgain() {
    if (checking) return;
    setChecking(true); setError("");
    try { const result = await bootstrapAuth(true); if (alive.current) setOutcome(result); }
    catch (reason) { if (alive.current) setError(messageFrom(reason)); }
    finally { if (alive.current) setChecking(false); }
  }
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (submitLock.current || opening || checking) return;
    submitLock.current = true; setSubmitting(true); setError("");
    try {
      await loginWithPassword(identifier, password);
      if (alive.current) { setPassword(""); setOutcome("authenticated"); }
    } catch (reason) { if (alive.current) setError(messageFrom(reason)); }
    finally { submitLock.current = false; if (alive.current) setSubmitting(false); }
  }
  async function openBrowser(provider?: "github" | "google") {
    if (!desktop || browserLock.current || submitLock.current) return;
    browserLock.current = true; setOpening(true); setError("");
    try { await desktop.beginLogin(provider); if (alive.current) setBrowserWaiting(true); }
    catch (reason) { if (alive.current) setError(messageFrom(reason)); }
    finally { browserLock.current = false; if (alive.current) setOpening(false); }
  }

  if (outcome === "authenticated" || outcome === "no-cloud") return <>{children}</>;
  if (checking && !outcome && !error) return <StartupScreen />;
  const busy = submitting || opening || checking;
  const browserUrl = buildLoginUrl(window.location.href);
  return (
    <main className="flux-desktop-login">
      <aside className="flux-login-aside">
        <div className="flux-login-wordmark"><BrandMark />flux<span>WORKSPACE</span></div>
        <div className="flux-login-intro">
          <div className="flux-login-composition" aria-hidden="true"><div className="flux-login-sheet"><i /><i /><i /><span>f</span></div><div className="flux-login-tile"><BrandMark /></div></div>
          <p className="flux-login-eyebrow">留一个空间，给好想法。</p>
          <h2>从思路，<br />到手中的作品。</h2>
          <p>任务、代码与协作，回到同一张工作台。</p>
        </div>
        <small>FLUX WORKSPACE <span>本地工作，保持专注</span></small>
      </aside>
      <section className="flux-login-panel" aria-labelledby="flux-login-title">
        <div className="flux-login-form">
          <header><p className="flux-login-eyebrow">你的工作，从这里继续</p><h1 id="flux-login-title">欢迎回来</h1><p>使用你的 Flux 账号登录工作台。</p></header>
          <form onSubmit={(event) => { void submit(event); }} aria-label="登录 Flux" aria-busy={submitting}>
            <div className="flux-login-field"><label htmlFor="flux-identifier">邮箱或用户名</label><input id="flux-identifier" name="username" autoComplete="username" autoCapitalize="none" spellCheck={false} autoFocus required minLength={3} maxLength={255} value={identifier} readOnly={busy} onChange={(event) => setIdentifier(event.target.value)} placeholder="输入邮箱或用户名" /></div>
            <div className="flux-login-field"><label htmlFor="flux-password">密码</label><div className="flux-login-password"><input id="flux-password" name="password" autoComplete="current-password" type={visible ? "text" : "password"} required maxLength={128} value={password} readOnly={busy} aria-describedby={error ? "flux-login-error" : undefined} aria-invalid={error ? true : undefined} onChange={(event) => setPassword(event.target.value)} placeholder="输入密码" /><button type="button" className="flux-login-reveal" aria-label={visible ? "隐藏密码" : "显示密码"} aria-controls="flux-password" aria-pressed={visible} onClick={() => setVisible(!visible)}>{visible ? "隐藏" : "显示"}</button></div></div>
            {error ? <div id="flux-login-error" className="flux-login-error" role="alert"><p>{error}</p><button type="button" onClick={() => { void checkAgain(); }} disabled={busy}>重新连接</button></div> : null}
            <button type="submit" className="flux-login-submit" disabled={busy}>{submitting ? <><span className="flux-login-spinner" aria-hidden="true" />登录中…</> : "登录"}<span aria-hidden="true">↗</span></button>
          </form>
          <div className="flux-login-divider"><span>或</span></div>
          {desktop ? <div className="flux-login-providers">
            <button type="button" className="flux-login-browser" disabled={busy} onClick={() => { void openBrowser("github"); }}>{opening ? "正在连接 GitHub…" : "使用 GitHub 登录"}<span aria-hidden="true">↗</span></button>
            <button type="button" className="flux-login-browser" disabled={busy} onClick={() => { void openBrowser("google"); }}>{opening ? "正在连接 Google…" : "使用 Google 登录"}<span aria-hidden="true">↗</span></button>
          </div> : <a className="flux-login-browser" href={browserUrl}>使用 Flux 账号登录<span aria-hidden="true">↗</span></a>}
          {browserWaiting ? <div className="flux-login-return" role="status"><p>授权页面已打开。完成后会自动返回 Flux 并保持登录。</p><button type="button" onClick={() => { void checkAgain(); }} disabled={busy}>我已完成登录</button></div> : null}
          <p className="flux-login-note">还没有账号，或忘记了密码？{desktop ? <button type="button" disabled={busy} onClick={() => { void openBrowser(); }}>注册或找回密码 ↗</button> : <a href={browserUrl}>注册或找回密码 ↗</a>}</p>
          <p className="flux-login-security">账号由 Flux 账号云验证，密码不会保存在本机。</p>
        </div>
      </section>
    </main>
  );
}
