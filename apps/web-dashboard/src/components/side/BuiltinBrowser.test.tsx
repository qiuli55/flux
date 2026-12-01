// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { BuiltinBrowser } from "./BuiltinBrowser";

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

it("Web 端提供地址栏和受控 iframe，并说明站点可能拒绝嵌入", async () => {
  render(<BuiltinBrowser />);
  expect(screen.getByText(/有的站点会拒绝被嵌入/)).toBeTruthy();
  const input = screen.getByRole("textbox", { name: "地址栏" });
  fireEvent.change(input, { target: { value: "https://example.com" } });
  fireEvent.click(screen.getByRole("button", { name: "打开" }));
  await waitFor(() => {
    const frame = document.querySelector("iframe");
    expect(frame?.getAttribute("src")).toBe("https://example.com/");
  });
  expect(screen.getByText(/Agent 在 Web 上不能操作浏览器/)).toBeTruthy();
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
