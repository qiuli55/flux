// @vitest-environment jsdom
import { act, cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { DesktopShareDialog } from "./DesktopShareDialog";
import type { DesktopShareRequest } from "./types";

let deliver: ((request: DesktopShareRequest) => void) | null = null;

function bridge(): NonNullable<Window["fluxDesktop"]> {
  const sharing = {
    onRequest: (callback: (request: DesktopShareRequest) => void) => {
      deliver = callback;
      return () => undefined;
    },
    respond: vi.fn().mockResolvedValue(undefined),
    onSourceRequest: vi.fn(() => () => undefined),
    selectSource: vi.fn().mockResolvedValue(true),
    end: vi.fn().mockResolvedValue(undefined),
    onEnded: vi.fn(() => () => undefined),
  };
  return { sharing } as unknown as NonNullable<Window["fluxDesktop"]>;
}

afterEach(() => {
  cleanup();
  deliver = null;
});

describe("DesktopShareDialog", () => {
  it("offers only screen / region before the source list arrives when windows cannot be shared", () => {
    render(<DesktopShareDialog bridge={bridge()} />);
    act(() =>
      deliver!({
        request_id: "session",
        session_key: "session",
        window_supported: false,
        note: "当前环境无法单独分享窗口，请改为分享屏幕或区域。",
      }),
    );

    expect(screen.getByRole("button", { name: "选择屏幕或区域" })).toBeTruthy();
    expect(screen.getByText(/当前环境无法单独分享窗口/)).toBeTruthy();
    expect(screen.getByText(/请选择一块屏幕或区域分享/)).toBeTruthy();
    expect(screen.queryByText(/请选择一个窗口/)).toBeNull();
  });

  it("keeps the window option when the environment supports it", () => {
    render(<DesktopShareDialog bridge={bridge()} />);
    act(() =>
      deliver!({
        request_id: "session",
        session_key: "session",
        window_supported: true,
      }),
    );

    expect(screen.getByRole("button", { name: "选择窗口或屏幕" })).toBeTruthy();
    expect(screen.getByText(/请选择一个窗口或一块屏幕/)).toBeTruthy();
    expect(screen.queryByText(/当前环境无法单独分享窗口/)).toBeNull();
  });
});
