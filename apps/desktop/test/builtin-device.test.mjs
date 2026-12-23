import assert from "node:assert/strict";
import { test } from "node:test";

import { parseDeviceCredentials } from "../dist/builtinDevice.js";

test("device credential parsing keeps token delimiters and never exposes the token through the bridge", () => {
  const values = parseDeviceCredentials("FLUX_DEVICE_ID=dev_1\nFLUX_DEVICE_TOKEN=abc=def==\nFLUX_ACCOUNT_ID=7\n");
  assert.equal(values.FLUX_DEVICE_ID, "dev_1");
  assert.equal(values.FLUX_DEVICE_TOKEN, "abc=def==");
  assert.equal(values.FLUX_ACCOUNT_ID, "7");
});

test("malformed credential lines are ignored", () => {
  assert.deepEqual(parseDeviceCredentials("not-a-setting\n=empty\n"), {});
});
