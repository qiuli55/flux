// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it } from "vitest";

import {
  BarChartWidget,
  ConfirmationWidget,
  DataTableWidget,
  InteractiveHtmlSandbox,
  MetricsWidget,
  PlanWidget,
  RichMarkdownView,
} from "./GenerativeWidgets";

afterEach(() => cleanup());

it("renders 3D/WebGL interactive HTML inside a sandboxed iframe and toggles source view", () => {
  const html = "<!doctype html><html><body><canvas id='gl'></canvas><script>console.log('webgl')</script></body></html>";
  render(<InteractiveHtmlSandbox title="3D 星球演示" html={html} />);

  const iframe = screen.getByTitle("3D 星球演示") as HTMLIFrameElement;
  expect(iframe.tagName).toBe("IFRAME");
  expect(iframe.getAttribute("sandbox")).toBe("allow-scripts allow-pointer-lock");
  expect(iframe.getAttribute("srcdoc")).toBe(html);
  expect(screen.getByText("3D / WebGL")).toBeTruthy();
  expect(screen.getByText("Canvas")).toBeTruthy();

  fireEvent.click(screen.getByRole("button", { name: "源码" }));
  expect(screen.queryByTitle("3D 星球演示")).toBeNull();
  expect(screen.getByText(html)).toBeTruthy();
});

it("renders markdown safely without executing or mounting raw HTML tags", () => {
  render(
    <RichMarkdownView
      content={"# 标题\n\n- [x] 已完成\n- [ ] 待办\n\n<img src=\"unsafe\">"}
    />,
  );
  expect(screen.getByRole("heading", { level: 1, name: "标题" })).toBeTruthy();
  expect(screen.getByText('<img src="unsafe">')).toBeTruthy();
  expect(screen.queryByRole("img")).toBeNull();
});

it("renders metrics, bar chart, sortable/filterable table, plan checklist, and confirmation grid", () => {
  render(
    <div>
      <MetricsWidget items={[{ label: "帧率", value: "60 FPS", delta: "+12%", trend: "up" }]} />
      <BarChartWidget items={[{ label: "桌面端", value: 92, unit: "%" }]} />
      <DataTableWidget
        columns={["模块", "数量"]}
        rows={[
          ["交互页面", "5"],
          ["设计稿", "2"],
          ["文档", "8"],
          ["组件", "4"],
        ]}
      />
      <PlanWidget steps={[{ text: "步骤一" }, { text: "步骤二", done: true }]} files={["a.tsx"]} />
      <ConfirmationWidget items={[{ label: "目标分区", value: "交互页面" }]} />
    </div>,
  );

  expect(screen.getByText("60 FPS")).toBeTruthy();
  expect(screen.getByText("92%")).toBeTruthy();
  expect(screen.getByText("进度 1/2（50%）")).toBeTruthy();
  fireEvent.click(screen.getByRole("checkbox", { name: "步骤 1：步骤一" }));
  expect(screen.getByText("进度 2/2（100%）")).toBeTruthy();
  expect(screen.getByText("目标分区")).toBeTruthy();

  const search = screen.getByRole("searchbox", { name: "筛选表格数据" });
  fireEvent.change(search, { target: { value: "设计稿" } });
  expect(screen.getByText("设计稿")).toBeTruthy();
  expect(screen.queryByText("文档")).toBeNull();
});
