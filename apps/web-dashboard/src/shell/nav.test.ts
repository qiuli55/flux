/**
 * nav.ts 单测：导航清单与标签的一致性。
 *
 * 保证每个路由视图都在「模式切换 + 侧栏」中出现且仅出现一次，且都有中文标签与分组，
 * 避免新增视图时漏配导致入口/面包屑缺项。
 */
import { describe, expect, it } from "vitest";

import { NAV_GROUPS, NAV_MODES, VIEW_GROUP, VIEW_LABEL } from "./nav";
import { VIEWS } from "../app/router";

describe("nav 配置", () => {
  it("模式切换 + 侧栏覆盖全部视图且不重复", () => {
    const ids = [
      ...NAV_MODES.map((item) => item.id),
      ...NAV_GROUPS.flatMap((group) => group.items.map((item) => item.id)),
    ];
    expect([...ids].sort()).toEqual([...VIEWS].sort());
    expect(new Set(ids).size).toBe(ids.length);
  });

  it("每个视图都有标签与分组", () => {
    for (const view of VIEWS) {
      expect(VIEW_LABEL[view]).toBeTruthy();
      expect(VIEW_GROUP[view]).toBeTruthy();
    }
  });

  it("「资源与管理」按 创作 / 自动化 / 文件库 / 能力资源… 排列", () => {
    const group = NAV_GROUPS.find((item) => item.label === "资源与管理");
    expect(group?.items.map((item) => item.id)).toEqual([
      "artifacts",
      "automations",
      "library",
      "skills",
      "billing",
      "diagnostics",
      "settings",
    ]);
    expect(VIEW_GROUP.automations).toBe("资源");
    expect(VIEW_GROUP.library).toBe("资源");
    expect(VIEW_GROUP.artifacts).toBe("资源");
  });

  it("主助理是「开始工作」第一项，且不再出现在「工作空间」", () => {
    expect(NAV_MODES[0]).toMatchObject({ id: "assistant", label: "主助理" });
    expect(NAV_MODES.map((item) => item.id).slice(0, 3)).toEqual([
      "assistant",
      "solo",
      "ide",
    ]);

    const workspace = NAV_GROUPS.find((group) => group.label === "工作空间");
    expect(workspace?.items.map((item) => item.id)).toEqual([
      "overview",
      "tasks",
    ]);
    expect(
      NAV_GROUPS.flatMap((group) => group.items).some(
        (item) => item.id === "assistant",
      ),
    ).toBe(false);

    expect(VIEW_LABEL.assistant).toBe("主助理");
    expect(VIEW_GROUP.assistant).toBe("开始工作");
    expect(VIEW_GROUP.solo).toBe("开始工作");
    expect(VIEW_GROUP.ide).toBe("开始工作");
    expect(VIEW_GROUP.overview).toBe("工作空间");
    expect(VIEW_GROUP.tasks).toBe("工作空间");

    const labels = [
      ...NAV_MODES,
      ...NAV_GROUPS.flatMap((group) => group.items),
    ].map((item) => item.label);
    expect(labels).not.toContain("项目助理");
    expect(labels).not.toContain("助理");
  });
});
