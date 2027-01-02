import { expect, it } from "vitest";
import { composerAction } from "./composerState";

const base = {
  hasContent: false,
  sendEnabled: false,
  canStop: false,
  stopBusy: false,
  uploading: false,
  creating: false,
};

it("uses send for text and attachment-only drafts", () => {
  expect(composerAction({ ...base, hasContent: true, sendEnabled: true })).toBe("send");
});

it("uses stop only for an empty draft with a stoppable task", () => {
  expect(composerAction({ ...base, canStop: true })).toBe("stop");
  expect(composerAction({ ...base, canStop: true, hasContent: true, sendEnabled: true })).toBe("send");
});

it("never turns an in-flight attachment upload into a stop action", () => {
  expect(composerAction({ ...base, canStop: true, uploading: true })).toBe("uploading");
});

it("keeps stopping and task creation visibly busy", () => {
  expect(composerAction({ ...base, canStop: true, stopBusy: true })).toBe("stopping");
  expect(composerAction({ ...base, creating: true })).toBe("creating");
});
