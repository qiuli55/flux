/**
 * R10 回归：共享工作台（Web + Electron 壳）不得再暴露群聊产品面。
 *
 * 扫描范围覆盖导航、命令面板、路由、设置、空状态等全部前端源码：
 * - 用户可见文案不出现「群聊 / 群组 / 创建群」；
 * - 客户端业务代码不请求 `/api/v1/groups`。
 *
 * 技术标识（NAV_GROUPS、FileIcon 的图标分组、计费页的 groups 变量等）不受影响。
 * 本文件放在项目根目录（与 desktop-chrome.test.tsx 同一层），避免把 Node 类型
 * 带进 Web 应用的 tsconfig.app。
 */
import { readFileSync, readdirSync, statSync } from "node:fs";
import { join, resolve } from "node:path";

import { expect, it } from "vitest";

import { NAV_GROUPS, NAV_MODES, VIEW_GROUP, VIEW_LABEL } from "./src/shell/nav";

function sourceFiles(root: string): string[] {
  const files: string[] = [];
  const walk = (dir: string) => {
    for (const name of readdirSync(dir)) {
      const path = join(dir, name);
      if (statSync(path).isDirectory()) {
        walk(path);
        continue;
      }
      if (!/\.(ts|tsx|js|jsx|css|html)$/.test(name)) continue;
      if (/\.test\.(ts|tsx|js|jsx)$/.test(name)) continue;
      files.push(path);
    }
  };
  walk(root);
  return files;
}

it("导航、命令面板、路由与设置源码没有群聊入口或 groups 请求", () => {
  const roots = [
    resolve(process.cwd(), "src"),
    resolve(process.cwd(), "../desktop/src"),
    resolve(process.cwd(), "../desktop/resources"),
  ];
  const text = roots
    .flatMap(sourceFiles)
    .map((path) => readFileSync(path, "utf8"))
    .join("\n");

  expect(text.length).toBeGreaterThan(0);
  expect(text).not.toMatch(/群聊|群组|创建群/);
  expect(text).not.toMatch(/\/api\/v1\/groups/);
  // 只匹配真正的 `/groups` 路径，不误伤 NAV_GROUPS / 图标分组等技术标识。
  expect(text).not.toMatch(/\/groups\b/);
});

it("导航清单与面包屑分组不含群相关入口", () => {
  const labels = [
    ...NAV_MODES.map((item) => item.label),
    ...NAV_GROUPS.flatMap((group) => group.items.map((item) => item.label)),
    ...Object.values(VIEW_LABEL),
    ...Object.values(VIEW_GROUP),
  ];
  expect(labels.some((label) => label.includes("群"))).toBe(false);
});

it("顶层入口在用户可见源码里只叫「主助理」，不再出现「项目助理」", () => {
  const roots = [
    resolve(process.cwd(), "src"),
    resolve(process.cwd(), "../desktop/src"),
    resolve(process.cwd(), "../desktop/resources"),
  ];
  const text = roots
    .flatMap(sourceFiles)
    .map((path) => readFileSync(path, "utf8"))
    .join("\n");

  expect(text).toContain("主助理");
  expect(text).not.toMatch(/项目助理/);
  expect(text).not.toMatch(/切换到 助理 · 顶层编排/);
});
