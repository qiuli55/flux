// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { api } from "../api/client";
import type { ArtifactItem } from "../api/types";
import { ArtifactsPage } from "./ArtifactsPage";

vi.mock("../api/client", () => ({
  ApiError: class extends Error {},
  api: { listArtifacts: vi.fn(), getArtifactContent: vi.fn() },
}));

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

const sampleItems: ArtifactItem[] = [
  {
    id: "page-1",
    type: "page",
    title: "3D 太阳系交互页",
    description: "Three.js 实时旋转",
    icon: "globe",
    label: "",
    pinned: false,
    version: 2,
    summary: "",
    updated_at: "2026-12-07T10:00:00Z",
    created_at: "2026-12-07T09:00:00Z",
  } as ArtifactItem,
  {
    id: "design:d1",
    type: "design",
    title: "移动端登录页视觉稿",
    description: "3 屏静态设计",
    icon: "",
    label: "",
    pinned: false,
    version: 1,
    summary: "",
    updated_at: "2026-12-07T10:00:00Z",
    created_at: "2026-12-07T09:00:00Z",
  } as ArtifactItem,
  {
    id: "doc-1",
    type: "doc",
    title: "系统架构方案",
    description: "Markdown 文档",
    icon: "",
    label: "",
    pinned: false,
    version: 3,
    summary: "",
    updated_at: "2026-12-07T10:00:00Z",
    created_at: "2026-12-07T09:00:00Z",
  } as ArtifactItem,
];

it("separates page, design, and doc into distinct zones and runs page in sandbox iframe", async () => {
  vi.mocked(api.listArtifacts).mockResolvedValue(sampleItems);
  vi.mocked(api.getArtifactContent).mockResolvedValue({
    content: "<html><body><canvas></canvas><script>1</script></body></html>",
  });

  render(<ArtifactsPage />);

  const pageZone = await screen.findByRole("region", { name: "交互页面区" });
  const designZone = screen.getByRole("region", { name: "设计稿 / 画布区" });
  const docZone = screen.getByRole("region", { name: "文档区" });

  expect(within(pageZone).getByText("3D 太阳系交互页")).toBeTruthy();
  expect(within(pageZone).queryByText("移动端登录页视觉稿")).toBeNull();
  expect(within(designZone).getByText("移动端登录页视觉稿")).toBeTruthy();
  expect(within(docZone).getByText("系统架构方案")).toBeTruthy();

  // Clicking interactive page loads and mounts sandboxed iframe
  fireEvent.click(within(pageZone).getByRole("button", { name: /3D 太阳系交互页/ }));
  const iframe = await screen.findByTitle("3D 太阳系交互页");
  expect(iframe.getAttribute("sandbox")).toBe("allow-scripts allow-pointer-lock");

  // Filtering to design zone hides page & doc zones
  fireEvent.click(screen.getByRole("tab", { name: /设计稿 \/ 画布/ }));
  expect(screen.queryByRole("region", { name: "交互页面区" })).toBeNull();
  expect(screen.getByRole("region", { name: "设计稿 / 画布区" })).toBeTruthy();
});
