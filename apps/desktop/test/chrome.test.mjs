import { strict as assert } from "node:assert";
import { test } from "node:test";
import { readFile } from "node:fs/promises";
import { chromeTheme, menuRequest, windowChrome } from "../dist/chrome.js";

test("Windows and Linux use native overlay buttons; macOS retains native chrome", () => {
  for (const platform of ["win32", "linux"]) {
    const options = windowChrome(platform);
    assert.equal(options.titleBarStyle, "hidden");
    assert.equal(options.titleBarOverlay.height, 40);
    assert.notEqual(options.frame, false);
  }
  assert.deepEqual(windowChrome("darwin"), {});
});
test("caption colors match both themes and reject arbitrary styling", () => {
  assert.equal(chromeTheme("light").color, "#edeae3");
  assert.equal(chromeTheme("dark").symbolColor, "#c6bfb3");
  for (const theme of [null, {}, "system", "#000"]) assert.throws(() => chromeTheme(theme));
});
test("native popup accepts only known menus and finite client coordinates", () => {
  for (const id of ["file", "edit", "view", "help"]) {
    assert.deepEqual(menuRequest(id, { x: -5, y: 1000 }, 900, 700), { id, x: 0, y: 700 });
  }
  assert.deepEqual(menuRequest("file", { x: 22.8, y: 39.5 }, 900, 700), { id: "file", x: 23, y: 40 });
  for (const point of [null, {}, { x: NaN, y: 0 }, { x: Infinity, y: 5 }, { x: "3", y: 4 }]) assert.throws(() => menuRequest("file", point, 900, 700));
  for (const id of ["quit", "__proto__", 0, null]) assert.throws(() => menuRequest(id, { x: 0, y: 0 }, 900, 700));
});
test("generated Windows icon contains seven sizes and PNG retains its master dimensions", async () => {
  const ico = await readFile(new URL("../resources/icons/flux.ico", import.meta.url));
  assert.equal(ico.readUInt16LE(2), 1);
  assert.equal(ico.readUInt16LE(4), 7);
  for (let i = 0; i < 7; i++) {
    const offset = ico.readUInt32LE(6 + i * 16 + 12);
    assert.equal(ico.subarray(offset + 1, offset + 4).toString(), "PNG");
  }
  const png = await readFile(new URL("../resources/icons/flux.png", import.meta.url));
  assert.equal(png.readUInt32BE(16), 512);
  assert.equal(png.readUInt32BE(20), 512);
});
