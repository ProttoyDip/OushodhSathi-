import { test } from "node:test";
import assert from "node:assert/strict";
import { isAwake } from "./healthBody.ts";

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });

test("the API is awake only when /health answers JSON with status ok", async () => {
  assert.equal(await isAwake(json({ status: "ok", demo_mode: true })), true);
});

test("Render's HTML loading page (a 200) is not awake", async () => {
  const html = new Response("<!doctype html><title>Service waking up</title>", { status: 200, headers: { "content-type": "text/html" } });
  assert.equal(await isAwake(html), false);
});

test("other JSON, or an error status, is not awake", async () => {
  assert.equal(await isAwake(json({ status: "starting" })), false);
  assert.equal(await isAwake(json({ status: "ok" }, 503)), false);
  assert.equal(await isAwake(json(null)), false);
});
