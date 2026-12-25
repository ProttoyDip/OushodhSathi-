import { test } from "node:test";
import assert from "node:assert/strict";
import { getOrWake, isWakingPage, waitAwake } from "./wake.ts";

const html = () => new Response("<!doctype html><title>Service waking up</title>", { status: 200, headers: { "content-type": "text/html; charset=utf-8" } });
const json = (body: unknown) => new Response(JSON.stringify(body), { headers: { "content-type": "application/json" } });
/** A clock that only moves when something sleeps. */
function clock() {
  let at = 0;
  return { now: () => at, sleep: async (ms: number) => { at += ms; } };
}

test("Render's HTML page (a 200) counts as a sleeping server, our JSON does not", () => {
  assert.equal(isWakingPage(html()), true);
  assert.equal(isWakingPage(json({ id: 1 })), false);
  assert.equal(isWakingPage(new Response(null, { status: 204 })), false);
});

test("asks every 5 s and resolves true when the API answers after 30 s", async () => {
  const c = clock();
  let asked = 0;
  assert.equal(await waitAwake(async () => { asked++; return c.now() >= 30_000; }, c), true);
  assert.equal(c.now(), 30_000);
  assert.equal(asked, 7); // at 0, 5, 10 ... 30 s
});

test("gives up after 120 s, so the page can offer Try again", async () => {
  const c = clock();
  assert.equal(await waitAwake(async () => false, c), false);
  assert.equal(c.now(), 120_000);
});

test("a request the sleeping server holds open is sent again once it wakes, without a reload", async () => {
  let sent = 0;
  const send = () => (++sent === 1 ? new Promise<Response>(() => {}) : Promise.resolve(json({ id: 1 })));
  const res = await getOrWake(send, { slowMs: 5, healthOk: async () => false, wake: async () => true });
  assert.deepEqual(await res?.json(), { id: 1 });
  assert.equal(sent, 2);
});

test("a slow answer from an awake server is waited for, never sent twice", async () => {
  let sent = 0;
  const send = () => { sent++; return new Promise<Response>((r) => setTimeout(() => r(json({ ok: 1 })), 30)); };
  const res = await getOrWake(send, { slowMs: 5, healthOk: async () => true, wake: async () => { throw new Error("not needed"); } });
  assert.deepEqual(await res?.json(), { ok: 1 });
  assert.equal(sent, 1);
});

test("null when the server never wakes; a failed first request still throws", async () => {
  assert.equal(await getOrWake(() => new Promise(() => {}), { slowMs: 5, healthOk: async () => false, wake: async () => false }), null);
  await assert.rejects(getOrWake(async () => { throw new Error("offline"); }, { slowMs: 5, healthOk: async () => false, wake: async () => true }), /offline/);
});
