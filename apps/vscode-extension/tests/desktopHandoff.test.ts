import assert from "node:assert/strict";
import { tmpdir } from "node:os";
import test from "node:test";
import { parseDesktopHandoff } from "../src/desktopHandoff";

const request = {
  requestId: "92c476c5-3eff-4181-bdf9-58bc20a231a9",
  workspaceRoot: tmpdir(),
  backendOrigin: "http://127.0.0.1:9345",
  changeId: "4400aa01-76c7-4fa7-b9f6-7688488a63a0",
};

test("accepts a desktop handoff with a loopback backend and valid scope", () => {
  assert.deepEqual(parseDesktopHandoff(JSON.stringify(request)), request);
});

test("ignores handoffs with a foreign server, modified origin or invalid scope", () => {
  for (const invalid of [
    { backendOrigin: "https://example.com:9345" },
    { backendOrigin: "http://127.0.0.1:9345/api" },
    { backendOrigin: "http://127.0.0.1:9345?x=1" },
    { changeId: "not-a-uuid" },
    { workspaceRoot: "relative" },
  ]) {
    assert.equal(parseDesktopHandoff(JSON.stringify({ ...request, ...invalid })), undefined);
  }
});
