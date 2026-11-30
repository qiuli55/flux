import { useEffect } from "react";

/** Boot and React pages use the same desktop-owned chrome, including terminal popups. */
export function DesktopChrome() {
  useEffect(() => {
    if (!window.fluxDesktop || window.fluxDesktop.platform === "darwin") return;
    if (document.getElementById("flux-chrome-script")) return;
    const style = document.createElement("link");
    style.rel = "stylesheet";
    style.href = "/_desktop/chrome.css";
    style.id = "flux-chrome-style";
    document.head.append(style);
    const script = document.createElement("script");
    script.src = "/_desktop/chrome.js";
    script.id = "flux-chrome-script";
    document.head.append(script);
    // Global window chrome outlives React's strict-mode effect cycle and route changes.
  }, []);
  return null;
}
