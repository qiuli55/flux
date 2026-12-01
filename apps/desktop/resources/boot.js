const bridge = window.fluxDesktop;
const message = document.getElementById("message");
const logs = document.getElementById("logs");
const retry = document.getElementById("retry");
const data = document.getElementById("data");
let receivedEvent = false;
function render(state) {
  const failed = state.phase === "failed" || state.phase === "stopped";
  document.querySelector("main").classList.toggle("is-failed", failed);
  document.getElementById("failure").hidden = !failed;
  document.getElementById("rhythm").hidden = failed;
  document.getElementById("brand").setAttribute("aria-busy", String(!failed));
  message.textContent = failed ? state.message : "";
  logs.textContent = failed ? state.logs.join("\n") || state.message : "";
  data.textContent = failed && state.dataDir ? `数据目录：${state.dataDir}` : "";
  retry.disabled = false;
  if (!failed) document.getElementById("details").open = false;
}
function fail(error) { render({ phase: "failed", message: error instanceof Error ? error.message : String(error), logs: [], dataDir: "" }); }
if (bridge) {
  const unsubscribe = bridge.onStateChanged((state) => { receivedEvent = true; render(state); });
  window.addEventListener("pagehide", unsubscribe, { once: true });
  bridge.getState().then((state) => { if (!receivedEvent) render(state); }).catch(fail);
  retry.addEventListener("click", async () => {
    if (retry.disabled) return;
    retry.disabled = true;
    try { await bridge.restartBackend(); }
    catch (error) { fail(error); }
  });
} else { fail(new Error("桌面连接未建立，请从 Flux 应用打开工作台。")); }
