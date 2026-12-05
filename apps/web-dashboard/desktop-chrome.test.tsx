// @vitest-environment jsdom
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { StrictMode } from "react";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, expect, it, vi } from "vitest";
import { DesktopChrome } from "./src/desktop/DesktopChrome";
import { DesktopAccountFooter } from "./src/components/workspace/DesktopAccountFooter";
import { ToastHost } from "./src/app/toast";

const source = readFileSync(resolve(process.cwd(), "../desktop/resources/chrome.js"), "utf8");

function bridge(platform = "win32") {
  const native: NonNullable<Window["fluxDesktop"]> = {
    isDesktop: true, platform, showAppMenu: vi.fn().mockResolvedValue(undefined),
    setChromeTheme: vi.fn().mockResolvedValue(undefined), getState: vi.fn(), restartBackend: vi.fn(),
    beginLogin: vi.fn(), chooseWorkspaceRoot: vi.fn(), onWorkspaceChanged: vi.fn(), onStateChanged: vi.fn(),
  };
  window.fluxDesktop = native;
  return native;
}
function mountBar() {
  if (customElements.get("flux-window-bar")) document.body.prepend(document.createElement("flux-window-bar"));
  else window.eval(source);
  return document.querySelector("flux-window-bar")!;
}
function mountFooter() {
  const client = new QueryClient({ defaultOptions: { queries: { staleTime: Infinity } } });
  client.setQueryData(["desktop-cloud-session"], { authenticated: false });
  render(
    <QueryClientProvider client={client}>
      <DesktopAccountFooter taskId={null} navigate={vi.fn()} compact />
      <ToastHost />
    </QueryClientProvider>,
  );
  return client;
}
afterEach(() => {
  cleanup();
  document.querySelector("flux-window-bar")?.remove();
  document.querySelectorAll("#flux-chrome-script, #flux-chrome-style").forEach((item) => item.remove());
  delete window.fluxDesktop;
  delete document.documentElement.dataset.theme;
  document.title = "";
});
it("adds no window controls or desktop resources in a browser or on macOS", () => {
  render(<DesktopChrome />);
  expect(document.querySelector("#flux-chrome-script")).toBeNull();
  bridge("darwin");
  render(<DesktopChrome />);
  expect(document.querySelector("#flux-chrome-script")).toBeNull();
});
it("loads shared chrome once despite React strict-mode effect replay", () => {
  bridge();
  render(<StrictMode><DesktopChrome /></StrictMode>);
  expect(document.querySelectorAll("#flux-chrome-script")).toHaveLength(1);
  expect(document.querySelectorAll("#flux-chrome-style")).toHaveLength(1);
});
it("keeps the four menus, navigates them with the keyboard, and restores content focus", () => {
  bridge();
  const input = document.createElement("input"); document.body.append(input); input.focus();
  const bar = mountBar();
  const buttons = bar.querySelectorAll("button[data-menu]");
  expect(buttons).toHaveLength(4);
  fireEvent.keyDown(window, { key: "F10" });
  expect(document.activeElement).toBe(buttons[0]);
  fireEvent.keyDown(buttons[0]!, { key: "ArrowRight" });
  expect(document.activeElement).toBe(buttons[1]);
  fireEvent.keyDown(buttons[1]!, { key: "End" });
  expect(document.activeElement).toBe(buttons[3]);
  fireEvent.keyDown(buttons[3]!, { key: "Escape" });
  expect(document.activeElement).toBe(input);
  input.remove();
});
it("opens the native menu once, reports failures and allows retry", async () => {
  const native = bridge();
  vi.mocked(native.showAppMenu).mockRejectedValueOnce(new Error("unavailable"));
  const bar = mountBar();
  const file = bar.querySelector("button")!;
  fireEvent.click(file); fireEvent.click(file);
  expect(native.showAppMenu).toHaveBeenCalledTimes(1);
  await waitFor(() => expect(bar.querySelector('[role="status"]')?.textContent).toContain("请重试"));
  expect(file.getAttribute("aria-expanded")).toBe("false");
  fireEvent.keyDown(window, { key: "f", altKey: true });
  await waitFor(() => expect(native.showAppMenu).toHaveBeenCalledTimes(2));
  expect(native.showAppMenu).toHaveBeenLastCalledWith("file", { x: 0, y: 3 });
});
it("updates title and native caption theme without rebuilding the page", async () => {
  const native = bridge();
  const bar = mountBar();
  document.title = "工作概览 · Flux";
  document.documentElement.dataset.theme = "dark";
  await waitFor(() => expect(bar.querySelector(".flux-chrome-title")?.textContent).toBe("工作概览"));
  expect(native.setChromeTheme).toHaveBeenLastCalledWith("dark");
  bar.remove();
  expect(document.documentElement.classList.contains("flux-has-chrome")).toBe(false);
});

it("synchronizes native overlay geometry after zoom even when CSS env dimensions are stale", () => {
  bridge();
  const overlay = new EventTarget();
  let rect = { x: 0, width: 1303, height: 40 };
  Object.assign(overlay, { visible: true, getTitlebarAreaRect: () => rect });
  Object.defineProperty(navigator, "windowControlsOverlay", { configurable: true, value: overlay });
  const bar = mountBar();
  expect(document.documentElement.style.getPropertyValue("--flux-chrome-height")).toBe("40px");
  rect = { x: 0, width: 1043, height: 32 };
  overlay.dispatchEvent(new Event("geometrychange"));
  expect(document.documentElement.style.getPropertyValue("--flux-chrome-height")).toBe("32px");
  expect(document.documentElement.style.getPropertyValue("--flux-chrome-width")).toBe("1043px");
  bar.remove();
  rect = { x: 0, width: 1303, height: 40 };
  overlay.dispatchEvent(new Event("geometrychange"));
  expect(document.documentElement.style.getPropertyValue("--flux-chrome-height")).toBe("");
  delete (navigator as Navigator & { windowControlsOverlay?: unknown }).windowControlsOverlay;
});

it("shows the update above the usage ring and opens the desktop download only on click", async () => {
  const native = bridge();
  native.checkDesktopUpdate = vi.fn().mockResolvedValue({ version: "1.2.0" });
  let finishDownload!: () => void;
  const pendingDownload = new Promise<void>((resolve) => { finishDownload = resolve; });
  native.downloadDesktopUpdate = vi.fn().mockReturnValue(pendingDownload);
  const bar = mountBar();
  mountFooter();
  expect(screen.queryByRole("button", { name: /下载 Flux/ })).toBeNull();
  const update = await screen.findByRole("button", { name: "下载 Flux 1.2.0 更新" });
  expect(update.nextElementSibling).toBe(screen.getByRole("button", { name: "查看当前对话用量" }));
  expect(bar.querySelector(".flux-chrome-update")).toBeNull();
  expect(native.downloadDesktopUpdate).not.toHaveBeenCalled();
  fireEvent.click(update);
  await waitFor(() => expect((update as HTMLButtonElement).disabled).toBe(true));
  fireEvent.click(update);
  expect(native.downloadDesktopUpdate).toHaveBeenCalledOnce();
  finishDownload();
  await screen.findByText("已在浏览器打开更新下载");
});

it("shows no update until a successful check finds one and hides it if the release is removed", async () => {
  const native = bridge();
  const check = vi.fn().mockResolvedValueOnce(null).mockResolvedValueOnce({ version: "1.2.0" })
    .mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce(null);
  native.checkDesktopUpdate = check;
  native.downloadDesktopUpdate = vi.fn();
  const client = mountFooter();
  await waitFor(() => expect(client.getQueryState(["desktop-update"])?.status).toBe("success"));
  const update = () => screen.queryByRole("button", { name: /下载 Flux/ });
  expect(update()).toBeNull();

  fireEvent.focus(window);
  await screen.findByRole("button", { name: "下载 Flux 1.2.0 更新" });
  fireEvent.focus(window);
  await waitFor(() => expect(client.getQueryState(["desktop-update"])?.status).toBe("error"));
  expect(update()).not.toBeNull();

  fireEvent.focus(window);
  await waitFor(() => expect(update()).toBeNull());
  expect(check).toHaveBeenCalledTimes(4);
});

it("allows retry after the host fails to open the download", async () => {
  const native = bridge();
  native.checkDesktopUpdate = vi.fn().mockResolvedValue({ version: "1.2.0" });
  native.downloadDesktopUpdate = vi.fn().mockRejectedValueOnce(new Error("offline"))
    .mockResolvedValueOnce(undefined);
  mountFooter();
  const update = await screen.findByRole("button", { name: "下载 Flux 1.2.0 更新" });
  fireEvent.click(update);
  await screen.findByText("无法打开更新下载，请重试");
  fireEvent.click(update);
  await screen.findByText("已在浏览器打开更新下载");
  expect(native.downloadDesktopUpdate).toHaveBeenCalledTimes(2);
});
