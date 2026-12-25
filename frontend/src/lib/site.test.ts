import { test } from "node:test";
import assert from "node:assert/strict";
import { demoSiteLink } from "./site.ts";

test("the pilot's judge link goes to the demo site and shows its host", () => {
  assert.deepEqual(demoSiteLink("https://oushodhsathi-demo.vercel.app/"),
    { href: "https://oushodhsathi-demo.vercel.app/", host: "oushodhsathi-demo.vercel.app" });
});

test("with no demo site set there is no link", () => {
  assert.equal(demoSiteLink(""), null);
  assert.equal(demoSiteLink("not a url"), null);
});
