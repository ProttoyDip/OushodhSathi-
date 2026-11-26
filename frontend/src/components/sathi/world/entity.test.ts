// Run: node --test src/components/sathi/world/entity.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { CLOTH_CONFIG, entityTargets, rms, WORLD_CONFIG } from "./entity.ts";

test("each row of the entity table", () => {
  const idle = entityTargets("idle");
  assert.deepEqual([idle.pulse, idle.spinRate, idle.brightness, idle.frozen], [0, 0.03, 1.2, false]);
  const think = entityTargets("thinking");
  assert.deepEqual([think.spinRate, think.gather, think.camZ, think.worldSpeed], [0.45, 0.08, 6.2, 1.6]);
  assert.ok(entityTargets("listening").brightness > idle.brightness, "listening: rim brighter");
  const med = entityTargets("medical");
  assert.deepEqual([med.spinRate, med.brightness, med.camZ], [0.015, 0.9, 7.6]);
  const err = entityTargets("error");
  assert.deepEqual([err.brightness, err.spinRate], [0.7, 0.01]);
  const em = entityTargets("emergency");
  assert.deepEqual([em.frozen, em.opacity, em.spinRate, em.worldSpeed], [true, 0.4, 0, 0]);
  assert.equal(entityTargets("still").frozen, true);
});

test("the configs keep the owner's values; the cloth only changes colours, speed, contrast and motes", () => {
  assert.equal(WORLD_CONFIG.bgColor, "#062334");
  assert.equal(WORLD_CONFIG.contrast, 2.98);
  assert.deepEqual([CLOTH_CONFIG.bgColor, CLOTH_CONFIG.speed, CLOTH_CONFIG.contrast, CLOTH_CONFIG.motes], ["#182C66", 0.15, 2.2, 0.03]);
  assert.equal(CLOTH_CONFIG.warp, WORLD_CONFIG.warp);
});

test("mic level is the RMS of the samples", () => {
  assert.equal(rms([]), 0);
  assert.equal(rms([0, 0, 0]), 0);
  assert.equal(rms([0.5, -0.5, 0.5, -0.5]), 0.5);
  assert.ok(Math.abs(rms([1, 0]) - Math.SQRT1_2) < 1e-12);
});
