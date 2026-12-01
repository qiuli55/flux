import { BrandMark } from "../brand/BrandMark";

export function StartupScreen({ failure, onRetry, retrying = false }: {
  failure?: { message: string; logs: string[]; dataDir: string };
  onRetry?: () => void;
  retrying?: boolean;
}) {
  return (
    <main className={`flux-launch-screen${failure ? " is-failed" : ""}`}>
      <div className="flux-launch-brand" role={failure ? undefined : "status"} aria-label={failure ? undefined : "Flux"} aria-busy={failure ? undefined : true}>
        <div className="flux-launch-emblem"><span className="flux-launch-orbit" aria-hidden="true" /><BrandMark /></div>
        <span className="flux-launch-wordmark">flux<span>WORKSPACE</span></span>
        {!failure ? <span className="flux-launch-rhythm" aria-hidden="true"><i /><i /><i /></span> : null}
      </div>
      {failure ? <section className="flux-launch-failure" aria-label="启动恢复">
        <h1>暂时无法打开工作台</h1>
        <p role="alert">{failure.message}</p>
        <button type="button" disabled={retrying} onClick={onRetry}>{retrying ? "重试中…" : "再试一次"}</button>
        <details><summary>查看诊断信息</summary><pre>{failure.logs.join("\n") || failure.message}</pre>{failure.dataDir ? <p className="flux-launch-path">数据目录：{failure.dataDir}</p> : null}</details>
      </section> : null}
    </main>
  );
}
