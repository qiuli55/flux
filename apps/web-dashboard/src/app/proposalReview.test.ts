import { describe, expect, it } from "vitest";
import type { Change } from "../api/types";
import { canRepairProposal, isReviewableChange, verificationLabel } from "./proposalReview";

describe("proposal verification", () => {
  it("reports the test result separately from proposal and apply status", () => {
    const applied = { status: "applied" } as Change;
    expect(verificationLabel(applied)).toBe("无测试记录");
    expect(verificationLabel({ ...applied, verification: { status: "skipped", batch_id: "batch" } })).toBe("未运行项目测试");
    expect(verificationLabel({ ...applied, verification: { status: "passed", batch_id: "batch" } })).toBe("测试通过");
    expect(isReviewableChange({ ...applied, status: "accepted" })).toBe(true);
    expect(isReviewableChange({ ...applied, status: "applying" })).toBe(false);
  });

  it("offers continuation only for a failed test with a completed rollback", () => {
    const change = {
      status: "failed",
      verification: { status: "failed", batch_id: "batch", rollback: "restored" },
    } as Change;
    expect(canRepairProposal(change)).toBe(true);
    expect(canRepairProposal({ ...change, verification: { ...change.verification!, rollback: "incomplete" } })).toBe(false);
    expect(canRepairProposal({ ...change, verification: null })).toBe(false);
  });
});
