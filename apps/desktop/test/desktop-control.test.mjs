import { strict as assert } from "node:assert";
import { test } from "node:test";

import {
  AGENT_BROWSER_NO_SURFACE_MESSAGE,
  INPUT_ACTIONS,
  WINDOW_SHARE_UNSUPPORTED_FAILURE,
  WINDOW_SHARE_UNSUPPORTED_NOTE,
  assertInputAction,
  browserCommandFailure,
  clampPoint,
  cropBoxForRegion,
  filterShareSources,
  findShareDisplay,
  geometryForSource,
  planAgentBrowserPlacement,
  resolveShareRegion,
  selectShareSource,
  windowShareSupport,
} from "../dist/desktopControl.js";

const DISPLAYS = [
  { id: 1, label: "主屏", bounds: { x: 0, y: 0, width: 1920, height: 1080 }, scaleFactor: 1 },
  { id: 2, label: "副屏", bounds: { x: 1920, y: 0, width: 1280, height: 720 }, scaleFactor: 1 },
];
const SOURCES = [
  { id: "window:10", name: "编辑器", display_id: "" },
  { id: "window:11", name: "浏览器", display_id: "" },
  { id: "screen:1", name: "主屏", display_id: "1" },
  { id: "screen:2", name: "副屏", display_id: "2" },
];

const regionOf = (info) => resolveShareRegion(info);

test("agent coordinates are clamped inside the shared region", () => {
  assert.deepEqual(clampPoint(-50, -50, 800, 600), { x: 0, y: 0 });
  assert.deepEqual(clampPoint(9999, 9999, 800, 600), { x: 799, y: 599 });
  assert.deepEqual(clampPoint(10.6, 20.4, 800, 600), { x: 11, y: 20 });
  assert.throws(() => clampPoint(0, 0, 0, 600), /分享范围尺寸无效/);
  assert.throws(() => clampPoint(Number.NaN, 0, 800, 600), /坐标必须是有限数字/);
});

test("share regions must be explicit and never default to the whole desktop", () => {
  const region = resolveShareRegion({ kind: "screen", width: 1280, height: 720 });
  assert.equal(region.kind, "screen");
  assert.equal(region.width, 1280);
  assert.equal(region.height, 720);
  assert.equal(region.scale_factor, 1);

  assert.throws(() => resolveShareRegion({ kind: "window", width: 0, height: 100 }), /宽高/);
  assert.throws(() => resolveShareRegion({ kind: "desktop", width: 10, height: 10 }), /分享类型/);
  assert.throws(
    () => resolveShareRegion({ kind: "screen", width: 10, height: 10, scale_factor: 0 }),
    /缩放/,
  );
});

test("screenshot source is matched by source_id, never by first source", () => {
  const region = regionOf({
    source_id: "window:11",
    kind: "window",
    label: "浏览器",
    width: 800,
    height: 600,
  });
  assert.equal(selectShareSource(SOURCES, region, DISPLAYS).id, "window:11");

  const missing = regionOf({ source_id: "window:99", kind: "window", width: 10, height: 10 });
  assert.throws(
    () => selectShareSource(SOURCES, missing, DISPLAYS),
    /被分享的窗口或屏幕已不存在/,
  );
});

test("screenshot falls back to title / display when the picker omits source_id", () => {
  const windowRegion = regionOf({ kind: "window", label: "浏览器", width: 800, height: 600 });
  assert.equal(selectShareSource(SOURCES, windowRegion, DISPLAYS).id, "window:11");

  const noTitle = regionOf({ kind: "window", label: "", width: 800, height: 600 });
  assert.throws(() => selectShareSource(SOURCES, noTitle, DISPLAYS), /无法确定被分享的窗口/);

  const screenRegion = regionOf({
    kind: "screen",
    x: 1920,
    y: 0,
    width: 1280,
    height: 720,
  });
  assert.equal(selectShareSource(SOURCES, screenRegion, DISPLAYS).id, "screen:2");
  assert.equal(findShareDisplay(screenRegion, DISPLAYS)?.id, 2);

  const unknownScreen = regionOf({ kind: "screen", x: 5, y: 5, width: 10, height: 10 });
  assert.throws(() => selectShareSource(SOURCES, unknownScreen, DISPLAYS), /无法确定被分享的屏幕/);
});

test("screenshot crop follows the shared region and refuses out-of-range captures", () => {
  const windowRegion = regionOf({ kind: "window", label: "浏览器", width: 800, height: 600 });
  const windowSource = SOURCES.find((source) => source.id === "window:11");
  const windowGeometry = geometryForSource(windowSource, windowRegion, DISPLAYS);
  assert.deepEqual(cropBoxForRegion(windowRegion, windowGeometry, { width: 1600, height: 1200 }), {
    x: 0,
    y: 0,
    width: 1600,
    height: 1200,
  });

  const hidpiDisplays = [
    { id: 1, label: "主屏", bounds: { x: 0, y: 0, width: 1920, height: 1080 }, scaleFactor: 2 },
  ];
  const screenRegion = regionOf({
    source_id: "screen:1",
    kind: "region",
    x: 100,
    y: 50,
    width: 400,
    height: 200,
    scale_factor: 2,
  });
  const screenSource = SOURCES.find((source) => source.id === "screen:1");
  const screenGeometry = geometryForSource(screenSource, screenRegion, hidpiDisplays);
  // 显示器 1 在原点、2 倍缩放：范围物理像素从 (200,100) 起，裁剪 800x400。
  assert.deepEqual(cropBoxForRegion(screenRegion, screenGeometry, { width: 3840, height: 2160 }), {
    x: 200,
    y: 100,
    width: 800,
    height: 400,
  });

  const outside = regionOf({
    source_id: "screen:1",
    kind: "region",
    x: 1900,
    y: 0,
    width: 400,
    height: 200,
    scale_factor: 2,
  });
  assert.throws(
    () => cropBoxForRegion(outside, screenGeometry, { width: 3840, height: 2160 }),
    /分享范围不在被分享的窗口或屏幕内/,
  );
});

test("desktop input actions are whitelisted", () => {
  assert.equal(INPUT_ACTIONS.has("click"), true);
  assert.equal(INPUT_ACTIONS.has("screenshot"), false);
  for (const action of ["click", "type", "key", "scroll"]) {
    assert.doesNotThrow(() => assertInputAction(action));
  }
  for (const action of ["exec", "evaluate", "", null]) {
    assert.throws(() => assertInputAction(action), /未知的桌面输入动作/);
  }
});

test("window sharing is reliable on Windows / X11, not on macOS or pure Wayland", () => {
  assert.deepEqual(windowShareSupport({ platform: "win32" }), { supported: true, reason: "" });
  // macOS 还没有可靠的窗口定位：不能提供「窗口」选项，否则用户选了必然失败。
  for (const platform of ["darwin", "macos"]) {
    const mac = windowShareSupport({ platform });
    assert.equal(mac.supported, false);
    assert.match(mac.reason, /当前环境无法单独分享窗口/);
    assert.match(mac.reason, /macOS/);
  }
  // 其它没有窗口定位实现的平台同样不能假装支持。
  assert.equal(windowShareSupport({ platform: "freebsd" }).supported, false);
  assert.equal(
    windowShareSupport({ platform: "linux", display: ":0", sessionType: "x11" }).supported,
    true,
  );
  // XWayland 会话仍有 DISPLAY，能定位 X11 窗口。
  assert.equal(
    windowShareSupport({
      platform: "linux",
      display: ":0",
      waylandDisplay: "wayland-0",
      sessionType: "wayland",
    }).supported,
    true,
  );

  const pureWayland = windowShareSupport({
    platform: "linux",
    waylandDisplay: "wayland-0",
    sessionType: "wayland",
  });
  assert.equal(pureWayland.supported, false);
  assert.match(pureWayland.reason, /当前环境无法单独分享窗口/);

  const noDisplay = windowShareSupport({ platform: "linux" });
  assert.equal(noDisplay.supported, false);
  assert.equal(noDisplay.reason, WINDOW_SHARE_UNSUPPORTED_NOTE);
});

test("share sources drop windows when they cannot be located, and the failure stops", () => {
  const sources = [
    { id: "window:1", name: "编辑器" },
    { id: "screen:1", name: "主屏" },
    { id: "screen:2", name: "副屏" },
  ];
  assert.deepEqual(
    filterShareSources(sources, false).map((source) => source.id),
    ["screen:1", "screen:2"],
  );
  assert.deepEqual(filterShareSources(sources, true), sources);
  // 失败文案只说停止，绝不提「改成分享整个桌面」。
  assert.match(WINDOW_SHARE_UNSUPPORTED_FAILURE, /已停止本次操作/);
  assert.match(WINDOW_SHARE_UNSUPPORTED_FAILURE, /不会改为分享整个桌面/);
});

test("agent browser stays in the sidebar when visible, otherwise pops a window", () => {
  const sidebar = { x: 10, y: 20, width: 400, height: 700 };
  assert.deepEqual(
    planAgentBrowserPlacement({ sidebarBounds: sidebar, canCreateWindow: true }),
    { mode: "sidebar", bounds: sidebar },
  );
  assert.deepEqual(
    planAgentBrowserPlacement({ sidebarBounds: null, canCreateWindow: true }),
    { mode: "window" },
  );
  // 侧栏看不到又不能弹窗时必须拒绝，不能偷偷叠到别的页面继续操作。
  const rejected = planAgentBrowserPlacement({ sidebarBounds: null, canCreateWindow: false });
  assert.equal(rejected.mode, "reject");
  assert.equal(rejected.message, AGENT_BROWSER_NO_SURFACE_MESSAGE);
  assert.match(rejected.message, /已停止本次操作/);
  // 尺寸为 0 的「伪可见」区域不算侧栏可见。
  assert.deepEqual(
    planAgentBrowserPlacement({
      sidebarBounds: { x: 0, y: 0, width: 0, height: 700 },
      canCreateWindow: true,
    }),
    { mode: "window" },
  );
  // 已经在独立窗口的会话：侧栏 bounds 变空也必须保持窗口，不能先隐藏。
  assert.deepEqual(
    planAgentBrowserPlacement({ sidebarBounds: null, canCreateWindow: false, hasWindow: true }),
    { mode: "window" },
  );
  // 绝不能返回「隐藏」这种模式；弹不出窗口只能拒绝。
  assert.deepEqual(
    planAgentBrowserPlacement({ sidebarBounds: null, canCreateWindow: false, hasWindow: false }),
    { mode: "reject", message: AGENT_BROWSER_NO_SURFACE_MESSAGE },
  );
});

test("a failed pop-out blocks later browser commands until close", () => {
  const failure = AGENT_BROWSER_NO_SURFACE_MESSAGE;
  assert.equal(browserCommandFailure("browser.navigate", failure), failure);
  assert.equal(browserCommandFailure("browser.click", failure), failure);
  // browser.close 必须仍能清理失败标记。
  assert.equal(browserCommandFailure("browser.close", failure), null);
  // 没有失败标记时不拦截任何命令。
  assert.equal(browserCommandFailure("browser.navigate", null), null);
  assert.equal(browserCommandFailure("browser.close", undefined), null);
});
