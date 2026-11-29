/**
 * `desktopCore` 的单测：只测纯路径解析，不 import `vscode`。
 *
 * 关键契约与 apps/desktop-avalonia/Services/IdeLauncher.cs 对齐：
 * IDE 安装目录的上一级放 Flux.Desktop(.exe)，PATH 兜底，FLUX_DESKTOP_PATH 优先。
 */

import test from "node:test";
import assert from "node:assert/strict";

import {
  desktopCandidates,
  desktopExecutableName,
  findDesktopExecutable,
  ideDirFromExtensionPath,
} from "../src/desktopCore";

test("desktopExecutableName 按平台返回桌面端文件名", () => {
  assert.equal(desktopExecutableName("win32"), "Flux.Desktop.exe");
  assert.equal(desktopExecutableName("linux"), "Flux.Desktop");
  assert.equal(desktopExecutableName("darwin"), "Flux.Desktop");
});

test("ideDirFromExtensionPath 从 <ide>/extensions/<ext> 回到 <ide>", () => {
  assert.equal(
    ideDirFromExtensionPath("C:\\Flux\\ide\\flux-ide\\extensions\\flux.flux-vscode-0.1.0", "win32"),
    "C:\\Flux\\ide\\flux-ide"
  );
  assert.equal(
    ideDirFromExtensionPath("/opt/flux-ide/extensions/flux.flux-vscode-0.1.0", "linux"),
    "/opt/flux-ide"
  );
});

test("Windows：桌面端优先在 IDE 上一级，其次 PATH", () => {
  const candidates = desktopCandidates({
    platform: "win32",
    ideDir: "C:\\Apps\\flux-ide",
    pathEnv: "C:\\Tools;C:\\Apps",
    exists: () => false,
  });
  assert.deepEqual(candidates, [
    "C:\\Apps\\Flux.Desktop.exe",
    "C:\\Tools\\Flux.Desktop.exe",
    "C:\\Apps\\Flux.Desktop.exe",
  ].filter((value, index, all) => all.indexOf(value) === index));
});

test("Linux：FLUX_DESKTOP_PATH 覆盖最先命中", () => {
  const hit = "/home/me/flux/Flux.Desktop";
  const found = findDesktopExecutable({
    platform: "linux",
    ideDir: "/opt/flux-ide",
    override: hit,
    pathEnv: "/usr/local/bin:/usr/bin",
    exists: (candidate) => candidate === hit,
  });
  assert.equal(found, hit);
});

test("找不到时返回 null，不抛异常", () => {
  const found = findDesktopExecutable({
    platform: "linux",
    ideDir: "/opt/flux-ide",
    pathEnv: "/usr/bin",
    exists: () => false,
  });
  assert.equal(found, null);
});

test("PATH 中的相对条目被跳过，绝对路径仍保留", () => {
  const candidates = desktopCandidates({
    platform: "linux",
    ideDir: "",
    pathEnv: ".:bin:relative/dir:/opt/flux/bin:/usr/local/bin",
    exists: () => false,
  });
  assert.deepEqual(candidates, [
    "/opt/flux/bin/Flux.Desktop",
    "/usr/local/bin/Flux.Desktop",
  ]);

  const windows = desktopCandidates({
    platform: "win32",
    ideDir: "",
    pathEnv: "bin;.\\tools;C:\\Flux\\bin",
    exists: () => false,
  });
  assert.deepEqual(windows, ["C:\\Flux\\bin\\Flux.Desktop.exe"]);
});

test("空 PATH 与空覆盖不会产生空候选", () => {
  const candidates = desktopCandidates({
    platform: "linux",
    ideDir: "",
    override: "   ",
    pathEnv: "::",
    exists: () => false,
  });
  assert.deepEqual(candidates, []);
});
