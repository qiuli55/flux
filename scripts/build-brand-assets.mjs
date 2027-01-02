/** Regenerate OS icons from the only editable SVG. Uses the existing browser/test dependency. */
import { access, mkdir, readFile, writeFile } from "node:fs/promises";
import { createRequire } from "node:module";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const requireDesktop = createRequire(join(root, "apps/desktop/package.json"));
const { chromium } = requireDesktop("playwright-core");
const candidates = [process.env.FLUX_BRAND_BROWSER, process.env.FLUX_SMOKE_BROWSER,
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/usr/bin/chromium", "/usr/bin/chromium-browser", "/usr/bin/google-chrome"].filter(Boolean);
let executablePath;
for (const candidate of candidates) {
  try { await access(candidate); executablePath = candidate; break; } catch {}
}
if (!executablePath) throw new Error("Set FLUX_BRAND_BROWSER to an installed Chromium/Chrome/Edge executable.");
const svg = await readFile(join(root, "apps/web-dashboard/public/brand/flux-mark.svg"), "utf8");
const output = join(root, "apps/desktop/resources/icons");
// electron-builder resolves a Linux icon directory by the `<size>x<size>.png` file names,
// so the multi-size set lives apart from flux.png / flux.ico / flux.icns.
const linuxOutput = join(output, "linux");
await mkdir(linuxOutput, { recursive: true });
const browser = await chromium.launch({ executablePath, headless: true });
const images = new Map();
try {
  const page = await browser.newPage();
  for (const size of [16, 24, 32, 48, 64, 128, 256, 512, 1024]) {
    const data = await page.evaluate(async ({ svg, size }) => {
      const image = new Image();
      image.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
      await image.decode();
      const canvas = document.createElement("canvas");
      canvas.width = canvas.height = size;
      canvas.getContext("2d").drawImage(image, 0, 0, size, size);
      return canvas.toDataURL("image/png").split(",")[1];
    }, { svg, size });
    images.set(size, Buffer.from(data, "base64"));
  }
} finally { await browser.close(); }

const icoSizes = [16, 24, 32, 48, 64, 128, 256];
const icoHeader = Buffer.alloc(6 + 16 * icoSizes.length);
icoHeader.writeUInt16LE(1, 2);
icoHeader.writeUInt16LE(icoSizes.length, 4);
let offset = icoHeader.length;
icoSizes.forEach((size, index) => {
  const entry = 6 + index * 16;
  icoHeader[entry] = icoHeader[entry + 1] = size === 256 ? 0 : size;
  icoHeader.writeUInt16LE(1, entry + 4);
  icoHeader.writeUInt16LE(32, entry + 6);
  icoHeader.writeUInt32LE(images.get(size).length, entry + 8);
  icoHeader.writeUInt32LE(offset, entry + 12);
  offset += images.get(size).length;
});
const ico = Buffer.concat([icoHeader, ...icoSizes.map((size) => images.get(size))]);
await writeFile(join(output, "flux.ico"), ico);
await writeFile(join(output, "flux.png"), images.get(512));
for (const size of [16, 24, 32, 48, 64, 128, 256, 512]) {
  await writeFile(join(linuxOutput, `${size}x${size}.png`), images.get(size));
}
const icnsEntries = [[16, "icp4"], [32, "icp5"], [64, "icp6"], [128, "ic07"], [256, "ic08"], [512, "ic09"], [1024, "ic10"]].map(([size, type]) => {
  const header = Buffer.alloc(8);
  header.write(type, 0, "ascii"); header.writeUInt32BE(images.get(size).length + 8, 4);
  return Buffer.concat([header, images.get(size)]);
});
const icnsHeader = Buffer.alloc(8);
icnsHeader.write("icns", 0, "ascii");
icnsHeader.writeUInt32BE(8 + icnsEntries.reduce((total, entry) => total + entry.length, 0), 4);
await writeFile(join(output, "flux.icns"), Buffer.concat([icnsHeader, ...icnsEntries]));
await writeFile(join(root, "apps/desktop-avalonia/Assets/flux.ico"), ico);
await writeFile(join(root, "apps/desktop-avalonia/Assets/flux.png"), images.get(128));
await writeFile(join(root, "apps/vscode-extension/media/flux.svg"), svg);
// Code - OSS tints the activity bar's SVG as an alpha mask.
await writeFile(join(root, "apps/vscode-extension/media/flux-activity.svg"), svg.replace(/^  <rect\b[^\n]*\n/m, ""));
console.log("Generated Flux PNG / multi-resolution ICO / ICNS / Linux icon set from brand/flux-mark.svg");
