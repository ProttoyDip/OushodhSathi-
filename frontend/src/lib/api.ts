import type {
  AuditEntry, BPPhotoReading, BPTrend, CallAttempt, CallHistory, CallSettings, CallTurn, WaCheckin, CaseSummary, CleanupItem, FlagWhy, EmergencyPage, EvalResult, SyntheticEval, FamilyStatus, Flag, Health, MedicineItem,
  ActivityEntry, ModelsInfo, NextStep, NotifyPreview, Passport, Patient, PilotStats, Question, RamadanRequest, Report, ReviewQueue,
  AdherenceSummary, DoseTick, Proportion, KidneyView, ReviewerAccount, Slot, ReviewerInvite, SathiReply, Savings, Today, VisitPrep,
} from "./types";
import { familyKey } from "./familyKey";
import { isAwake } from "./healthBody";
import { shrinkPhoto } from "./shrinkPhoto";
import { getOrWake, isWakingPage, waitAwake } from "./wake";

// The browser talks to the API through the site's own address, so the session cookie is first-party and Safari
// keeps it. On Vercel, frontend/vercel.ts routes /api/* to the Render API (API_ORIGIN) and adds the origin
// secret; locally next.config.ts rewrites /api/* to NEXT_PUBLIC_API_URL.
export const API_URL = "/api";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

/*
 * The hosted API sleeps after ~15 idle minutes (free Render plan) and takes about a minute to wake. While it
 * wakes, a request fails (network error, 502/503/504), hangs, or gets the host's HTML page with a 200.
 * Instead of showing an error, every request waits for /health to answer, then retries once (lib/wake.ts).
 * "api:waking" / "api:awake" / "api:asleep" (gave up) drive the visible screen (components/ServerWaking.tsx);
 * on "api:awake" every page that failed meanwhile loads its data again (lib/useApi.ts).
 */
let waking: Promise<boolean> | null = null;

function emit(name: "api:waking" | "api:awake" | "api:asleep") {
  if (typeof window !== "undefined") window.dispatchEvent(new Event(name));
}

async function healthOk(timeoutMs: number): Promise<boolean> {
  try {
    const res = await fetch(`${API_URL}/health`, { cache: "no-store", signal: AbortSignal.timeout(timeoutMs) });
    return await isAwake(res); // Render's HTML waking page is a 200 too: only our JSON counts
  } catch {
    return false;
  }
}

/** Resolves true once the API answers /health (false after 2 minutes). Shared by every caller.
 * known: the caller just saw it asleep, so say so at once instead of asking first. */
export function wakeServer({ silent = false, known = false }: { silent?: boolean; known?: boolean } = {}): Promise<boolean> {
  if (!waking) {
    waking = (async () => {
      if (!known && (await healthOk(4000))) return true;
      if (!silent) emit("api:waking");
      const up = await waitAwake(() => healthOk(10_000));
      emit(up ? "api:awake" : "api:asleep");
      return up;
    })().finally(() => {
      waking = null;
    });
  } else if (!silent) {
    emit("api:waking");
  }
  return waking;
}

/** Statuses that mean "no API behind the address yet". */
export const SLEEPING = new Set([0, 502, 503, 504]);

async function send(path: string, init: RequestInit & { token?: string; pid?: number; admin?: string }): Promise<Response> {
  const { token, pid, admin, headers, ...rest } = init;
  const key = pid !== undefined ? familyKey(pid) : null;
  try {
    return await fetch(`${API_URL}${path}`, {
      ...rest,
      headers: {
        ...(rest.body && !(rest.body instanceof FormData) ? { "Content-Type": "application/json" } : {}),
        ...(token ? { "X-Reviewer-Token": token } : {}),
        ...(key ? { "X-Family-Key": key } : {}),
        ...(admin ? { "X-Admin-Token": admin } : {}),
        ...headers,
      },
      cache: "no-store",
    });
  } catch {
    throw new ApiError(0, "offline");
  }
}

async function request<T>(path: string, init: RequestInit & { token?: string; pid?: number; admin?: string } = {}): Promise<T> {
  let res: Response;
  try {
    const read = !init.method || init.method === "GET";
    const got = read
      ? await getOrWake(() => send(path, init), { healthOk: () => healthOk(4000), wake: () => wakeServer({ known: true }) })
      : await send(path, init);
    if (!got) throw new ApiError(0, "asleep");
    res = got;
    if (SLEEPING.has(res.status) || isWakingPage(res)) throw new ApiError(res.ok ? 503 : res.status, res.statusText);
  } catch (err) {
    // Retry only if the server really was asleep: a sleeping server never ran the request. If it is up, the
    // failure was real (or a dropped upload that may have run), so it is reported, never sent twice.
    if (!(err instanceof ApiError) || !SLEEPING.has(err.status)) throw err;
    if (err.message === "asleep") throw err; // already waited the full two minutes
    if (await healthOk(4000)) throw err;
    if (!(await wakeServer({ known: true }))) throw err;
    res = await send(path, init);
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      detail = (await res.json()).detail ?? detail;
    } catch {}
    throw new ApiError(res.status, typeof detail === "string" ? detail : JSON.stringify(detail));
  }
  return res.status === 204 ? (undefined as T) : res.json();
}

const json = (body: unknown) => JSON.stringify(body);

/** The family's missed-dose channels (Stage F). Never percentages. */
export type MissedAlerts = {
  grace_min: number; whatsapp: boolean; email: boolean; telegram_chat: string | null;
  whatsapp_ready: boolean; telegram_ready: boolean;
  whatsapp_estimate: { max_per_month: number; usd: number }; whatsapp_cap: number;
};

/** The public pack check (Stage G). Never says fake or genuine: only how a pack compares with our records. */
export type PackCheckRow = {
  key: "register" | "maker" | "expiry" | "recall" | "price" | "qr" | "checklist";
  status: string; source: string; as_of: string;
  registered?: string | null; reason?: string; reference?: number | null; host?: string | null; concerns?: string[];
};
export type PackCheck = {
  level: "matches_records" | "ask_pharmacist" | "do_not_use"; checks: PackCheckRow[]; checked_at: string;
  read?: { brand: string; strength: string | null; expiry: string | null }; cached?: boolean;
};
/** What a pack's QR code points to (backend/app/qr_verify.py). `says` is the official site's own text. */
export type QrCheck = {
  result: "official" | "official_unread" | "unknown_site" | "code"; checked_at: string;
  host?: string; site?: string; url?: string; says?: string;
};
export type OfficialDomain = { domain: string; name: string; source_url: string; checked_on: string; added_by: string };
export type PackTyped = {
  brand: string; maker?: string | null; expiry?: string | null; batch?: string | null; price_per_unit?: number | null;
  qr_text?: string | null; checklist?: Record<string, boolean>; turnstile?: string | null;
};

export const api = {
  health: () => request<Health>("/health"),
  evalRetrieval: () => request<{ run_at: string | null; cases: number | null; sources: Record<string, number> | null;
    embed_model: string | null; methods: Record<string, Record<"recall@1" | "recall@3", Proportion>> | null }>("/eval/retrieval"),
  evalModels: () => request<{
    intent: { status: string; heldout_human: number; required: number; enabled: boolean };
    adherence_risk: { status: string; households: number; required_households: number; household_weeks: number; required_household_weeks: number };
  }>("/eval/models"),
  evalResults: () => request<EvalResult[]>("/eval/results"),
  syntheticEval: () => request<SyntheticEval>("/eval/synthetic"),
  pilotStats: () => request<PilotStats>("/pilot/stats"),
  models: () => request<ModelsInfo>("/models"),
  // changes the model for everyone: reviewers only
  setModel: (token: string, kind: "vision" | "text", choice: { provider: string; model: string } | null) =>
    request<ModelsInfo>("/models/preference", { method: "PUT", body: json({ kind, ...(choice ?? {}) }), token }),

  // family (each call sends that household's private key, see lib/familyKey.ts)
  createPatient: (body: { name: string; name_bn?: string | null; age: number; district?: string | null; conditions: string[];
    consent: true; family_email?: string | null; email_opt_in?: boolean }) =>
    request<Patient & { family_key: string }>("/patients", { method: "POST", body: json(body) }),
  // a reviewer's token also opens any household (the dashboard's patient panel)
  patient: (id: number, token?: string) => request<Patient>(`/patients/${id}`, { pid: id, token }),
  items: (id: number, token?: string) => request<MedicineItem[]>(`/patients/${id}/items`, { pid: id, token }),
  addItem: (id: number, body: Partial<MedicineItem>, confirmed = false) =>
    request<MedicineItem>(`/patients/${id}/items?confirmed=${confirmed}`, { method: "POST", body: json(body), pid: id }),
  patchItem: (id: number, itemId: number, body: Partial<MedicineItem>) =>
    request<MedicineItem>(`/items/${itemId}`, { method: "PATCH", body: json(body), pid: id }),
  suggestBrands: (q: string) =>
    request<{ brand: string; generic: string | null; strength: string | null; source_url?: string }[]>(`/brands/suggest?q=${encodeURIComponent(q)}`),
  deleteItem: (id: number, itemId: number) => request<void>(`/items/${itemId}`, { method: "DELETE", pid: id }),

  scan: async (id: number, photos: File[]) => {
    const fd = new FormData();
    // made smaller in the browser first: under 4 MB through the /api proxy, camera metadata dropped
    (await Promise.all(photos.map(shrinkPhoto))).forEach((p) => fd.append("photos", p));
    return request<{ items: MedicineItem[]; mode: "demo" | "live"; model_id: string | null; warnings: string[]; unread?: number }>(
      `/patients/${id}/scan`,
      { method: "POST", body: fd, pid: id },
    );
  },
  check: (id: number) => request<{ flags_total: number; flags_new: number; review_state: string }>(
    `/patients/${id}/check`, { method: "POST", pid: id },
  ),
  status: (id: number) => request<FamilyStatus>(`/patients/${id}/status`, { pid: id }),
  familyFlags: (id: number) => request<Flag[]>(`/patients/${id}/flags?view=family`, { pid: id }),
  passport: (id: number) => request<Passport>(`/patients/${id}/passport`, { pid: id }),
  report: (id: number) => request<Report>(`/patients/${id}/report`, { pid: id }),
  nextStep: (id: number, lang: string, phrase = false) =>
    request<NextStep>(`/patients/${id}/next-step?lang=${lang}&phrase=${phrase}`, { pid: id }),
  // speech to text for Sathi's text box; 503 = use the browser's own recognition
  // id null: a visitor on a public page, no household
  transcribe: (id: number | null, audio: Blob, lang: string) => {
    const fd = new FormData();
    fd.append("audio", audio, "speech.wav");
    fd.append("lang", lang === "bn" ? "bn" : "en");
    if (id !== null) fd.append("patient_id", String(id));
    return request<{ text: string }>("/sathi/transcribe", { method: "POST", body: fd, pid: id ?? undefined });
  },
  askSathi: (id: number | null, question: string, lang: string) =>
    request<SathiReply>("/assistant/ask", { method: "POST", body: json({ patient_id: id, question, lang }), pid: id ?? undefined }),
  questions: (id: number) => request<Question[]>(`/patients/${id}/questions`, { pid: id }),
  askPharmacist: (id: number, text: string) =>
    request<Question>(`/patients/${id}/questions`, { method: "POST", body: json({ text }), pid: id }),
  questionsSeen: (id: number) => request<void>(`/patients/${id}/questions/seen`, { method: "POST", pid: id }),
  seen: (id: number, what: "results" | "passport") =>
    request<void>(`/patients/${id}/seen`, { method: "POST", body: json({ what }), pid: id }),
  patchPatient: (id: number, body: { allergies?: string[]; emergency_contact_name?: string | null;
    emergency_contact_phone?: string | null; visit_questions?: string[]; family_email?: string | null; email_opt_in?: boolean; sex?: "female" | "male" | null;
    missed_whatsapp?: boolean; missed_email?: boolean; missed_telegram_chat?: string | null }) =>
    request<Patient>(`/patients/${id}`, { method: "PATCH", body: json(body), pid: id }),
  emergencyToken: (id: number) => request<{ token: string | null }>(`/patients/${id}/emergency`, { pid: id }),
  enableEmergency: (id: number) => request<{ token: string }>(`/patients/${id}/emergency`, { method: "POST", pid: id }),
  revokeEmergency: (id: number) => request<void>(`/patients/${id}/emergency`, { method: "DELETE", pid: id }),
  emergency: (token: string) => request<EmergencyPage>(`/emergency/${encodeURIComponent(token)}`),
  fhir: (id: number) => request<Record<string, unknown>>(`/patients/${id}/fhir`, { pid: id }),
  readBP: async (id: number, photo: File) => {
    const fd = new FormData();
    fd.append("photo", await shrinkPhoto(photo));
    return request<BPPhotoReading>(`/patients/${id}/bp/read`, { method: "POST", body: fd, pid: id });
  },
  today: (id: number) => request<Today>(`/patients/${id}/today`, { pid: id }),
  savings: (id: number) => request<Savings>(`/patients/${id}/savings`, { pid: id }),
  savingsReview: (token: string, id: number) => request<Savings>(`/patients/${id}/savings/review`, { token }),
  savingsTick: (token: string, id: number, item: number, body: { alternative: string; show: boolean }) =>
    request<{ shown: boolean }>(`/patients/${id}/savings/${item}`, { method: "PUT", body: json(body), token }),
  activity: (id: number) => request<ActivityEntry[]>(`/patients/${id}/activity`, { pid: id }),
  ramadanRequest: (id: number) => request<{ ramadan_status: string | null }>(`/patients/${id}/ramadan-request`, { method: "POST", pid: id }),
  ramadanEnd: (id: number) => request<void>(`/patients/${id}/ramadan`, { method: "DELETE", pid: id }),
  demoReset: () => request<{ patient_id: number; confirmed: number; pending: number; ms: number }>("/demo/reset", { method: "POST" }),
  visit: (id: number) => request<VisitPrep>(`/patients/${id}/visit`, { pid: id }),
  visitDone: (id: number) => request<{ next: string }>(`/patients/${id}/visit/done`, { method: "POST", pid: id }),
  cleanup: (id: number) => request<{ to_set_aside: CleanupItem[]; set_aside: CleanupItem[] }>(`/patients/${id}/cleanup`, { pid: id }),
  doses: (id: number, days = 1) => request<DoseTick[]>(`/patients/${id}/doses?days=${days}`, { pid: id }),
  recordDose: (id: number, body: { item_id: number; day: string; slot: Slot; status: "taken" | "missed" }) =>
    request<DoseTick>(`/patients/${id}/doses`, { method: "POST", body: json(body), pid: id }),
  rotateFamilyKey: (id: number) => request<{ family_key: string }>(`/patients/${id}/family-key/rotate`, { method: "POST", pid: id }),
  exportHousehold: (id: number) => request<Record<string, unknown>>(`/patients/${id}/export`, { pid: id }),
  deleteHousehold: (id: number) =>
    request<void>(`/patients/${id}`, { method: "DELETE", body: json({ confirm: "DELETE" }), pid: id }),
  addBP: (id: number, body: { systolic: number; diastolic: number; pulse?: number; taken_on?: string; source?: "manual" | "photo" }) =>
    request<{ ok: true; readings: Report["bp"]["readings"] }>(`/patients/${id}/bp`, { method: "POST", body: json(body), pid: id }),

  // reviewer (token required)
  me: (token: string) => request<ReviewerAccount>("/reviewer/me", { token }),
  patients: (token: string) => request<Patient[]>("/patients", { token }),
  queue: (token: string, status = "pending_review") => request<ReviewQueue>(`/flags?status=${status}`, { token }),
  notifyPreview: (token: string, id: number) => request<NotifyPreview>(`/patients/${id}/notify-family`, { token }),
  notifyFamily: (token: string, id: number, body: { recipients: string[]; urgent: boolean }) =>
    request<{ notified: number; quiet: boolean }>(`/patients/${id}/notify-family`, { method: "POST", body: json(body), token }),
  reviewerFlags: (token: string, id: number) => request<Flag[]>(`/patients/${id}/flags?view=reviewer`, { token }),
  review: (token: string, flagId: number, body: { status: "confirmed" | "dismissed"; reviewer: string; note?: string;
    checklist?: ("pack_unusual" | "unlicensed_seller")[] }) =>
    request<Flag>(`/flags/${flagId}/review`, { method: "POST", body: json(body), token }),
  undo: (token: string, flagId: number, reviewer: string) =>
    request<Flag>(`/flags/${flagId}/undo?reviewer=${encodeURIComponent(reviewer)}`, { method: "POST", token }),
  reviewerQuestions: (token: string, status: "open" | "all" = "open") =>
    request<{ questions: Question[]; open: number }>(`/questions?status=${status}`, { token }),
  reply: (token: string, qid: number, reply: string, reviewer: string) =>
    request<Question>(`/questions/${qid}/reply`, { method: "POST", body: json({ reply, reviewer }), token }),
  startNotes: (token: string, id: number) =>
    request<{ criterion: string; text: string; omitted: string; source: string }[]>(`/patients/${id}/start-notes`, { token }),
  adherence: (token: string, id: number) => request<AdherenceSummary>(`/patients/${id}/adherence`, { token }),
  kidney: (token: string, id: number) => request<KidneyView>(`/patients/${id}/kidney`, { token }),
  addKidneyTest: (token: string, id: number, body: { creatinine: number; unit: "mg/dL" | "umol/L"; taken_on: string; source: "reviewer" | "lab_report" }) =>
    request<KidneyView>(`/patients/${id}/kidney-tests`, { method: "POST", body: json(body), token }),
  bpTrend: (token: string, id: number) => request<BPTrend>(`/patients/${id}/bp-trend`, { token }),
  caseSummary: (token: string, id: number, reviewer: string) =>
    request<CaseSummary>(`/patients/${id}/case-summary?reviewer=${encodeURIComponent(reviewer)}`, { token }),
  callSettings: (id: number) => request<CallSettings>(`/patients/${id}/calls/settings`, { pid: id }),
  saveCallSettings: (id: number, body: { local_time: string; consent: true; consent_by: string; phone?: string | null; channel: "call" | "whatsapp" }) =>
    request<CallSettings>(`/patients/${id}/calls/settings`, { method: "PUT", body: json(body), pid: id }),
  stopCalls: (id: number) => request<CallSettings>(`/patients/${id}/calls/settings`, { method: "DELETE", pid: id }),
  testCall: (id: number) => request<CallAttempt>(`/patients/${id}/calls/test`, { method: "POST", pid: id }),
  currentCall: (id: number) => request<CallAttempt | null>(`/patients/${id}/calls/current`, { pid: id }),
  answerCall: (id: number, aid: number) => request<CallTurn>(`/calls/sim/${aid}/answer`, { method: "POST", pid: id }),
  declineCall: (id: number, aid: number) => request<{ status: string }>(`/calls/sim/${aid}/decline`, { method: "POST", pid: id }),
  pressCall: (id: number, aid: number, digit: "1" | "2" | "9" | null, seq: number) =>
    request<CallTurn>(`/calls/sim/${aid}/press`, { method: "POST", body: json({ digit, seq }), pid: id }),
  whatsappTest: (id: number) => request<WaCheckin>(`/patients/${id}/whatsapp/test`, { method: "POST", pid: id }),
  whatsappCurrent: (id: number) => request<WaCheckin | null>(`/patients/${id}/whatsapp/current`, { pid: id }),
  whatsappReply: (cid: number, button: string, pid?: number) =>
    request<WaCheckin>(`/whatsapp/sim/${cid}/reply`, { method: "POST", body: json({ button }), pid }),
  whatsappText: (cid: number, text: string, pid?: number) =>
    request<WaCheckin>(`/whatsapp/sim/${cid}/text`, { method: "POST", body: json({ text }), pid }),
  callHistory: (token: string, id: number) => request<CallHistory>(`/patients/${id}/calls`, { token }),
  flagWhy: (token: string, flagId: number) => request<FlagWhy>(`/flags/${flagId}/why`, { token }),
  opened: (token: string, flagId: number) => request<void>(`/flags/${flagId}/opened`, { method: "POST", token }),
  clinical: (token: string, itemId: number, body: { purpose?: string | null; purpose_bn?: string | null; stopped?: boolean; reviewer: string }) =>
    request<MedicineItem>(`/items/${itemId}/clinical`, { method: "PATCH", body: json(body), token }),
  approveSchedule: (token: string, id: number, reviewer: string) =>
    request<{ approved: number }>(`/patients/${id}/schedule/approve`, { method: "POST", body: json({ reviewer }), token }),
  confirmAllergies: (token: string, id: number, reviewer: string) =>
    request<Patient>(`/patients/${id}/allergies/confirm`, { method: "POST", body: json({ reviewer }), token }),
  ramadanRequests: (token: string) => request<RamadanRequest[]>("/ramadan/requests", { token }),
  ramadanApprove: (token: string, id: number, body: { reviewer: string; note: string; items: { item_id: number; slots: ("sehri" | "iftar")[] }[] }) =>
    request<Today>(`/patients/${id}/ramadan-approve`, { method: "POST", body: json(body), token }),
  reviewTime: () => request<{ reviews: number; median_seconds: number | null }>("/eval/review-time"),
  sathiEval: () => request<{ prompt_version: string; mode: string; run_at: string; cases: number;
    by_category: Record<string, { n: number; correct: number; rate: number; target: number }>; leaks: string[];
    latency_ms: { mean: number; p95: number } }[]>("/eval/sathi"),
  audit: (token: string, id: number) => request<AuditEntry[]>(`/patients/${id}/reviews`, { token }),

  // admin (Prompt 22, Step 2): a signed-in admin account. ADMIN_TOKEN is sent only once, to make the first admin.
  /** Stage D: the team medicine library (admin or pharmacist; the server checks every call). */
  push: {
    key: () => request<{ key: string }>("/push/key"),
    subscribe: (id: number, sub: PushSubscriptionJSON) =>
      request<{ subscribed: boolean }>(`/patients/${id}/push`, { method: "POST", pid: id, body: json(sub) }),
    unsubscribe: (id: number, endpoint: string) =>
      request<void>(`/patients/${id}/push`, { method: "DELETE", pid: id, body: json({ endpoint }) }),
  },
  packCheck: {
    typed: (body: PackTyped) => request<PackCheck>("/check/typed", { method: "POST", body: json(body) }),
    qr: (text: string, turnstile: string | null) =>
      request<QrCheck>("/check/qr", { method: "POST", body: json({ text: text.slice(0, 2048), turnstile }) }),
    photo: async (photo: File, turnstile: string | null) => {
      const fd = new FormData();
      fd.append("photo", await shrinkPhoto(photo));
      if (turnstile) fd.append("turnstile", turnstile);
      return request<PackCheck>("/check/photo", { method: "POST", body: fd });
    },
    report: (body: { brand: string; maker?: string | null; batch?: string | null; expiry?: string | null; note: string;
      turnstile?: string | null }) => request<{ reported: boolean }>("/check/report", { method: "POST", body: json(body) }),
    usage: () => request<{ typed_today: number; photos_today: number; budget: number; reports: number }>("/admin/check-usage"),
  },
  missedAlerts: (id: number) => request<MissedAlerts>(`/patients/${id}/missed-alerts`, { pid: id }),
  library: {
    list: () => request<{ generic_info: LibraryInfo[]; images: LibraryImage[] }>("/library"),
    putInfo: (generic: string, body: { used_for_bn: string; used_for_en: string; source_url: string; review_by?: string }) =>
      request<{ generic: string }>(`/library/generic-info/${encodeURIComponent(generic)}`, { method: "PUT", body: json(body) }),
    approveInfo: (generic: string) =>
      request<{ generic: string }>(`/library/generic-info/${encodeURIComponent(generic)}/approve`, { method: "POST" }),
    upload: (file: File, meta: { brand: string; strength: string; source: string; licence: string }) => {
      const fd = new FormData();
      Object.entries(meta).forEach(([k, v]) => fd.append(k, v));
      fd.append("file", file);
      return request<{ id: number }>("/library/images", { method: "POST", body: fd });
    },
    approveImage: (id: number) => request<{ id: number }>(`/library/images/${id}/approve`, { method: "POST" }),
    setAliases: (id: number, aliases: string[]) =>
      request<{ id: number; aliases: string[] }>(`/library/images/${id}/aliases`, { method: "PUT", body: json({ aliases }) }),
    usage: () => request<{ photos: number; bytes: number; cap: number | null; storage: "database" | "supabase" }>("/library/usage"),
  },
  admin: {
    setup: (adminToken: string, body: { email: string; password: string; name: string }) =>
      request<{ user: AccountUser }>("/admin/setup", { method: "POST", body: json(body), admin: adminToken }),
    domains: () => request<OfficialDomain[]>("/admin/domains"),
    addDomain: (body: Omit<OfficialDomain, "added_by">) => request<{ domain: string }>("/admin/domains", { method: "POST", body: json(body) }),
    removeDomain: (domain: string) => request<{ removed: string }>(`/admin/domains/${encodeURIComponent(domain)}`, { method: "DELETE" }),
    reviewers: () => request<ReviewerAccount[]>("/admin/reviewers"),
    invite: (body: { name: string; email: string; role: "pharmacist" | "doctor"; reg_no: string }) =>
      request<ReviewerInvite>("/admin/reviewers", { method: "POST", body: json(body) }),
    verify: (id: number, checked_on: string) =>
      request<ReviewerAccount>(`/admin/reviewers/${id}/verify`, { method: "POST", body: json({ checked: true, checked_on }) }),
    revoke: (id: number) => request<ReviewerAccount>(`/admin/reviewers/${id}/revoke`, { method: "POST" }),
    reinvite: (id: number) => request<ReviewerInvite>(`/admin/reviewers/${id}/reinvite`, { method: "POST" }),
    reassign: (flagId: number, routed_to: "doctor" | "pharmacist", reason: string) =>
      request<{ id: number; routed_to: string }>(`/admin/flags/${flagId}/reassign`, { method: "POST", body: json({ routed_to, reason }) }),
    audit: (q: { actor?: string; action?: string; since?: string; until?: string }) => {
      const qs = new URLSearchParams(Object.entries(q).filter(([, v]) => v) as [string, string][]).toString();
      return request<AuditLogRow[]>(`/admin/audit${qs ? `?${qs}` : ""}`);
    },
    familyLink: (pid: number) =>
      request<{ family_key: string; family_url: string }>(`/admin/patients/${pid}/family-key`, { method: "POST" }),
    email: () =>
      request<{ transport: "resend" | "gmail_api" | "smtp" | null; cap: number; sent_today: number; queued: number }>("/admin/email"),
  },

  // a reviewer's invite link: shows who it is for, then sets their password
  reviewerInvite: {
    get: (token: string) => request<{ name: string; email: string; role: "pharmacist" | "doctor" }>(`/reviewer-invites/${encodeURIComponent(token)}`),
    accept: (token: string, password: string) =>
      request<{ status: ReviewerAccount["status"] }>("/reviewer-invites/accept", { method: "POST", body: json({ token, password }) }),
  },

  // ---- accounts and families (Prompt 20, Stage B). The session is an HttpOnly cookie on the site's own address.
  account: {
    signup: (body: { email: string; password: string; name: string; locale: "bn" | "en" }) =>
      request<{ user: AccountUser }>("/auth/signup", { method: "POST", body: json(body) }),
    login: (body: { email: string; password: string }) =>
      request<{ user: AccountUser }>("/auth/login", { method: "POST", body: json(body) }),
    logout: () => request<void>("/auth/logout", { method: "POST" }),
    /** The judge demo's two buttons (DEMO_MODE only; 404 on the pilot). */
    demoReviewer: (role: "pharmacist" | "doctor") =>
      request<{ user: AccountUser }>("/auth/demo-reviewer", { method: "POST", body: json({ role }) }),
    me: () => request<{ user: AccountUser; families: AccountFamily[] }>("/auth/me"),
    forgot: (email: string) => request<{ status: string }>("/auth/forgot", { method: "POST", body: json({ email }) }),
    reset: (token: string, password: string) =>
      request<void>("/auth/reset", { method: "POST", body: json({ token, password }) }),
    createFamily: (body: { name: string; consent: true; patient: { name: string; name_bn?: string | null; age: number;
      district?: string | null; conditions: string[] } }) =>
      request<{ family: { id: number; name: string; role: FamilyRole }; patient: { id: number; name: string } }>(
        "/families", { method: "POST", body: json(body) }),
    family: (fid: number) => request<FamilyDetail>(`/families/${fid}`),
    invite: (fid: number, role: "caregiver" | "viewer") =>
      request<{ token: string; link: string; role: FamilyRole; expires_at: string }>(
        `/families/${fid}/invites`, { method: "POST", body: json({ role }) }),
    acceptInvite: (token: string) =>
      request<{ family_id: number; role: FamilyRole }>("/invites/accept", { method: "POST", body: json({ token }) }),
    setRole: (fid: number, uid: number, role: FamilyRole) =>
      request<{ user_id: number; role: FamilyRole }>(`/families/${fid}/members/${uid}`, { method: "PATCH", body: json({ role }) }),
    removeMember: (fid: number, uid: number) => request<void>(`/families/${fid}/members/${uid}`, { method: "DELETE" }),
    claim: (pid: number) =>
      request<{ family: { id: number; name: string } }>(`/patients/${pid}/claim`, { method: "POST", pid }),
  },
};

export type FamilyRole = "owner" | "caregiver" | "viewer";
export interface AccountUser { id: number; email: string; name: string; locale: "bn" | "en";
  role: "family" | "admin" | "reviewer_pharmacist" | "reviewer_doctor" }
export interface LibraryInfo { generic: string; used_for_bn: string; used_for_en: string; source_url: string | null; written_by: string; written_at: string; approved_by: string | null; approved_at: string | null; review_by: string | null; is_demo: number }
export interface LibraryImage { id: number; brand: string; strength: string | null; aliases: string | null; brand_id: string | null; source: string; licence: string; uploaded_by: string; uploaded_at: string; approved_by: string | null; approved_at: string | null }
export interface AuditLogRow { id: number; at: string; actor: string; action: string; target: string | null; detail: string }
export interface AccountFamily { id: number; name: string; role: FamilyRole; patients: { id: number; name: string }[] }
export interface FamilyDetail extends AccountFamily {
  members: { user_id: number; name: string; role: FamilyRole; joined_at: string }[];
}
