// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { BotFollowDialog } from "./BotFollowDialog";
import { botLinksApi } from "../../api/botLinks";

vi.mock("../../api/botLinks", () => ({ botLinksApi: {
  targets: vi.fn(), create: vi.fn(), revoke: vi.fn(), resolve: vi.fn(),
}, shareError: (error: unknown) => String(error) }));

describe("Bot 跟进分享", () => {
  beforeEach(() => { vi.clearAllMocks(); });
  afterEach(cleanup);

  it("先预览白名单再签发邀请，不共享项目路径", async () => {
    vi.mocked(botLinksApi.targets).mockResolvedValue([{ id: "bot-1", alias: "个人助理", verified: true }]);
    vi.mocked(botLinksApi.create).mockResolvedValue({
      link_ref: "link-1", bot_target: { id: "bot-1", alias: "个人助理", verified: true },
      fields: ["status", "checks", "locator"], expires_at: "2026-12-28T09:00:00Z", invite: "single-use",
    });
    render(<BotFollowDialog taskId="task-1" onClose={() => undefined} />);
    fireEvent.change(await screen.findByLabelText("私聊对象"), { target: { value: "bot-1" } });
    fireEvent.click(screen.getByRole("button", { name: "预览分享内容" }));
    expect(botLinksApi.create).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "确认并创建邀请" }));
    await waitFor(() => expect(botLinksApi.create).toHaveBeenCalledWith(expect.objectContaining({ task_id: "task-1", target_id: "bot-1" })));
    expect(vi.mocked(botLinksApi.create).mock.calls[0]?.[0]).not.toHaveProperty("project_path");
    expect(await screen.findByLabelText("一次性邀请")).toHaveProperty("value", "single-use");
  });

  it("没有真实配对时不展示虚假的连接对象", async () => {
    vi.mocked(botLinksApi.targets).mockRejectedValue(new Error("offline"));
    render(<BotFollowDialog taskId="task-1" onClose={() => undefined} />);
    expect(await screen.findByText("当前没有已验证的 Bot 连接。请先完成账号和单台设备配对，再回来分享。")).toBeTruthy();
    expect(screen.queryByRole("button", { name: "确认并创建邀请" })).toBeNull();
  });

  it("切换目标 Bot 时重置 client_request_id 并重新确认预览", async () => {
    vi.mocked(botLinksApi.targets).mockResolvedValue([
      { id: "bot-1", alias: "个人助理", verified: true },
      { id: "bot-2", alias: "团队通知", verified: true },
    ]);
    vi.mocked(botLinksApi.create)
      .mockRejectedValueOnce(new Error("temporary error"))
      .mockResolvedValueOnce({
        link_ref: "link-2",
        bot_target: { id: "bot-2", alias: "团队通知", verified: true },
        fields: ["status", "checks", "locator"],
        expires_at: "2026-12-28T09:00:00Z",
        invite: "invite-bot-2",
      });
    render(<BotFollowDialog taskId="task-1" onClose={() => undefined} />);
    const select = await screen.findByLabelText("私聊对象");
    fireEvent.change(select, { target: { value: "bot-1" } });
    fireEvent.click(screen.getByRole("button", { name: "预览分享内容" }));
    fireEvent.click(screen.getByRole("button", { name: "确认并创建邀请" }));
    await waitFor(() => expect(botLinksApi.create).toHaveBeenCalledTimes(1));
    const firstRequestId = vi.mocked(botLinksApi.create).mock.calls[0]?.[0]?.client_request_id;

    fireEvent.change(select, { target: { value: "bot-2" } });
    expect(screen.queryByRole("button", { name: "确认并创建邀请" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "预览分享内容" }));
    fireEvent.click(screen.getByRole("button", { name: "确认并创建邀请" }));
    await waitFor(() => expect(botLinksApi.create).toHaveBeenCalledTimes(2));
    const secondRequestId = vi.mocked(botLinksApi.create).mock.calls[1]?.[0]?.client_request_id;

    expect(firstRequestId).toBeTruthy();
    expect(secondRequestId).toBeTruthy();
    expect(secondRequestId).not.toBe(firstRequestId);
  });
});
