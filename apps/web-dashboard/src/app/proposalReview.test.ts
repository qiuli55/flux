import { describe, expect, it } from "vitest";
import type { Change, Task } from "../api/types";
import { isReviewableChange, repairInstruction, verificationLabel } from "./proposalReview";

describe("proposal verification", () => {
  it("reports the test result separately from proposal and apply status", () => {
    const applied = { status: "applied" } as Change;
    expect(verificationLabel(applied)).toBe("无测试记录");
    expect(verificationLabel({ ...applied, verification: { status: "skipped", batch_id: "batch" } })).toBe("未运行项目测试");
    expect(verificationLabel({ ...applied, verification: { status: "passed", batch_id: "batch" } })).toBe("测试通过");
    expect(isReviewableChange({ ...applied, status: "accepted" })).toBe(true);
    expect(isReviewableChange({ ...applied, status: "applying" })).toBe(false);
  });

  it("keeps the failing test and original acceptance criteria within the continuation limit", () => {
    const task = {
      description: "恢复登录草稿",
      confirmation: { items: [{ label: "修改范围", value: "只改登录页" }] },
    } as Task;
    const change = {
      id: "failed-proposal", file_path: "login.ts", status: "failed",
      verification: {
        status: "failed", batch_id: "batch", rollback: "restored", exit_code: 1,
        output: `${"x".repeat(9000)}\nFAIL restore_draft`,
      },
    } as Change;
    const instruction = repairInstruction(task, change, "保留原有测试");
    for (const text of ["恢复登录草稿", "只改登录页", "failed-proposal", "已恢复", "FAIL restore_draft", "保留原有测试"]) {
      expect(instruction).toContain(text);
    }
    expect(instruction.length).toBeLessThan(8000);
  });
});
