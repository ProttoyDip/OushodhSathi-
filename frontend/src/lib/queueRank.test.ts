import assert from "node:assert/strict";
import { test } from "node:test";
import { queueRank } from "./queueRank.ts";

const flag = (severity: string, code: string, level?: string) => ({ severity, code, triage: level ? { level } : undefined });
const sort = (rows: ReturnType<typeof flag>[]) => rows.map((f, i) => ({ f, i }))
  .sort((a, b) => queueRank(a.f, ["EXPIRED"]) - queueRank(b.f, ["EXPIRED"]) || a.i - b.i).map(({ f }) => f);

test("with a priority the server's order stands inside each colour", () => {
  const rows = [flag("red", "X", "high"), flag("amber", "BEERS_65", "high"), flag("amber", "KIDNEY_TEST_DUE", "medium"), flag("amber", "EXPIRED", "low")];
  assert.deepEqual(sort(rows), rows);
});

test("without a priority the role's own kinds of finding lead, and red is always first", () => {
  const [a, b, c] = [flag("amber", "BEERS_65"), flag("amber", "EXPIRED"), flag("red", "X")];
  assert.deepEqual(sort([a, b, c]), [c, b, a]);
});
