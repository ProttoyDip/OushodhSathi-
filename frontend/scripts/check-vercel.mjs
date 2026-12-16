// npm run check:vercel — checks vercel.ts the way a Vercel deployment does, before a push.
// 1. Compile vercel.ts and validate it against Vercel's published schema (https://openapi.vercel.sh/vercel.json),
//    printing every error (Vercel prints only one, often from the wrong anyOf branch).
// 2. Run `vercel build` in a throwaway worktree outside the repo with dummy env values. Skipped with --schema-only,
//    and on Windows without symlink rights (the CLI's builder install needs them).
import { execFileSync } from "node:child_process";
import { mkdtempSync, mkdirSync, readFileSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const require = createRequire(import.meta.url);
const ts = require("typescript");
const Ajv = require("ajv");

const FRONTEND = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const VERCEL_CLI = "vercel@69.2.0";
const DUMMY_ENV = { API_ORIGIN: "https://api.example.com", ORIGIN_SECRET: "dummy-origin-secret", NEXT_PUBLIC_API_URL: "/api" };

async function compiledConfig() {
  const src = readFileSync(join(FRONTEND, "vercel.ts"), "utf8");
  const js = ts.transpileModule(src, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
  const dir = join(FRONTEND, "node_modules", ".cache", "check-vercel"); // inside node_modules so @vercel/config resolves
  mkdirSync(dir, { recursive: true });
  const file = join(dir, `vercel-${Date.now()}.mjs`);
  writeFileSync(file, js);
  try {
    return (await import(pathToFileURL(file).href)).config;
  } finally {
    rmSync(file, { force: true });
  }
}

async function schemaErrors(config) {
  const res = await fetch("https://openapi.vercel.sh/vercel.json");
  if (!res.ok) throw new Error(`could not fetch Vercel's schema: HTTP ${res.status}`);
  const schema = await res.json();
  delete schema.$schema;
  const validate = new Ajv({ allErrors: true, unknownFormats: "ignore" }).compile(schema);
  return validate(config) ? [] : validate.errors.map((e) => `${e.dataPath || "(root)"} ${e.message} ${JSON.stringify(e.params)}`);
}

// What the published schema misses: Vercel's deployment rejected a transform route that also had `headers`
// ("routes[0] should NOT have additional property headers", Dec 2026), and the proxy must send the origin secret.
function projectErrors(config) {
  const errors = [];
  const routes = config.routes ?? [];
  routes.forEach((r, i) => {
    if (r.transforms && r.headers) errors.push(`routes[${i}] has both transforms and headers (Vercel rejects this)`);
  });
  const api = routes.find((r) => (r.src ?? "").includes("api"));
  const secret = api?.transforms?.find((t) => t.type === "request.headers" && t.op === "set" && t.target?.key === "x-origin-secret");
  if (!secret || secret.args !== "$ORIGIN_SECRET" || !secret.env?.includes("ORIGIN_SECRET"))
    errors.push("the /api route must set request header x-origin-secret from ORIGIN_SECRET");
  if (!api?.env?.includes("API_ORIGIN")) errors.push("the /api route must rewrite to API_ORIGIN");
  return errors;
}

function canSymlink() {
  const dir = mkdtempSync(join(tmpdir(), "os-symlink-"));
  try {
    symlinkSync(join(dir, "missing"), join(dir, "link"), "dir");
    return true;
  } catch {
    return false;
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

function vercelBuild() {
  const repo = execFileSync("git", ["rev-parse", "--show-toplevel"], { cwd: FRONTEND, encoding: "utf8" }).trim();
  const tmp = mkdtempSync(join(tmpdir(), "os-vercel-check-"));
  const wt = join(tmp, "wt");
  const run = (cmd, args, cwd, env = {}) =>
    execFileSync(cmd, args, { cwd, stdio: "inherit", shell: process.platform === "win32", env: { ...process.env, ...env } });
  try {
    run("git", ["worktree", "add", "--detach", wt, "HEAD"], repo);
    const fe = join(wt, "frontend");
    // the worktree has HEAD's vercel.ts; copy the working one so uncommitted edits are checked too
    writeFileSync(join(fe, "vercel.ts"), readFileSync(join(FRONTEND, "vercel.ts")));
    mkdirSync(join(fe, ".vercel"), { recursive: true });
    writeFileSync(join(fe, ".vercel", "project.json"),
      JSON.stringify({ projectId: "prj_local_check", orgId: "team_local_check", settings: { framework: "nextjs" } }));
    run("npm", ["ci", "--no-audit", "--no-fund"], fe);
    run("npx", ["-y", VERCEL_CLI, "build", "--yes"], fe, { ...DUMMY_ENV, NEXT_TELEMETRY_DISABLED: "1" });
  } finally {
    try { execFileSync("git", ["worktree", "remove", "--force", wt], { cwd: repo, stdio: "ignore" }); } catch {}
    execFileSync("git", ["worktree", "prune"], { cwd: repo, stdio: "ignore" });
    rmSync(tmp, { recursive: true, force: true });
  }
}

const config = await compiledConfig();
const errors = [...(await schemaErrors(config)), ...projectErrors(config)];
if (errors.length) {
  console.error("vercel.ts fails Vercel's schema:\n  " + errors.join("\n  "));
  process.exit(1);
}
console.log("vercel.ts: schema OK");
if (process.argv.includes("--schema-only")) process.exit(0);
if (!canSymlink()) {
  console.log("vercel build: SKIPPED (no symlink rights here, e.g. Windows without Developer Mode; CI runs it)");
  process.exit(0);
}
vercelBuild();
console.log("vercel build: OK");
