import { strict as assert } from "node:assert";
import test from "node:test";
import { selectDesktopUpdate } from "../dist/updates.js";

const release = (version, assets, flags = {}) => {
  const tag = `desktop-v${version}`;
  return {
    tag_name: tag,
    draft: false,
    prerelease: false,
    assets: assets.map((name) => ({
      name, browser_download_url: `https://github.com/qiuli55/flux/releases/download/${tag}/${name}`,
    })),
    ...flags,
  };
};

test("chooses the newest stable installer for the running platform and arch", () => {
  const versions = [
    release("1.9.0", ["Flux-1.9.0-win-x64.exe"]),
    release("1.11.0", ["Flux-1.11.0-win-x64.exe"]),
    release("1.12.0", ["Flux-1.12.0-win-x64.exe"], { prerelease: true }),
    release("1.13.0", ["Flux-1.13.0-win-arm64.exe", "flux.apk"]),
    release("1.15.0", ["Flux-1.15.0-win-x64.exe"], { draft: true }),
  ];
  assert.deepEqual(selectDesktopUpdate(versions, "1.9.0", "win32", "x64"), {
    version: "1.11.0",
    url: "https://github.com/qiuli55/flux/releases/download/desktop-v1.11.0/Flux-1.11.0-win-x64.exe",
  });
  assert.equal(selectDesktopUpdate(versions, "1.11.0", "win32", "x64"), null);
});

test("rejects an installer link outside the expected GitHub release path", () => {
  const entry = release("2.0.0", ["Flux-2.0.0-win-x64.exe"]);
  entry.assets[0].browser_download_url = "https://example.invalid/Flux-2.0.0-win-x64.exe";
  assert.equal(selectDesktopUpdate([entry], "1.0.0", "win32", "x64"), null);
});
