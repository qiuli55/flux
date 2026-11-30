import { strict as assert } from "node:assert";
import { readFile, readdir } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import { test } from "node:test";

const nativeRoot = new URL("../../desktop-avalonia/", import.meta.url);
const tokens = await readFile(
  new URL("../../web-dashboard/src/styles/tokens.css", import.meta.url),
  "utf8",
);
const resources = await readFile(new URL("App.axaml", nativeRoot), "utf8");
const roles = {
  Accent: ["accent", "TnAccent"],
  Info: ["info", "TnInfo"],
  Success: ["success", "TnSuccess"],
  Warning: ["warn", "TnWarn"],
  Danger: ["danger", "TnDanger"],
  Text: ["text", "TnText"],
  TextSecondary: ["text-2", "TnText2"],
  Muted: ["text-3", "TnText3"],
  LineStrong: ["line-strong", "TnLineStrong"],
  SuccessSoft: ["success-soft", "TnSuccessSoft"],
  DangerSoft: ["danger-soft", "TnDangerSoft"],
};

test("retained native brushes and resources match the shared light palette", async () => {
  const palette = await readFile(
    new URL("Services/UiPalette.cs", nativeRoot),
    "utf8",
  );
  for (const [role, [token, resource]] of Object.entries(roles)) {
    const expected = tokens
      .match(new RegExp(`--tn-${token}:\\s*(#[0-9a-f]{6});`, "i"))?.[1]
      .toLowerCase();
    assert.ok(expected, `Missing shared token ${token}`);
    assert.equal(
      palette
        .match(new RegExp(`${role} = Brush\\("(#[0-9a-f]{6})"\\)`, "i"))?.[1]
        .toLowerCase(),
      expected,
      role,
    );
    assert.equal(
      resources
        .match(
          new RegExp(`x:Key="${resource}" Color="(#[0-9a-f]{6})"`, "i"),
        )?.[1]
        .toLowerCase(),
      expected,
      resource,
    );
  }
});

test("native view models do not retain dark-only hardcoded colors", async () => {
  const directory = new URL("ViewModels/", nativeRoot);
  for (const file of await readdir(directory)) {
    if (!file.endsWith(".cs")) continue;
    const contents = await readFile(new URL(file, directory), "utf8");
    assert.equal(
      /#[0-9a-f]{6}\b/i.test(contents),
      false,
      fileURLToPath(new URL(file, directory)),
    );
  }
});
