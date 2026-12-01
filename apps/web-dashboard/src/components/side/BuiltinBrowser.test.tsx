// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { AgentBrowserPanel, BuiltinBrowser } from "./BuiltinBrowser";

afterEach(() => {
  cleanup();
  delete (window as unknown as { fluxDesktop?: unknown }).fluxDesktop;
  vi.restoreAllMocks();
});

function asDesktopBrowser() {
  const navigate = vi.fn(async (input: string) => ({ ok: true, url: input }));
  const action = vi.fn(async () => undefined);
  (window as unknown as { fluxDesktop?: unknown }).fluxDesktop = {
    isDesktop: true,
    platform: "linux",
    userBrowser: {
      setBounds: vi.fn(),
      navigate,
      action,
      onState: () => () => undefined,
    },
  };
  return { navigate, action };
}

it("Web 端不嵌入 iframe：打开地址给出需要电脑的中文失败", async () => {
  render(<BuiltinBrowser />);
  expect(screen.getByText(/Web 工作台不会内嵌网页/)).toBeTruthy();
  expect(screen.getByText("需要电脑")).toBeTruthy();

  fireEvent.change(screen.getByRole("textbox", { name: "地址栏" }), {
    target: { value: "https://example.com" },
  });
  fireEvent.click(screen.getByRole("button", { name: "打开" }));

  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("需要电脑");
  expect(alert.textContent).toContain("桌面端");
  expect(document.querySelector("iframe")).toBeNull();
});

it("Web 端对危险协议给出中文拒绝，不生成 iframe", async () => {
  render(<BuiltinBrowser />);
  fireEvent.change(screen.getByRole("textbox", { name: "地址栏" }), {
    target: { value: "file:///etc/passwd" },
  });
  fireEvent.click(screen.getByRole("button", { name: "打开" }));
  expect(await screen.findByRole("alert")).toHaveProperty(
    "textContent",
    "内置浏览器只允许打开 http / https 地址。",
  );
  expect(document.querySelector("iframe")).toBeNull();
});

it("AgentBrowserPanel 在 Web 上显示需要电脑，绝不渲染 iframe", () => {
  render(<AgentBrowserPanel />);
  expect(screen.getByText("需要电脑")).toBeTruthy();
  expect(screen.getByText(/打开或操作它需要电脑/)).toBeTruthy();
  expect(document.querySelector("iframe")).toBeNull();
});

it("桌面端把地址交给主进程的真实浏览器，而不是 iframe", async () => {
  const { navigate } = asDesktopBrowser();
  render(<BuiltinBrowser />);
  expect(screen.getByText(/真实浏览器/)).toBeTruthy();
  expect(document.querySelector("iframe")).toBeNull();

  fireEvent.change(screen.getByRole("textbox", { name: "地址栏" }), {
    target: { value: "example.com" },
  });
  fireEvent.click(screen.getByRole("button", { name: "打开" }));
  await waitFor(() =>
    expect(navigate).toHaveBeenCalledWith("https://example.com/"),
  );
});
