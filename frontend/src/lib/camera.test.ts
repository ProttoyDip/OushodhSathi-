import assert from "node:assert/strict";
import { test } from "node:test";
import { hasCamera, opensNativeCamera } from "./camera.ts";

const ANDROID_EDGE = "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 Chrome/143.0.0.0 Mobile Safari/537.36 EdgA/143.0.0.0";
const WINDOWS_EDGE = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/143.0.0.0 Safari/537.36 Edg/143.0.0.0";
const IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Version/18.0 Mobile/15E148 Safari/604.1";
const MAC = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Version/18.0 Safari/605.1.15";

test("phones open their own camera; computers ignore capture and need the live preview", () => {
  assert.equal(opensNativeCamera(ANDROID_EDGE, 5), true);
  assert.equal(opensNativeCamera(IPHONE, 5), true);
  assert.equal(opensNativeCamera(MAC, 5), true); // an iPad says it is a Mac
  assert.equal(opensNativeCamera(MAC, 0), false);
  assert.equal(opensNativeCamera(WINDOWS_EDGE, 10), false); // a touch laptop still ignores capture
});

test("a camera is there only when the browser lists a video input", async () => {
  const devices = (...kinds: string[]) => ({ enumerateDevices: async () => kinds.map((kind) => ({ kind })) });
  assert.equal(await hasCamera(devices("audioinput", "videoinput")), true);
  assert.equal(await hasCamera(devices("audioinput")), false);
  assert.equal(await hasCamera(undefined), false); // no API at all (old browser, plain http)
  assert.equal(await hasCamera({ enumerateDevices: async () => { throw new Error("blocked"); } }), false);
});
