// @vitest-environment jsdom
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { BotWorkOpenPage } from "./BotWorkOpenPage";
import { botLinksApi } from "../api/botLinks";

vi.mock("../api/botLinks", () => ({ botLinksApi: { resolve: vi.fn() }, shareError: (error: unknown) => String(error) }));

describe("跨端定位只读预览", () => {
  afterEach(cleanup);
  it("只解析定位，不挂载任务执行或审批组件", async () => {
    vi.mocked(botLinksApi.resolve).mockResolvedValue({ task_id: "task-1", title: "修复草稿丢失", status: "waiting_user", source_revision: 12, checks: { passed: 2, total: 3 } });
    const resolved = vi.fn();
    render(<BotWorkOpenPage openRef="open-1" onBack={() => undefined} onResolved={resolved} />);
    expect(await screen.findByRole("heading", { name: "修复草稿丢失" })).toBeTruthy();
    expect(screen.getByText("2 / 3 项通过")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /批准|开始执行|取消执行|续修/ })).toBeNull();
    await waitFor(() => expect(resolved).toHaveBeenCalledWith("task-1"));
  });

  it("换账号或过期引用不会显示原任务内容", async () => {
    vi.mocked(botLinksApi.resolve).mockRejectedValue(new Error("link_unavailable"));
    render(<BotWorkOpenPage openRef="open-old" onBack={() => undefined} onResolved={() => undefined} />);
    expect(await screen.findByRole("alert")).toHaveProperty("textContent", "这个定位码不可用、已过期，或不属于当前账号。");
  });
});
