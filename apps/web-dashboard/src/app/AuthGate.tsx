/**
 * 登录路由守卫：没登录就把浏览器送去账号云登录页。
 *
 * 闭环是「账号云签发一次性 code → 回跳带 code → 本机换令牌」；
 * 后端没配账号云时直接放行，本地开发不受影响（判定见 `api/auth.ts`）。
 */
import { useEffect, useState, type ReactNode } from "react";
import { bootstrapAuth, type AuthBootstrap } from "../api/auth";
import { BrandMark } from "../brand/BrandMark";

export function AuthGate({ children }: { children: ReactNode }) {
  const [outcome, setOutcome] = useState<AuthBootstrap | null>(null);
  const [error, setError] = useState("");
  const [opening, setOpening] = useState(false);

  useEffect(() => {
    let alive = true;
    void bootstrapAuth().then((result) => {
      if (alive) setOutcome(result);
    }).catch((reason: unknown) => {
      if (alive) setError(reason instanceof Error ? reason.message : String(reason));
    });
    return () => {
      alive = false;
    };
  }, []);

  if (outcome === "authenticated" || outcome === "no-cloud") return <>{children}</>;

  if (window.fluxDesktop && (outcome === "login-required" || error)) {
    return (
      <main className="flux-desktop-login">
        <aside className="flux-login-aside"><div className="flux-login-wordmark"><BrandMark />flux</div><h2>思路、任务与代码。<br />在一个空间里继续。</h2><small>FLUX WORKSPACE · 本地工作，保持专注</small></aside>
        <section className="flux-login-form" aria-label="登录 Flux">
        <h1>欢迎使用 Flux</h1>
        <p>登录你的 Flux 账号，继续在本机工作。登录将在系统浏览器完成，随后返回此工作台。</p>
        {error ? <p className="flux-login-error" role="alert">{error}</p> : null}
        <button disabled={opening} onClick={() => {
          setError("");
          setOpening(true);
          void window.fluxDesktop!.beginLogin()
            .catch((reason: unknown) => setError(reason instanceof Error ? reason.message : String(reason)))
            .finally(() => setOpening(false));
        }}>{opening ? "正在打开浏览器…" : "在浏览器中登录"}</button>
        <p className="flux-login-note">如果你已完成登录，请返回 Flux；未收到回跳时可以再次打开登录页。</p>
        </section>
      </main>
    );
  }

  // 浏览器模式保持现有登录跳转。
  if (error) return <main className="flx-load-state"><h1>暂时无法验证登录</h1><p role="alert">{error}</p><button className="fx-btn" onClick={() => window.location.reload()}>重新连接</button></main>;
  return (
    <div
      role="status"
      aria-live="polite"
      style={{
        display: "flex",
        minHeight: "calc(100dvh - var(--flux-chrome-height, 0px))",
        alignItems: "center",
        justifyContent: "center",
        opacity: 0.6,
      }}
    >
      正在检查登录状态…
    </div>
  );
}
