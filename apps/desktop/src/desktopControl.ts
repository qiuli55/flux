/**
 * 桌面控制的纯逻辑：分享范围、坐标夹紧、可执行动作白名单。
 * 真正的输入注入在 resources/desktop_input.py（本机 ctypes），这里不启动 GUI。
 */

export interface ShareRegion {
  source_id: string;
  kind: "window" | "screen" | "region";
  x: number;
  y: number;
  width: number;
  height: number;
  scale_factor: number;
  label: string;
}

export interface ShareInfo {
  granted?: boolean;
  message?: string;
  source_id?: string;
  kind?: string;
  x?: number;
  y?: number;
  width?: number;
  height?: number;
  scale_factor?: number;
  label?: string;
}

const KINDS = new Set(["window", "screen", "region"]);
export const INPUT_ACTIONS = new Set(["click", "type", "key", "scroll"]);

/** 把 Agent 的相对坐标夹到分享范围内；越界只会被夹紧，不会落到范围外。 */
export function clampPoint(
  x: unknown,
  y: unknown,
  width: number,
  height: number,
): { x: number; y: number } {
  if (!Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) {
    throw new Error("分享范围尺寸无效");
  }
  const nx = Number(x);
  const ny = Number(y);
  if (!Number.isFinite(nx) || !Number.isFinite(ny)) throw new Error("坐标必须是有限数字");
  return {
    x: Math.min(Math.max(0, Math.round(nx)), Math.floor(width) - 1),
    y: Math.min(Math.max(0, Math.round(ny)), Math.floor(height) - 1),
  };
}

/** 校验并规整桌面端回传的分享范围；不完整时拒绝，绝不默认整屏。 */
export function resolveShareRegion(info: ShareInfo): ShareRegion {
  const kind = String(info.kind ?? "").trim();
  if (!KINDS.has(kind)) throw new Error("分享类型无效：只支持窗口 / 屏幕 / 区域");
  const width = Math.round(Number(info.width ?? 0));
  const height = Math.round(Number(info.height ?? 0));
  if (!Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0) {
    throw new Error("分享范围宽高必须大于 0");
  }
  const scale = Number(info.scale_factor ?? 1);
  if (!Number.isFinite(scale) || scale <= 0) throw new Error("分享范围缩放比例无效");
  return {
    source_id: String(info.source_id ?? ""),
    kind: kind as ShareRegion["kind"],
    x: Math.round(Number(info.x ?? 0)) || 0,
    y: Math.round(Number(info.y ?? 0)) || 0,
    width,
    height,
    scale_factor: scale,
    label: String(info.label ?? ""),
  };
}

/** 输入命令只允许白名单动作，避免把桌面通道变成任意脚本执行。 */
export function assertInputAction(action: unknown): asserts action is string {
  if (typeof action !== "string" || !INPUT_ACTIONS.has(action)) {
    throw new Error(`未知的桌面输入动作：${String(action)}`);
  }
}

/* ---------------- 桌面截图：源匹配与裁剪 ---------------- */

/** 采集源里截图所需的最小字段（与 Electron DesktopCapturerSource 结构兼容）。 */
export interface CaptureSourceLike {
  id: string;
  name?: string;
  display_id?: string;
}

/** 显示器信息里截图所需的最小字段（与 Electron Display 结构兼容）。 */
export interface DisplayLike {
  id: number | string;
  label?: string;
  bounds: { x: number; y: number; width: number; height: number };
  scaleFactor: number;
}

export interface CropBox {
  x: number;
  y: number;
  width: number;
  height: number;
}

/** 分享范围所在显示器：屏幕按范围精确匹配，区域按包含关系匹配；窗口不参与。 */
export function findShareDisplay(
  region: ShareRegion,
  displays: DisplayLike[],
): DisplayLike | undefined {
  if (region.kind === "window") return undefined;
  const exact = displays.filter(
    (display) =>
      display.bounds.x === region.x &&
      display.bounds.y === region.y &&
      display.bounds.width === region.width &&
      display.bounds.height === region.height,
  );
  if (exact.length === 1) return exact[0];
  if (region.kind === "region") {
    const containing = displays.filter(
      (display) =>
        region.x >= display.bounds.x &&
        region.y >= display.bounds.y &&
        region.x + region.width <= display.bounds.x + display.bounds.width &&
        region.y + region.height <= display.bounds.y + display.bounds.height,
    );
    if (containing.length === 1) return containing[0];
  }
  return undefined;
}

/**
 * 选出与分享范围精确对应的采集源：优先 source_id，其次按窗口标题 / 显示器。
 * 匹配不到或不唯一时抛错，绝不拿别的窗口 / 屏幕冒充成功结果。
 */
export function selectShareSource<T extends CaptureSourceLike>(
  sources: T[],
  region: ShareRegion,
  displays: DisplayLike[],
): T {
  if (region.source_id) {
    const exact = sources.find((source) => source.id === region.source_id);
    if (!exact) throw new Error("被分享的窗口或屏幕已不存在，桌面截图未完成。");
    return exact;
  }
  const label = region.label.trim();
  if (region.kind === "window") {
    if (!label) throw new Error("无法确定被分享的窗口，桌面截图未完成。");
    const matches = sources.filter(
      (source) => source.id.startsWith("window:") && source.name?.trim() === label,
    );
    if (matches.length !== 1) throw new Error("无法确定被分享的窗口，桌面截图未完成。");
    return matches[0];
  }
  const display = findShareDisplay(region, displays);
  const screens = sources.filter((source) => source.id.startsWith("screen:"));
  const byDisplay = display
    ? screens.filter(
        (source) => source.display_id && String(source.display_id) === String(display.id),
      )
    : [];
  const candidates = byDisplay.length
    ? byDisplay
    : label
      ? screens.filter((source) => source.name?.trim() === label)
      : [];
  if (candidates.length !== 1) throw new Error("无法确定被分享的屏幕，桌面截图未完成。");
  return candidates[0];
}

function sourceGeometryForDisplay(display: DisplayLike): SourceGeometry {
  return {
    originX: display.bounds.x,
    originY: display.bounds.y,
    width: display.bounds.width,
    height: display.bounds.height,
    scaleFactor: display.scaleFactor,
  };
}

/** 采集源在桌面坐标系中的逻辑范围与缩放；窗口以自身为原点。 */
export interface SourceGeometry {
  originX: number;
  originY: number;
  width: number;
  height: number;
  scaleFactor: number;
}

/**
 * 计算分享范围在采集源缩略图中的裁剪矩形（缩略图像素）。
 * 范围越出源时抛错，而不是悄悄截一张别处的图。
 */
export function cropBoxForRegion(
  region: ShareRegion,
  geometry: SourceGeometry,
  thumbnail: { width: number; height: number },
): CropBox {
  const thumbW = Math.round(thumbnail.width);
  const thumbH = Math.round(thumbnail.height);
  if (!(thumbW > 0) || !(thumbH > 0)) {
    throw new Error("桌面截图失败，采集源没有可用画面。");
  }
  const sourceW = geometry.width * geometry.scaleFactor;
  const sourceH = geometry.height * geometry.scaleFactor;
  if (!(sourceW > 0) || !(sourceH > 0)) {
    throw new Error("桌面截图失败，分享范围无效。");
  }
  const relX = (region.x - geometry.originX) * geometry.scaleFactor;
  const relY = (region.y - geometry.originY) * geometry.scaleFactor;
  const relW = region.width * geometry.scaleFactor;
  const relH = region.height * geometry.scaleFactor;
  const tolerance = 2;
  if (
    relX < -tolerance ||
    relY < -tolerance ||
    relX + relW > sourceW + tolerance ||
    relY + relH > sourceH + tolerance
  ) {
    throw new Error("分享范围不在被分享的窗口或屏幕内，桌面截图未完成。");
  }
  const scaleX = thumbW / sourceW;
  const scaleY = thumbH / sourceH;
  const x = Math.min(thumbW - 1, Math.max(0, Math.round(relX * scaleX)));
  const y = Math.min(thumbH - 1, Math.max(0, Math.round(relY * scaleY)));
  return {
    x,
    y,
    width: Math.max(1, Math.min(thumbW - x, Math.round(relW * scaleX))),
    height: Math.max(1, Math.min(thumbH - y, Math.round(relH * scaleY))),
  };
}

/** 决定采集源在桌面坐标系里的范围：屏幕取所属显示器，窗口取分享范围本身。 */
export function geometryForSource(
  source: CaptureSourceLike,
  region: ShareRegion,
  displays: DisplayLike[],
): SourceGeometry {
  if (source.id.startsWith("screen:")) {
    const owner =
      displays.find(
        (display) =>
          source.display_id != null && String(display.id) === String(source.display_id),
      ) ?? findShareDisplay(region, displays);
    if (!owner) throw new Error("无法确定被分享的屏幕范围，桌面截图未完成。");
    return sourceGeometryForDisplay(owner);
  }
  return {
    originX: 0,
    originY: 0,
    width: region.width,
    height: region.height,
    scaleFactor: region.scale_factor,
  };
}
