// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";

import type { ThinkingCapability } from "../../api/types";
import { ThinkingLevelSelect } from "./ThinkingLevelSelect";

afterEach(cleanup);

function capability(overrides: Partial<ThinkingCapability> = {}): ThinkingCapability {
  return {
    runtime: "codex",
    model: "gpt-5-codex",
    supported: true,
    levels: [
      { value: "none", label: "关闭", available: true },
      { value: "low", label: "低", available: true },
      { value: "medium", label: "中", available: true },
      { value: "high", label: "高", available: true },
    ],
    default: "none",
    reason: "",
    native: {
      none: "model_reasoning_effort=none",
      high: "model_reasoning_effort=high",
    },
    ...overrides,
  };
}

it("shows the four required Chinese levels", () => {
  render(
    <ThinkingLevelSelect value="none" capability={capability()} onChange={() => undefined} />,
  );
  const select = screen.getByLabelText("思考档位") as HTMLSelectElement;
  expect([...select.options].map((option) => option.textContent)).toEqual([
    "关闭",
    "低",
    "中",
    "高",
  ]);
});

it("emits the selected level", () => {
  const onChange = vi.fn();
  render(<ThinkingLevelSelect value="none" capability={capability()} onChange={onChange} />);
  fireEvent.change(screen.getByLabelText("思考档位"), { target: { value: "high" } });
  expect(onChange).toHaveBeenCalledWith("high");
});

it("disables the selector and explains why when unsupported", () => {
  render(
    <ThinkingLevelSelect
      value="none"
      capability={capability({
        supported: false,
        reason: "当前模型不支持思考档位",
        levels: [],
      })}
      onChange={() => undefined}
    />,
  );
  expect((screen.getByLabelText("思考档位") as HTMLSelectElement).disabled).toBe(true);
  expect(screen.getByRole("note").textContent).toBe("当前模型不支持思考档位");
});

it("disables levels that cannot be distinguished natively", () => {
  render(
    <ThinkingLevelSelect
      value="medium"
      capability={capability({
        levels: [
          { value: "none", label: "关闭", available: true },
          { value: "low", label: "低", available: false },
          { value: "medium", label: "中", available: true },
          { value: "high", label: "高", available: false },
        ],
        reason: "当前内置模型只支持开启或关闭思考，低 / 中档位不可用",
      })}
      onChange={() => undefined}
    />,
  );
  const select = screen.getByLabelText("思考档位") as HTMLSelectElement;
  const options = [...select.options];
  expect(options.find((option) => option.value === "low")?.disabled).toBe(true);
  expect(options.find((option) => option.value === "high")?.disabled).toBe(true);
  expect(options.find((option) => option.value === "medium")?.disabled).toBe(false);
});
