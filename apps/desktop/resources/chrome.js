(() => {
  const bridge = window.fluxDesktop;
  if (!bridge || bridge.platform === "darwin" || customElements.get("flux-window-bar")) return;
  const menus = [["file", "文件", "f"], ["edit", "编辑", "e"], ["view", "视图", "v"], ["help", "帮助", "h"]];
  class FluxWindowBar extends HTMLElement {
    connectedCallback() {
      this.bridge = window.fluxDesktop;
      this.innerHTML = `<div class="flux-chrome-inner"><div class="flux-chrome-brand" aria-label="Flux"><img src="/brand/flux-mark.svg" alt="" draggable="false"><span>flux</span></div><div data-flux-chrome-modes></div><nav class="flux-chrome-menus" role="menubar" aria-label="应用菜单">${menus.map(([id, label, key], index) => `<button type="button" class="flux-chrome-menu" role="menuitem" data-menu="${id}" aria-label="${label} (Alt+${key.toUpperCase()})" aria-haspopup="menu" aria-expanded="false" tabindex="${index === 0 ? 0 : -1}">${label}</button>`).join("")}</nav><span class="flux-chrome-title"></span><div data-flux-chrome-tools></div><span class="flux-chrome-error" role="status"></span></div>`;
      document.documentElement.classList.add("flux-has-chrome");
      window.dispatchEvent(new Event("flux:chrome-ready"));
      this.abort = new AbortController();
      const options = { signal: this.abort.signal };
      // Electron can update its overlay rectangle before CSS env() is invalidated.
      // Mirror the native CSS-pixel geometry instead of keeping a stale 40px inset.
      const overlay = navigator.windowControlsOverlay;
      const geometry = () => {
        const rect = overlay?.getTitlebarAreaRect();
        if (!overlay?.visible || !rect || rect.height <= 0) return;
        const style = document.documentElement.style;
        style.setProperty("--flux-chrome-height", `${rect.height}px`);
        style.setProperty("--flux-chrome-width", `${rect.width}px`);
        style.setProperty("--flux-chrome-x", `${rect.x}px`);
      };
      overlay?.addEventListener("geometrychange", geometry, options);
      window.addEventListener("resize", geometry, options);
      window.visualViewport?.addEventListener("resize", geometry, options);
      geometry();
      const buttons = [...this.querySelectorAll("button[data-menu]")];
      const updateButton = document.createElement("button");
      updateButton.type = "button";
      updateButton.className = "flux-chrome-update";
      updateButton.hidden = true;
      this.querySelector(".flux-chrome-menus").after(updateButton);
      const refreshUpdate = async () => {
        try {
          const update = await this.bridge.checkDesktopUpdate?.();
          if (options.signal.aborted) return;
          updateButton.hidden = !update;
          if (update) updateButton.textContent = `下载更新 ${update.version}`;
        } catch {
          // A failed check keeps the previous result and will retry on focus.
        }
      };
      updateButton.addEventListener("click", () => {
        void this.bridge.downloadDesktopUpdate?.().catch(() => {
          this.querySelector(".flux-chrome-error").textContent = "无法打开更新下载，请重试";
        });
      }, options);
      if (location.pathname !== "/_desktop/start" && new URLSearchParams(location.search).get("window") !== "terminal") {
        void refreshUpdate();
        window.addEventListener("focus", refreshUpdate, options);
        const timer = window.setInterval(refreshUpdate, 30 * 60_000);
        options.signal.addEventListener("abort", () => window.clearInterval(timer), { once: true });
      }
      const focus = (index) => {
        buttons.forEach((button, i) => { button.tabIndex = i === index ? 0 : -1; });
        buttons[index].focus();
      };
      this.addEventListener("click", (event) => {
        const button = event.target.closest("button[data-menu]");
        if (button) void this.openMenu(button);
      }, options);
      this.addEventListener("pointerdown", () => {
        if (!this.contains(document.activeElement)) this.previousFocus = document.activeElement;
      }, options);
      this.addEventListener("focusin", (event) => {
        if (!buttons.includes(event.target)) return;
        buttons.forEach((button) => { button.tabIndex = button === event.target ? 0 : -1; });
      }, options);
      this.addEventListener("keydown", (event) => {
        const index = buttons.indexOf(document.activeElement);
        if (index < 0) return;
        if (["ArrowRight", "ArrowLeft", "Home", "End"].includes(event.key)) {
          event.preventDefault();
          focus(event.key === "Home" ? 0 : event.key === "End" ? buttons.length - 1 : (index + (event.key === "ArrowRight" ? 1 : -1) + buttons.length) % buttons.length);
        } else if (["ArrowDown", "ArrowUp"].includes(event.key)) {
          event.preventDefault(); void this.openMenu(buttons[index]);
        } else if (event.key === "Escape") {
          event.preventDefault(); this.previousFocus?.focus();
        }
      }, options);
      window.addEventListener("keydown", (event) => {
        if (event.isComposing || event.ctrlKey || event.metaKey) return;
        const index = event.altKey ? menus.findIndex(([, , key]) => key === event.key.toLowerCase()) : -1;
        if (index >= 0 || event.key === "F10" && !event.shiftKey) {
          event.preventDefault();
          if (!this.contains(document.activeElement)) this.previousFocus = document.activeElement;
          focus(index < 0 ? 0 : index);
          if (index >= 0) void this.openMenu(buttons[index]);
        }
      }, options);
      window.addEventListener("focus", () => this.classList.remove("is-inactive"), options);
      window.addEventListener("blur", () => this.classList.add("is-inactive"), options);
      const title = () => { this.querySelector(".flux-chrome-title").textContent = document.title.replace(/\s*[·—-]\s*Flux$|^Flux\s*[·—-]\s*/gi, ""); };
      this.titleObserver = new MutationObserver(title);
      this.titleObserver.observe(document.querySelector("title") || document.head, { childList: true, characterData: true, subtree: true });
      title();
      const theme = () => { void this.bridge.setChromeTheme(document.documentElement.dataset.theme === "dark" ? "dark" : "light").catch(() => undefined); };
      this.themeObserver = new MutationObserver(theme);
      this.themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
      theme();
    }
    async openMenu(button) {
      if (this.busy) return;
      this.busy = true;
      const rect = button.getBoundingClientRect();
      button.setAttribute("aria-expanded", "true");
      this.querySelector(".flux-chrome-error").textContent = "";
      try { await this.bridge.showAppMenu(button.dataset.menu, { x: Math.round(rect.left), y: Math.round(rect.bottom + 3) }); }
      catch { this.querySelector(".flux-chrome-error").textContent = "菜单暂不可用，请重试"; }
      finally {
        this.busy = false;
        button.setAttribute("aria-expanded", "false");
        if (this.isConnected && document.hasFocus()) button.focus();
      }
    }
    disconnectedCallback() {
      this.abort?.abort(); this.titleObserver?.disconnect(); this.themeObserver?.disconnect();
      document.documentElement.classList.remove("flux-has-chrome");
      for (const name of ["height", "width", "x"]) document.documentElement.style.removeProperty(`--flux-chrome-${name}`);
    }
  }
  customElements.define("flux-window-bar", FluxWindowBar);
  document.body.prepend(document.createElement("flux-window-bar"));
})();
