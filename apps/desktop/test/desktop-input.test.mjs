import { strict as assert } from "node:assert";
import { join } from "node:path";
import { test } from "node:test";

import { desktopInputCommand } from "../dist/desktopInput.js";

test("packaged desktop input uses the bundled flux-backend runtime", () => {
  const command = desktopInputCommand({
    packaged: true,
    resourcesPath: "/opt/Flux/resources",
    platform: "linux",
    desktopEntry: "/repo/backend/desktop_entry.py",
    python: "/repo/.venv/bin/python",
  });
  assert.equal(command.command, join("/opt/Flux/resources", "backend", "flux-backend"));
  assert.deepEqual(command.args, ["--desktop-input"]);

  const windows = desktopInputCommand({
    packaged: true,
    resourcesPath: "C:\\Apps\\Flux\\resources",
    platform: "win32",
    desktopEntry: "C:\\repo\\backend\\desktop_entry.py",
    python: "C:\\repo\\.venv\\Scripts\\python.exe",
  });
  assert.equal(windows.command, join("C:\\Apps\\Flux\\resources", "backend", "flux-backend.exe"));
  assert.deepEqual(windows.args, ["--desktop-input"]);
});

test("development desktop input runs the same entry with the repo Python", () => {
  const command = desktopInputCommand({
    packaged: false,
    resourcesPath: "/unused",
    platform: "linux",
    desktopEntry: "/repo/backend/desktop_entry.py",
    python: "/repo/.venv/bin/python",
  });
  assert.equal(command.command, "/repo/.venv/bin/python");
  assert.deepEqual(command.args, ["/repo/backend/desktop_entry.py", "--desktop-input"]);
});
