import { test } from "node:test";
import assert from "node:assert/strict";
import { fitWithin, MAX_SIDE } from "./shrinkPhoto.ts";

test("a big phone photo shrinks to 2000 px on its longest side, keeping its shape", () => {
  assert.deepEqual(fitWithin(4032, 3024), { w: 2000, h: 1500 });
  assert.deepEqual(fitWithin(3024, 4032), { w: 1500, h: 2000 });
});

test("a photo already small enough is never enlarged", () => {
  assert.deepEqual(fitWithin(1200, 900), { w: 1200, h: 900 });
  assert.deepEqual(fitWithin(MAX_SIDE, 10), { w: MAX_SIDE, h: 10 });
});

test("a very thin photo keeps at least one pixel", () => {
  assert.deepEqual(fitWithin(10000, 1), { w: 2000, h: 1 });
});
