import { BODY_FRAG, BODY_VERT, GRADIENT_FRAG, GRADIENT_VERT } from "./shaders";
import { BODY_COLORS, entityTargets, type EntityState, type EntityTargets, type WorldConfig } from "./entity";

type Tier = "low" | "mid" | "desktop";
const COUNTS: Record<Tier, number> = { low: 4000, mid: 10_000, desktop: 24_000 };
const LOWER: Record<Tier, Tier> = { desktop: "mid", mid: "low", low: "low" };
const FOV = (45 * Math.PI) / 180;

export type Rect = { x: number; y: number; w: number; h: number }; // CSS px, relative to the canvas
export type Impulse = "key" | "send" | "reply" | "word";

export type World = {
  setState(s: EntityState): void;
  impulse(kind: Impulse): void;
  setLevel(rms: number): void;
  pointer(x: number, y: number): void;
  pointerOut(): void;
  setAttractor(p: { x: number; y: number } | null): void;
  setBand(r: Rect | null): void;
  setRunning(run: boolean): void;
  destroy(): void;
  tier: Tier;
};

export function pickTier(): Tier {
  const n = navigator as Navigator & { connection?: { saveData?: boolean }; deviceMemory?: number };
  if (n.connection?.saveData || (n.deviceMemory && n.deviceMemory <= 4) || (n.hardwareConcurrency && n.hardwareConcurrency <= 4)) return "low";
  return window.matchMedia("(pointer: fine) and (min-width: 1024px)").matches ? "desktop" : "mid";
}

const rgb = (h: string): [number, number, number] => {
  const n = parseInt(h.replace("#", ""), 16);
  return [((n >> 16) & 255) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255];
};

function build(gl: WebGL2RenderingContext, vsSrc: string, fsSrc: string): WebGLProgram | null {
  const sh = (type: number, src: string) => {
    const s = gl.createShader(type)!;
    gl.shaderSource(s, src);
    gl.compileShader(s);
    if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) {
      if (process.env.NODE_ENV !== "production") console.warn("SathiWorld shader:", gl.getShaderInfoLog(s));
      return null;
    }
    return s;
  };
  const vs = sh(gl.VERTEX_SHADER, vsSrc), fs = sh(gl.FRAGMENT_SHADER, fsSrc);
  if (!vs || !fs) return null;
  const p = gl.createProgram()!;
  gl.attachShader(p, vs);
  gl.attachShader(p, fs);
  gl.linkProgram(p);
  return gl.getProgramParameter(p, gl.LINK_STATUS) ? p : null;
}

// small column-major mat4 helpers (no new packages)
function perspective(fov: number, aspect: number, near: number, far: number) {
  const f = 1 / Math.tan(fov / 2), nf = 1 / (near - far);
  return new Float32Array([f / aspect, 0, 0, 0, 0, f, 0, 0, 0, 0, (far + near) * nf, -1, 0, 0, 2 * far * near * nf, 0]);
}
function lookAt(e: number[], c: number[], u: number[]) {
  const z = norm([e[0] - c[0], e[1] - c[1], e[2] - c[2]]);
  const x = norm(cross(u, z)), y = cross(z, x);
  return new Float32Array([x[0], y[0], z[0], 0, x[1], y[1], z[1], 0, x[2], y[2], z[2], 0,
    -dot(x, e), -dot(y, e), -dot(z, e), 1]);
}
function rotYX(ry: number, rx: number) {
  const cy = Math.cos(ry), sy = Math.sin(ry), cx = Math.cos(rx), sx = Math.sin(rx);
  // Rx * Ry
  return new Float32Array([cy, sx * sy, -cx * sy, 0, 0, cx, sx, 0, sy, -sx * cy, cx * cy, 0, 0, 0, 0, 1]);
}
const dot = (a: number[], b: number[]) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const cross = (a: number[], b: number[]) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const norm = (a: number[]) => { const l = Math.hypot(a[0], a[1], a[2]) || 1; return [a[0] / l, a[1] / l, a[2] / l]; };

/** Storm geometry: points on a shell of radius 2.5, biased outward (Appendix B). */
function geometry(count: number) {
  const data = new Float32Array(count * 7);
  for (let i = 0; i < count; i++) {
    let u = 0, v = 0, s = 2;
    while (s >= 1 || s === 0) { u = Math.random() * 2 - 1; v = Math.random() * 2 - 1; s = u * u + v * v; }
    const f = 2 * Math.sqrt(1 - s);
    const rN = Math.pow(Math.random(), 0.4), r = 2.5 * (0.55 + rN * 0.45);
    data.set([u * f * r, v * f * r, (1 - 2 * s) * r, 0.45 + Math.random() * 0.8, Math.random(), 0.4 + rN * 1.1, rN], i * 7);
  }
  return data;
}

/**
 * Sathi's world: one WebGL2 canvas, the Soffit gradient on a full-screen triangle and (optionally) the particle
 * body as additive GL_POINTS inside the presence band. The loop runs only while setRunning(true) and the state is
 * not frozen; otherwise each change draws one still frame. Returns null without WebGL2 (the caller shows CSS).
 */
export function createWorld(canvas: HTMLCanvasElement, config: WorldConfig, particles: boolean): World | null {
  const gl = canvas.getContext("webgl2", { alpha: false, antialias: false, depth: false, premultipliedAlpha: false });
  if (!gl) return null;
  const grad = build(gl, GRADIENT_VERT, GRADIENT_FRAG);
  if (!grad) return null;
  const gVao = gl.createVertexArray();
  const gU = (n: string) => gl.getUniformLocation(grad, n);
  const uRes = gU("iResolution"), uTime = gU("iTime"), uMouse = gU("iMouse");

  // one uniform per CONFIG key: "u" + Capitalised key, bgColor -> uBg; colours as vec3 0-1
  const setConfig = (speedK: number) => {
    gl.useProgram(grad);
    for (const [k, v] of Object.entries(config)) {
      const name = k === "bgColor" ? "uBg" : `u${k[0].toUpperCase()}${k.slice(1)}`;
      const loc = gU(name);
      if (!loc) continue;
      if (typeof v === "string") gl.uniform3f(loc, ...rgb(v));
      else gl.uniform1f(loc, k === "speed" ? v * speedK : v);
    }
  };

  let tier: Tier = pickTier();
  let body: WebGLProgram | null = null, bVao: WebGLVertexArrayObject | null = null, bBuf: WebGLBuffer | null = null, count = 0;
  const bU: Record<string, WebGLUniformLocation | null> = {};
  const buildBody = () => {
    if (!particles) return;
    body = body ?? build(gl, BODY_VERT, BODY_FRAG);
    if (!body) return;
    count = COUNTS[tier];
    bVao = bVao ?? gl.createVertexArray();
    gl.bindVertexArray(bVao);
    bBuf = bBuf ?? gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, bBuf);
    gl.bufferData(gl.ARRAY_BUFFER, geometry(count), gl.STATIC_DRAW);
    const attrs: [string, number, number][] = [["aPosition", 3, 0], ["aScale", 1, 3], ["aNoise", 1, 4], ["aRadialPush", 1, 5], ["aMix", 1, 6]];
    for (const [n, size, off] of attrs) {
      const loc = gl.getAttribLocation(body, n);
      if (loc < 0) continue;
      gl.enableVertexAttribArray(loc);
      gl.vertexAttribPointer(loc, size, gl.FLOAT, false, 28, off * 4);
    }
    gl.bindVertexArray(null);
    for (const n of ["uProj", "uView", "uModel", "uTime", "uSize", "uPulse", "uSwirl", "uGather", "uDpr", "uCursor",
      "uRepelRadius", "uRepelStrength", "uActivity", "uCore", "uMid", "uRim", "uOpacity", "uBrightness"]) bU[n] = gl.getUniformLocation(body, n);
    gl.useProgram(body);
    gl.uniform3f(bU.uCore, ...rgb(BODY_COLORS.core));
    gl.uniform3f(bU.uMid, ...rgb(BODY_COLORS.mid));
    gl.uniform3f(bU.uRim, ...rgb(BODY_COLORS.rim));
    gl.uniform1f(bU.uSize, 80);
    gl.uniform1f(bU.uRepelRadius, 1.4);
  };
  buildBody();

  // ---- state, eased with the two-pole follower (lead 0.105, body 0.043, both x s) ----
  let target: EntityTargets = entityTargets("idle");
  const lead = { ...target, opacity: 0 }, cur = { ...target, opacity: 0 };
  let pulseImp = 0, brightImp = 0, gatherImp = 0, level = 0;
  let inhaleUntil = 0;
  let clock = 0, gClock = 0, swirl = 0, rotY = 0, rotX = 0;
  const mouse = { tx: 0, ty: 0, lx: 0, ly: 0, x: 0, y: 0 };
  const cursor = { x: 0, y: 0, activity: 0, moved: -1e9 };
  let attractor: { x: number; y: number } | null = null;
  let band: Rect | null = null;
  let running = false, raf = 0, last = 0, destroyed = false;
  let slow = 0;

  const size = () => {
    const w = Math.max(1, Math.floor(canvas.clientWidth * config.maxDpr)), h = Math.max(1, Math.floor(canvas.clientHeight * config.maxDpr));
    if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
  };

  const draw = () => {
    size();
    gl.viewport(0, 0, canvas.width, canvas.height);
    gl.disable(gl.BLEND);
    gl.useProgram(grad);
    gl.bindVertexArray(gVao);
    gl.uniform2f(uRes, canvas.width, canvas.height);
    gl.uniform1f(uTime, gClock);
    gl.uniform2f(uMouse, mouse.x, mouse.y);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    if (body && band && band.w > 4 && band.h > 4) {
      const k = config.maxDpr;
      gl.viewport(band.x * k, canvas.height - (band.y + band.h) * k, band.w * k, band.h * k);
      gl.enable(gl.BLEND);
      gl.blendFunc(gl.SRC_ALPHA, gl.ONE);
      gl.useProgram(body);
      gl.bindVertexArray(bVao);
      const aspect = band.w / band.h;
      gl.uniformMatrix4fv(bU.uProj, false, perspective(FOV, aspect, 0.1, 80));
      // the body sits well inside the band: further back than the brief's camZ, which filled a short band edge to edge
      gl.uniformMatrix4fv(bU.uView, false, lookAt([mouse.x * 0.7, mouse.y * 0.7, cur.camZ * 1.7], [0, 0, 0], [0, 1, 0]));
      gl.uniform1f(bU.uSize, 80 * Math.min(1, Math.max(0.45, band.h / 300)));
      gl.uniformMatrix4fv(bU.uModel, false, rotYX(rotY, rotX));
      gl.uniform1f(bU.uTime, clock / 1000);
      gl.uniform1f(bU.uPulse, cur.pulse + pulseImp + level);
      gl.uniform1f(bU.uSwirl, swirl);
      gl.uniform1f(bU.uGather, cur.gather + gatherImp);
      gl.uniform1f(bU.uDpr, 1);
      const reach = Math.tan(FOV / 2) * cur.camZ * 1.7;
      const target3 = attractor ? [attractor.x * reach * aspect, attractor.y * reach, 0] : [cursor.x * reach * aspect, cursor.y * reach, 0];
      gl.uniform3f(bU.uCursor, target3[0], target3[1], target3[2]);
      gl.uniform1f(bU.uRepelStrength, attractor ? -1.5 : 4); // typing pulls the body toward the box
      gl.uniform1f(bU.uActivity, target.frozen ? 0 : attractor ? 0.6 : cursor.activity);
      gl.uniform1f(bU.uOpacity, cur.opacity);
      gl.uniform1f(bU.uBrightness, (cur.brightness + brightImp) * 0.42); // additive points add up: keep the body luminous, not white
      gl.drawArrays(gl.POINTS, 0, count);
    }
    gl.bindVertexArray(null);
  };

  let frames = 0;
  const tick = (now: number) => {
    raf = 0;
    if (destroyed) return;
    canvas.dataset.frames = String(++frames); // lets tests prove the loop stops (emergency, paused, closed)
    const dt = Math.min(50, Math.max(4.17, now - last));
    last = now;
    const s = dt * 0.06;
    // frame time watch: a sustained 20 ms+ for 2 s steps the tier down once
    slow = dt > 20 ? slow + dt : 0;
    if (slow > 2000 && tier !== "low") { tier = LOWER[tier]; slow = 0; buildBody(); }
    if (!target.frozen) {
      clock += dt;
      gClock += (dt / 1000) * cur.worldSpeed;
      swirl += (dt / 1000) * cur.spinRate * 4;
      rotY += (dt / 1000) * cur.spinRate;
      rotX += (dt / 1000) * 0.01;
    }
    for (const k of ["pulse", "spinRate", "gather", "brightness", "camZ", "opacity", "worldSpeed"] as const) {
      lead[k] += (target[k] - lead[k]) * Math.min(1, 0.105 * s);
      cur[k] += (lead[k] - cur[k]) * Math.min(1, 0.043 * s);
    }
    const decay = Math.exp(-dt / 400);
    pulseImp *= decay; brightImp *= decay; level *= Math.exp(-dt / 150);
    if (inhaleUntil && now > inhaleUntil) { inhaleUntil = 0; gatherImp = 0; pulseImp += 0.15; }
    mouse.lx += (mouse.tx - mouse.lx) * Math.min(1, 0.105 * s); mouse.ly += (mouse.ty - mouse.ly) * Math.min(1, 0.105 * s);
    mouse.x += (mouse.lx - mouse.x) * Math.min(1, 0.043 * s); mouse.y += (mouse.ly - mouse.y) * Math.min(1, 0.043 * s);
    const want = now - cursor.moved < 3000 ? 1 : 0;
    cursor.activity += (want - cursor.activity) * Math.min(1, 0.05 * s);
    draw();
    if (running && !target.frozen) raf = requestAnimationFrame(tick);
  };

  const wake = () => {
    if (destroyed) return;
    if (running && !target.frozen) {
      if (!raf) { last = performance.now(); raf = requestAnimationFrame(tick); }
    } else {
      // one still frame: settle the eased values where they are heading
      Object.assign(cur, target); Object.assign(lead, target);
      draw();
    }
  };

  setConfig(1);
  const ro = new ResizeObserver(() => wake());
  ro.observe(canvas);
  wake();

  return {
    get tier() { return tier; },
    setState(st) {
      const next = entityTargets(st);
      if (next.worldSpeed !== target.worldSpeed) setConfig(1);
      target = next;
      wake();
    },
    impulse(kind) {
      if (kind === "key") pulseImp = Math.min(0.3, pulseImp + 0.04);
      if (kind === "word") pulseImp = Math.max(pulseImp, 0.12);
      if (kind === "reply") { pulseImp = 0.25; brightImp = 0.3; }
      if (kind === "send") { gatherImp = 0.18; inhaleUntil = performance.now() + 250; }
      wake();
    },
    setLevel(r) { level = Math.min(0.35, r * 3); },
    pointer(x, y) {
      const w = canvas.clientWidth || 1, h = canvas.clientHeight || 1;
      mouse.tx = (x / w - 0.5) * (w / h); mouse.ty = 0.5 - y / h;
      if (band) { cursor.x = ((x - band.x) / band.w) * 2 - 1; cursor.y = 1 - ((y - band.y) / band.h) * 2; }
      cursor.moved = performance.now();
      wake();
    },
    pointerOut() { cursor.moved = -1e9; },
    setAttractor(p) { attractor = p; wake(); },
    setBand(r) { band = r; wake(); },
    setRunning(run) { running = run; if (!run) { cancelAnimationFrame(raf); raf = 0; } wake(); },
    destroy() {
      destroyed = true;
      cancelAnimationFrame(raf);
      ro.disconnect();
      gl.getExtension("WEBGL_lose_context")?.loseContext();
    },
  };
}
