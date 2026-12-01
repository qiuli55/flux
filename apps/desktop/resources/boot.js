const bridge = window.fluxDesktop;
const message = document.getElementById("message");
const logs = document.getElementById("logs");
const retry = document.getElementById("retry");
const data = document.getElementById("data");
function render(state) {
  message.textContent = state.message;
  logs.textContent = state.logs.join("\n") || "正在等待服务输出…";
  data.textContent = `数据保存在 ${state.dataDir}`;
  retry.hidden = state.phase !== "failed";
  retry.disabled = state.phase === "starting";
  if (state.phase === "failed") document.getElementById("details").open = true;
}
if (bridge) {
  bridge.onStateChanged(render);
  bridge.getState().then(render);
  retry.addEventListener("click", async () => {
    retry.disabled = true;
    try { await bridge.restartBackend(); }
    catch (error) { message.textContent = String(error); retry.disabled = false; }
  });
} else {
  message.textContent = "桌面连接未建立，请从 Flux 应用打开工作台。";
}
