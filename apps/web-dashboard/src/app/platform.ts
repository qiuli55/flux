/** System integration stays outside page components. */
export const platform = {
  get desktop() {
    return window.fluxDesktop ?? null;
  },
  get isDesktop() {
    return Boolean(window.fluxDesktop?.isDesktop);
  },
  get modifier() {
    return /mac/i.test(navigator.platform) ? "⌘" : "Ctrl";
  },
  get label() {
    const os = window.fluxDesktop?.platform;
    return os === "win32"
      ? "Windows"
      : os === "linux"
        ? "Linux"
        : os === "darwin"
          ? "macOS"
          : "Web";
  },
};
