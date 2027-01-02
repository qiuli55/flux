// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import { api } from "../../api/client";
import type { Change, TaskMessage } from "../../api/types";
import { ChangeMessageCards, presentMessage, StructuredMessageCard } from "./MessageCards";

vi.mock("../../api/client", () => ({
  api: { getArtifactContent: vi.fn(), downloadDeliveredFile: vi.fn() },
}));

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});

const resourceId = "a".repeat(32);

function message(kind: string, payload: Record<string, unknown>, role: TaskMessage["role"] = "assistant"): TaskMessage {
  return { kind, role, payload, task_id: "current", id: "message", seq: 1, content: "正文", created_at: "" };
}

it("projects only supported, task-scoped messages and accepts real user decisions", () => {
  const payload = { artifact_id: resourceId, title: "说明" };
  expect(presentMessage(message("artifact_card", payload), "other")).toBeNull();
  expect(presentMessage(message("artifact_card", payload, "user"), "current")).toBeNull();
  expect(presentMessage(message("text", payload), "current")).toBeNull();
  expect(presentMessage(message("artifact_card", { ...payload, artifact_id: "https://example.test" }), "current")).toBeNull();
  expect(presentMessage(message("handoff", { schema_version: 2 }), "current")).toBeNull();
  expect(presentMessage(message("decision_result", {
    decision: { status: "resolved", question: "采用哪套方案？", chosen: "方案 A" },
  }, "user"), "current")).toEqual({
    type: "decision", question: "采用哪套方案？", state: "已决定", outcome: "方案 A",
  });
});

it("keeps a completed answer outside the status card", () => {
  const run = presentMessage(message("run_finished", { status: "completed", run_id: "current-run" }), "current");
  if (!run) throw new Error("expected run card");
  render(<StructuredMessageCard card={run} content="可以直接阅读的回答" />);
  const status = screen.getByRole("region", { name: "执行已结束" });
  expect(status.contains(screen.getByText("可以直接阅读的回答"))).toBe(false);
});

it("opens an authenticated artifact as text and lets the user retry read errors", async () => {
  vi.mocked(api.getArtifactContent)
    .mockRejectedValueOnce(new Error("读取失败"))
    .mockResolvedValueOnce({ content: '<img src="unsafe">' });
  const artifact = presentMessage(message("artifact_card", { artifact_id: resourceId, title: "说明" }), "current");
  if (!artifact) throw new Error("expected artifact card");
  render(<StructuredMessageCard card={artifact} content="" />);
  fireEvent.click(screen.getByRole("button", { name: "查看内容" }));
  expect((await screen.findByRole("alert")).textContent).toBe("读取失败");
  fireEvent.click(screen.getByRole("button", { name: "查看内容" }));
  await screen.findByText('<img src="unsafe">');
  expect(screen.queryByRole("img")).toBeNull();
  expect(api.getArtifactContent).toHaveBeenLastCalledWith(resourceId);
});

it("downloads the selected file and ignores duplicate and invalid manifest entries", async () => {
  const delivery = presentMessage(message("file_card", { delivery_id: resourceId, files: [
    { index: 2, name: "项目.zip", size_label: "1 MB" },
    { index: 2, name: "重复" },
    { index: -1, name: "越界" },
    { index: 9, name: "越界" },
    { index: 3 },
  ] }), "current");
  if (!delivery) throw new Error("expected delivery card");
  vi.mocked(api.downloadDeliveredFile).mockResolvedValue(undefined);
  render(<StructuredMessageCard card={delivery} content="" />);
  expect(screen.getAllByRole("button")).toHaveLength(1);
  fireEvent.click(screen.getByRole("button", { name: "下载 项目.zip" }));
  await vi.waitFor(() => expect(api.downloadDeliveredFile).toHaveBeenCalledExactlyOnceWith(resourceId, 2, "项目.zip"));
});

it("shows batch evidence once, uses the original proposal to continue, and hides repair on incomplete rollback", () => {
  const failed = { id: "a", task_id: "current", file_path: "a.ts", status: "failed", added_lines: 1, removed_lines: 0,
    verification: { batch_id: "batch", status: "failed", rollback: "restored", output: "assert 1 == 2" } } as Change;
  const second = { ...failed, id: "b", file_path: "b.ts" };
  const incomplete = { ...failed, id: "c", file_path: "c.ts",
    verification: { batch_id: "other", status: "failed", rollback: "incomplete" } } as Change;
  const external = { ...failed, id: "x", task_id: "other", file_path: "external.ts" };
  const onRepair = vi.fn();
  const onReview = vi.fn();
  render(<ChangeMessageCards taskId="current" changes={[failed, second, incomplete, external]}
    latestIds={new Set(["a", "b", "c", "x"])} canContinue busy={false} onRepair={onRepair} onReview={onReview} />);
  const rolledBack = screen.getByRole("region", { name: "测试失败，变更已回滚" });
  expect(within(rolledBack).getAllByText("assert 1 == 2")).toHaveLength(1);
  expect(screen.queryByText("external.ts")).toBeNull();
  fireEvent.click(within(rolledBack).getByRole("button", { name: "查看 Diff a.ts" }));
  expect(onReview).toHaveBeenCalledExactlyOnceWith(failed);
  fireEvent.click(within(rolledBack).getByRole("button", { name: "带着验证结果继续修复" }));
  expect(onRepair).toHaveBeenCalledExactlyOnceWith(second);
  expect(within(screen.getByRole("region", { name: "回滚需要处理" }))
    .queryByRole("button", { name: "带着验证结果继续修复" })).toBeNull();
});
