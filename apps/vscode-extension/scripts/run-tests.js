#!/usr/bin/env node
"use strict";

/**
 * 自动发现并运行 `.test-dist/tests` 下全部编译后的测试文件。
 *
 * 不写死文件名，也不依赖 shell 的 glob 展开（Windows 的 cmd 不会展开 `*`）。
 */

const { readdirSync } = require("node:fs");
const { join } = require("node:path");
const { spawnSync } = require("node:child_process");

const testsDir = join(__dirname, "..", ".test-dist", "tests");

let files;
try {
  files = readdirSync(testsDir)
    .filter((name) => name.endsWith(".test.js"))
    .sort();
} catch (error) {
  console.error(`找不到编译后的测试目录：${testsDir}`);
  console.error(String(error));
  process.exit(1);
}

if (files.length === 0) {
  console.error(`测试目录里没有 *.test.js：${testsDir}`);
  process.exit(1);
}

const result = spawnSync(
  process.execPath,
  ["--test", ...files.map((name) => join(testsDir, name))],
  { stdio: "inherit" }
);

if (result.error) {
  console.error(String(result.error));
  process.exit(1);
}
process.exit(result.status === null ? 1 : result.status);
