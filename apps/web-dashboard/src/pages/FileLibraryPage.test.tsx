// @vitest-environment jsdom
/** 文件库（R7）：只读入口、来源标签、缺失说明与「没有新建创作」。 */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { MemoryRouter } from "react-router-dom";

import { api } from "../api/client";
import type { FileLibraryItem } from "../api/types";
import { FileLibraryPage } from "./FileLibraryPage";

vi.mock("../api/client", async (importOriginal) => {
  const original = await importOriginal<typeof import("../api/client")>();
  return {
    ...original,
    ApiError: original.ApiError,
    api: {
      listFileLibrary: vi.fn(),
      getFileLibraryItem: vi.fn(),
      previewFileLibrary: vi.fn(),
    },
  };
});
vi.mock("../app/toast", () => ({ toast: vi.fn() }));

function item(overrides: Partial<FileLibraryItem>): FileLibraryItem {
  return {
    id: "file-1",
    file_name: "合同.pdf",
    path: "/tmp/uploads/合同.pdf",
    mime: "application/pdf",
    type: "pdf",
    source: "user_upload",
    task_id: "task-1",
    agent: "dsh",
    last_seen_at: "2026-12-01T00:00:00+00:00",
    created_at: "2026-12-01T00:00:00+00:00",
    updated_at: "2026-12-01T00:00:00+00:00",
    missing: false,
    missing_reason: null,
    task_title: "看下合同",
    ...overrides,
  };
}

beforeEach(() => {
  vi.mocked(api.listFileLibrary).mockResolvedValue([
    item({}),
    item({
      id: "file-2",
      file_name: "截图.png",
      path: "/tmp/uploads/截图.png",
      mime: "image/png",
      type: "image",
      source: "agent_generated",
      missing: true,
      missing_reason: "源文件已不在磁盘上；记录仍保留，但无法打开预览或在文件夹中显示。",
    }),
  ]);
});

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

function renderPage() {
  return render(
    <MemoryRouter>
      <FileLibraryPage />
    </MemoryRouter>,
  );
}

it("shows user uploads and agent generated files, without a create-artifact entry", async () => {
  renderPage();
  expect(await screen.findByText("合同.pdf")).toBeTruthy();
  expect(screen.getAllByText("用户上传").length).toBeGreaterThan(0);
  expect(screen.getAllByText("Agent 生成").length).toBeGreaterThan(0);
  expect(screen.getByText("缺失")).toBeTruthy();
  expect(screen.queryByText("新建创作")).toBeNull();
  expect(screen.queryByText("保存为创作")).toBeNull();
});

it("explains a missing source file and disables preview / reveal", async () => {
  renderPage();
  fireEvent.click((await screen.findAllByRole("button", { name: "查看详情" }))[1]!);
  expect(screen.getByText(/源文件已不在磁盘上/)).toBeTruthy();
  expect(screen.getByText("在文件夹中显示仅桌面可用")).toBeTruthy();
});

it("passes filters to the read-only API", async () => {
  renderPage();
  await waitFor(() => expect(api.listFileLibrary).toHaveBeenCalled());
  fireEvent.change(screen.getByLabelText("类型筛选"), { target: { value: "pdf" } });
  await waitFor(() =>
    expect(api.listFileLibrary).toHaveBeenLastCalledWith(
      expect.objectContaining({ type: "pdf" }),
    ),
  );
});
