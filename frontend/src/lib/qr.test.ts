import assert from "node:assert/strict";
import { test } from "node:test";
import { isDemoCode, photoSizes } from "./qr.ts";

test("a big photo is tried at three sizes, a small one once per different size", () => {
  assert.deepEqual(photoSizes(3200, 2400), [0.5, 0.25, 0.125]);
  assert.deepEqual(photoSizes(300, 200), [1]);
  assert.deepEqual(photoSizes(600, 800), [1, 0.5]);
});

test("only our own demo code is labelled, never a pack's link to the same site", () => {
  assert.equal(isDemoCode("https://www.squarepharma.com.bd/#oushodhsathi-demo"), true);
  assert.equal(isDemoCode("https://www.squarepharma.com.bd/"), false);
  assert.equal(isDemoCode("https://example.com/?x=#oushodhsathi-demo-2"), false);
});
