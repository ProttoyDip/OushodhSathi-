// Run: node --test src/lib/sathiGaze.test.ts (Node 22.18+ strips the types itself; no test runner needed)
import { test } from "node:test";
import assert from "node:assert/strict";
import { gazeFor, sathiState } from "./sathiGaze.ts";

test("every state has its gaze; idle follows the pointer", () => {
  assert.equal(gazeFor("idle"), null);
  assert.deepEqual(gazeFor("attentive"), { x: 0, y: 0 });
  assert.ok(gazeFor("typing")!.y > 0.5, "typing looks down at the box");
  assert.ok(gazeFor("thinking")!.y < 0, "thinking looks up");
  assert.ok(gazeFor("listening")!.x > 0 && gazeFor("listening")!.y > 0, "listening looks to the mic, bottom right");
  assert.ok(gazeFor("error")!.y > 0 && gazeFor("error")!.y < gazeFor("typing")!.y, "error looks only slightly down");
});

test("the chat's flags map to one state, recording first", () => {
  const none = { recording: false, busy: false, transcribing: false, error: false, typing: false, attentive: false };
  assert.equal(sathiState(none), "idle");
  assert.equal(sathiState({ ...none, recording: true, busy: true }), "listening");
  assert.equal(sathiState({ ...none, transcribing: true, typing: true }), "thinking");
  assert.equal(sathiState({ ...none, error: true, typing: true }), "error");
  assert.equal(sathiState({ ...none, typing: true, attentive: true }), "typing");
  assert.equal(sathiState({ ...none, attentive: true }), "attentive");
});
