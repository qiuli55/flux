// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { api } from "../../api/client";
import { SoloSidePanel, useSoloSideState } from "./SoloSidePanel";

vi.mock("../../api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("../../api/client")>();
  return {
    ...original,
    ApiError: original.ApiError,
    api: { listCapabilities: vi.fn(), scanCapabilities: vi.fn(), importCapability: vi.fn() },
  };
});

function Harness() {
  const state = useSoloSideState();
  return (
    <SoloSidePanel
      state={state}
      installations={[]}
      installBusy={null}
      onScan={() => undefined}
      onConnect={() => undefined}
      onRemove={() => undefined}
      onCreateAgent={() => undefined}
    />
  );
}

beforeEach(() => {
  vi.mocked(api.listCapabilities).mockResolvedValue([]);
});

afterEach(() => {
  cleanup();
  delete (window as unknown as { fluxDesktop?: unknown }).fluxDesktop;
  vi.resetAllMocks();
});

it("no longer shows the browser placeholder and opens a real address bar", async () => {
  render(<Harness />);
  await waitFor(() => expect(api.listCapabilities).toHaveBeenCalled());

  expect(screen.queryByText(/后续接入/)).toBeNull();
  expect(screen.queryByText(/这里以后会是一个受控的内置浏览器/)).toBeNull();

  fireEvent.click(screen.getByRole("button", { name: /内置浏览器/ }));
  expect(await screen.findByRole("textbox", { name: "地址栏" })).toBeTruthy();
  expect(screen.queryByText(/后续接入/)).toBeNull();
});

it("desktop sidebar explains the real browser and Web honestly asks for a computer", async () => {
  render(<Harness />);
  await waitFor(() => expect(api.listCapabilities).toHaveBeenCalled());
  fireEvent.click(screen.getByRole("button", { name: /内置浏览器/ }));
  expect(await screen.findByText(/打开浏览器需要电脑/)).toBeTruthy();
  expect(document.querySelector("iframe")).toBeNull();

  cleanup();
  (window as unknown as { fluxDesktop?: unknown }).fluxDesktop = {
    isDesktop: true,
    platform: "linux",
    userBrowser: {
      setBounds: vi.fn(),
      navigate: vi.fn(async (input: string) => ({ ok: true, url: input })),
      action: vi.fn(async () => undefined),
      onState: () => () => undefined,
    },
  };
  render(<Harness />);
  await waitFor(() => expect(api.listCapabilities).toHaveBeenCalled());
  fireEvent.click(screen.getByRole("button", { name: /内置浏览器/ }));
  expect(await screen.findByText(/独立会话，不与系统浏览器共用登录态/)).toBeTruthy();
});
