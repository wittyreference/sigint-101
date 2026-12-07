// ABOUTME: Verifies the retired law-sort panel can no longer be loaded by the kiosk.
// ABOUTME: Guard the asset directly without importing a module that must be absent.

const test = require("node:test");
const assert = require("node:assert/strict");
const { existsSync } = require("node:fs");
const { join } = require("node:path");

test("the retired law-sort panel is not shipped", () => {
  assert.equal(existsSync(join(__dirname, "../sigint101/static/card-sort.js")), false,
    "the former law-sort script is still shipped");
});
