export type Severity = "red" | "amber";
export type Slot = "morning" | "noon" | "night";
export type FlagCode =
  | "DUPLICATE_GENERIC"
  | "THERAPEUTIC_DUPLICATION"
  | "INTERACTION"
  | "BEERS_65"
  | "EXPIRED"
  | "ANTICHOLINERGIC_BURDEN"
  | "LOOK_ALIKE_NAMES"
  | "TRIPLE_WHAMMY"
  | "KIDNEY_DOSE"
  | "KIDNEY_TEST_DUE"
  | "ANTIBIOTIC_NO_PRESCRIPTION"
  | "STOPP_CRITERION";
/** Where a medicine came from: picked by the family, never guessed by a model. */
export type PrescriberKind = "doctor" | "village_doctor" | "drug_shop" | "self" | "unknown";
export type AwareGroup = "Access" | "Watch" | "Reserve";
export type MatchMethod = "exact" | "fuzzy" | "web_unverified" | "not_found" | "manual";

export interface Patient {
  id: number;
  name: string;
  name_bn: string | null;
  age: number;
  district: string | null;
  conditions: string[];
  is_demo: boolean;
  created_at: string;
  last_checked_at: string | null;
  demo_label?: string | null;
  allergies?: string[];
  allergies_confirmed_by?: string | null;
  emergency_contact_name?: string | null;
  emergency_contact_phone?: string | null;
  visit_questions?: string[];
  last_visit_at?: string | null;
  family_email?: string | null;
  email_opt_in?: boolean;
  consent_at?: string | null;
  sex?: "female" | "male" | null;
}

/** A pharmacist or doctor with a personal, revocable login (is_demo: the shared demo token). */
export interface ReviewerAccount {
  id: number;
  name: string;
  role: "pharmacist" | "doctor";
  reg_no: string | null;
  email: string | null;
  /** invited -> verified (the admin's check) -> active (and a password set) -> revoked */
  status: "invited" | "verified" | "active" | "revoked";
  checked_on: string | null;
  checked_by: string | null;
  created_at: string;
  revoked_at: string | null;
  is_demo: boolean;
  /** doctors only: where the admin checks the BMDC number by hand */
  verify_url?: string;
}

/** Returned once when an invite is created or re-issued: the token is never shown again. */
export type ReviewerInvite = ReviewerAccount & { token: string; invite_url: string };

export interface MedicineItem {
  id: number;
  patient_id: number;
  brand: string;
  strength: string | null;
  form: string | null;
  expiry: string | null;
  prescriber: string | null;
  source: string | null;
  confidence: number;
  schedule: Slot[];
  pills_left: number | null;
  doses_per_day: number | null;
  generic: string | null;
  drug_class: string | null;
  match_method: MatchMethod;
  match_score: number | null;
  match_source: string | null;
  prompt_version: string | null;
  model_id: string | null;
  confirmed: boolean;
  needs_review: boolean;
  /** The OCR second reader's check of strength and expiry (null when it did not run). */
  second_read?: SecondRead | null;
  thumbnail?: string | null;
  per_dose?: number;
  /** WHO AWaRe group when the generic is a known antibiotic. */
  aware_group?: AwareGroup | null;
  prescriber_kind?: PrescriberKind;
  purpose?: string | null;
  purpose_bn?: string | null;
  stopped?: boolean;
  stopped_by?: string | null;
  set_aside?: boolean;
  schedule_approved_by?: string | null;
  schedule_approved_at?: string | null;
  /** Stage D card: how often, copied as written on the prescription (never converted). */
  frequency?: string | null;
  /** An approved pack photo from the team's library (served at /api/medicine-images/{id}). */
  image_id?: number | null;
  /** "What it's for": present only once a pharmacist has approved it. */
  used_for_bn?: string | null;
  used_for_en?: string | null;
  used_for_source?: string | null;
}

export interface Flag {
  id: number;
  patient_id: number;
  key: string;
  code: FlagCode;
  severity: Severity;
  item_ids: number[];
  evidence: string;
  routed_to: "doctor" | "pharmacist";
  data_source: string;
  meta: Record<string, unknown>;
  status: "pending_review" | "confirmed" | "dismissed";
  active: boolean;
  created_at: string;
  reviewer: string | null;
  note: string | null;
  reviewed_at: string | null;
  explanation_bn: string | null;
  items: MedicineItem[];
  patient?: { id: number; name: string; name_bn: string | null; age: number; is_demo: boolean } | null;
  /** Reviewer queue only: household risk used to order the queue (backend/app/triage.py). */
  priority?: { score: number; reasons: { code: RiskReason; points: number; value: number }[] };
  /** Reviewer queue only, ML_TRIAGE: "who to call first", a synthetic prototype (backend/app/triage_ml.py). */
  triage?: { level: "high" | "medium" | "low"; reasons: { code: TriageReason; value: number }[] };
}

export type TriageReason = "bp_high" | "bp_rising" | "missed_bp" | "missed_diabetes" | "insulin_sulfonylurea"
  | "insulin_late" | "age_75" | "kidney" | "open_findings";

/** Who would get the pharmacist's note: first names and channels, never an address or a number. */
export interface NotifyPreview {
  sent_at: string | null;
  quiet: boolean;
  text: { bn: string; en: string };
  recipients: { id: string; name: string | null; role: "owner" | "caregiver" | "viewer" | null; channels: ("app" | "push" | "email")[] }[];
}

export type RiskReason = "open_red" | "open_amber" | "age" | "medicines" | "prescribers" | "acb";

export interface FamilyStatus {
  review_state: "not_checked" | "in_review" | "reviewed";
  last_checked_at: string | null;
  confirmed_flags: number;
  items_confirmed: number;
}

export interface PassportEntry {
  id: number;
  generic: string | null;
  brand: string;
  strength: string | null;
  prescriber: string | null;
  needs_review: boolean;
  per_dose?: number;
  purpose?: string | null;
  purpose_bn?: string | null;
}

export interface Passport {
  patient: { id: number; name: string; name_bn: string | null; age: number; conditions: string[]; district: string | null };
  groups: Record<Slot | "as_needed", PassportEntry[]>;
  confirmed_notes: {
    code: FlagCode;
    severity: Severity;
    brands: string[];
    note: string | null;
    explanation_bn: string | null;
    reviewer: string | null;
    reviewed_at: string | null;
  }[];
  medicine_count: number;
  generated_at: string;
  demo_label: string | null;
  allergies?: string[];
  allergies_confirmed_by?: string | null;
  allergies_confirmed_at?: string | null;
  prescribers?: { name: string | null; medicines: string[] }[];
  last_reviewed?: { by: string | null; role: "doctor" | "pharmacist"; at: string } | null;
  emergency_enabled?: boolean;
}

export interface Report {
  patient: { id: number; name: string; name_bn: string | null; age: number };
  bp: { readings: BPReading[]; target: { systolic: number; diastolic: number } };
  doses: { scheduled: number; taken: number; is_demo: boolean; label: string } | null;
  flags: { confirmed_open: number; resolved: number; reviewed: number };
  refills_due: { brand: string; generic: string | null; pills_left: number; days_left: number }[];
  demo_label: string | null;
}

export interface ReviewQueue {
  flags: Flag[];
  counts: { pending: number; red: number; amber: number; doctor: number; pharmacist: number };
  /** the signed-in reviewer's team; the other team's queue is a count only */
  role: "doctor" | "pharmacist";
  other_waiting: number;
}

export interface AuditEntry {
  id: number;
  flag_id: number;
  status: "confirmed" | "dismissed" | "undone";
  reviewer: string;
  note: string | null;
  created_at: string;
  code: FlagCode;
  severity: Severity;
  evidence: string;
}

export interface Health {
  status: string;
  demo_mode: boolean;
  /** the Congress Day switches (backend/app/features.py); missing on an older API = off */
  features?: { banglish: boolean; ml_triage: boolean; qr_verify: boolean; savings: boolean };
  providers: Record<"vision" | "text" | "explain_bn", string[]>;
  models: { vision: string; text: string; explain_bn_local: string | null };
  ollama_reachable: boolean;
  web_lookup: { tavily: boolean; perplexity: boolean };
  prompts: Record<string, string>;
  reviewer_login: string;
  /** server speech to text (Whisper large-v3 via NVIDIA) is configured */
  voice?: boolean;
  test_count: number;
  patients: number;
  /** where families' data lives: "temporary" = a file the host wipes when the server sleeps (demo only) */
  storage?: "postgres" | "temporary";
}

export interface EvalResult {
  prompt_version: string;
  model_id: string | null;
  run_at: string;
  images: number;
  labelled_items: number;
  /** null until eval/run_eval.py has enough labelled photos (see status) */
  brand_accuracy: number | null;
  strength_accuracy: number | null;
  expiry_accuracy?: number | null;
  needs_check_rate?: number | null;
  avg_confidence: number | null;
  status?: string;
  /** own | mendeley:tg2hm7n2bs ...: where the labelled photos came from */
  sources?: string[];
  brand_accuracy_ci?: [number, number];
  strength_accuracy_ci?: [number, number];
  expiry_accuracy_ci?: [number, number];
  needs_check_rate_ci?: [number, number];
}

export interface SyntheticEval {
  label: { en: string; bn: string };
  readme: string;
  strip: {
    run_at: string; prompt_version: string; model_id: string | null; n_photos: number | null; labelled_items: number | null;
    brand: Proportion | null; strength: Proportion | null; expiry: Proportion | null; needs_check: Proportion | null;
    by_condition: Record<string, Proportion>;
    second_read: { strength_catch: Proportion | null; expiry_catch: Proportion | null; ran_on_items: number };
    providers: string[];
  } | null;
  bp: {
    run_at: string; prompt_version: string; n_photos: number | null; systolic_accuracy: number | null;
    diastolic_accuracy: number | null; pulse_accuracy: number | null; asked_to_check: number | null; wrong_and_not_flagged: number | null;
  } | null;
}

export interface Proportion {
  label: string;
  k: number;
  n: number;
  p: number;
  ci_low: number;
  ci_high: number;
}

export interface PilotStats {
  households: number;
  medicines?: number;
  proportions: Proportion[];
}

export interface ModelRef {
  provider: string;
  model: string;
}

export interface ModelTask {
  chain: ModelRef[];
  preferred: ModelRef | null;
  last_used: (ModelRef & { at: number; cached?: boolean }) | null;
  choosable: boolean;
}

export interface ModelsInfo {
  tasks: Record<"vision" | "text" | "explain_bn" | "sathi", ModelTask>;
  demo_mode: boolean;
}

export type StepCode =
  | "EMERGENCY_ACTIVE" | "PHARMACIST_REPLIED" | "RESULTS_READY" | "LOW_CONFIDENCE" | "ITEMS_TO_CONFIRM" | "NO_SCAN"
  | "READY_TO_SEND" | "SENT_FOR_REVIEW" | "PASSPORT_NOT_SAVED" | "REFILL_DUE" | "ALL_GOOD";

export interface NextStep {
  code: StepCode;
  params: Record<string, string | number>;
  text: string;
  button: string;
  route: string;
  phrased_by: string;
}

export interface SathiAction {
  label: string;
  route: string | null;
  tel: string | null;
  question_draft: string | null;
}

export interface SathiReply {
  kind: "answer" | "not_in_guide" | "medical_redirect" | "emergency";
  text: string;
  guide_ids: string[];
  actions: SathiAction[];
  source: string;
}

export interface Question {
  id: number;
  patient_id: number;
  text: string;
  created_at: string;
  reply: string | null;
  replied_by: string | null;
  replied_at: string | null;
  reply_seen_at: string | null;
  patient?: { id: number; name: string; name_bn: string | null; age: number; is_demo: boolean } | null;
}

export interface BPReading {
  taken_on: string;
  systolic: number;
  diastolic: number;
}

export interface BPPhotoReading {
  systolic: number | null;
  diastolic: number | null;
  pulse: number | null;
  confidence: number;
  readable: boolean;
  needs_check: boolean;
  model: string;
}

export interface TodayMedicine {
  id: number;
  brand: string;
  generic: string | null;
  strength: string | null;
  per_dose: number;
  purpose: string | null;
  purpose_bn: string | null;
}

export interface Today {
  slots: Record<Slot, TodayMedicine[]>;
  as_needed: TodayMedicine[];
  waiting_approval: number;
  ramadan_status: "requested" | "approved" | null;
  ramadan: {
    sehri: TodayMedicine[];
    iftar: TodayMedicine[];
    not_in_plan: TodayMedicine[];
    note: string | null;
    approved_by: string | null;
    approved_at: string | null;
  } | null;
  patient: { id: number; name: string; name_bn: string | null };
  demo_label: string | null;
}

export interface VisitPrep {
  patient: { id: number; name: string; name_bn: string | null; age: number; conditions: string[] };
  last_visit_at: string | null;
  medicines: { brand: string; generic: string | null; strength: string | null; schedule: Slot[]; per_dose: number;
    prescriber: string | null; purpose: string | null; purpose_bn: string | null }[];
  changes: { kind: "added" | "stopped"; brand: string; generic: string | null; at: string | null; by: string | null }[];
  findings: { code: FlagCode; severity: Severity; brands: string[]; note: string | null; explanation_bn: string | null;
    reviewer: string | null }[];
  bp: BPReading[];
  questions: string[];
  pharmacist_questions: { text: string; reply: string | null; replied_by: string | null }[];
  allergies: string[];
  generated_at: string;
  demo_label: string | null;
}

export interface CleanupItem {
  id: number;
  brand: string;
  generic: string | null;
  strength: string | null;
  expiry: string | null;
  reason: "expired" | "stopped" | "other";
  stopped_by: string | null;
}

export interface EmergencyPage {
  first_name: string;
  first_name_en: string;
  age: number;
  medicines: { generic: string | null; brand: string; strength: string | null; schedule: Slot[]; per_dose: number;
    purpose: string | null; purpose_bn: string | null }[];
  allergies: string[];
  allergies_confirmed: boolean;
  emergency_contact: { name: string | null; phone: string } | null;
  is_demo: boolean;
}

export interface BPTrend {
  n: number;
  above_target: number;
  target: { systolic: number; diastolic: number };
  status: "no_readings" | "too_few" | "falling" | "rising" | "no_clear_change";
  first?: string;
  last?: string;
  mean?: { systolic: number; diastolic: number };
  slope?: Record<"systolic" | "diastolic", { per_week: number; ci_low: number; ci_high: number }>;
}

export interface SecondRead {
  strength: "agree" | "disagree" | "unknown";
  expiry: "agree" | "disagree" | "unknown";
  model: string;
  seen_strengths: string[];
  seen_expiries: string[];
}

export interface CaseSummary {
  summary: { summary: string[]; prescribers: { name: string; medicines: string[] }[]; questions_to_check: string[] } | null;
  source: string | null;
  dropped: string | null;
  collapsed: boolean;
  /** Graph RAG (v2) only: the knowledge-graph facts the summary cites, with their sources */
  facts?: { id: string; text: string; source: string }[];
}

export type CallSlot = "morning" | "noon" | "night";

export interface CallSettings {
  provider: string;
  needs_phone: boolean;
  approved_slots: CallSlot[];
  active: boolean;
  local_time: string | null;
  consent_at: string | null;
  phone: string | null;
  /** the daily phone call, or the daily WhatsApp message */
  channel: "call" | "whatsapp";
  /** true when real WhatsApp messages are sent (keys set); false: the browser simulator */
  whatsapp_live: boolean;
}

export interface WaCheckin {
  id: number;
  status: "sending" | "sent" | "answering" | "completed" | "emergency" | "no_reply" | "failed";
  state: string;
  provider: "whatsapp" | "simulator";
  answers: Partial<Record<CallSlot, "taken" | "missed">>;
  transcript: { from: "us" | "them"; id?: string; text: string; buttons: [string, string][] }[];
}

export interface CallAttempt {
  id: number;
  status: "ringing" | "in_progress" | "completed" | "emergency" | "no_answer" | "failed";
  seq: number;
  steps: string[];
  answers: Partial<Record<CallSlot, "taken" | "missed">>;
}

export interface CallTurn {
  attempt_id: number;
  seq: number;
  status: CallAttempt["status"];
  play: string[];
  prompts: Record<string, { bn: string; en: string }>;
  expects_input: boolean;
  done: boolean;
  answers: CallAttempt["answers"];
}

export interface CallHistory {
  active: boolean;
  local_time: string | null;
  attempts: { day: string; attempt_no: number; status: CallAttempt["status"]; provider: string; answers: CallAttempt["answers"]; created_at: string }[];
  answer_rate: Proportion | null;
}

export interface FlagWhy {
  code: string;
  data_source: string;
  paths: { node: string; type: string; via?: string; source?: string }[][];
}

export interface SavingsRow {
  item_id: number;
  brand: string;
  generic: string;
  strength: string;
  form: string;
  tablets_per_day: number;
  current_mrp_bdt: number;
  alternative: { brand: string; mrp_bdt: number; pack_source: string };
  monthly_bdt: number;
  yearly_bdt: number;
  shown?: boolean; // reviewer list only: ticked for the family
}

export interface Savings {
  items: SavingsRow[];
  total_monthly_bdt: number;
  total_yearly_bdt: number;
  notice_bn: string;
  notice_en: string;
  price_note: string;
  price_as_of: string;
}

export type ActivityKind =
  | "scanned" | "sent_for_review" | "finding_confirmed" | "schedule_approved" | "schedule_updated" | "bp_logged"
  | "pharmacist_replied" | "set_aside" | "visit_done" | "ramadan_requested" | "ramadan_approved" | "ramadan_ended" | "pharmacist_wants_talk";

export interface ActivityEntry {
  kind: ActivityKind;
  n: number | null;
  created_at: string;
}

export interface RamadanRequest {
  patient: { id: number; name: string; name_bn: string | null; age: number; conditions: string[]; is_demo: boolean };
  requested_at: string;
  items: { id: number; brand: string; generic: string | null; strength: string | null; schedule: Slot[]; per_dose: number }[];
}

/** Reviewer only: the latest creatinine and its eGFR (CKD-EPI 2021, computed by the backend). */
export interface KidneyView {
  sex: "female" | "male" | null;
  age: number;
  latest: {
    taken_on: string; creatinine_mg_dl: number; source: "reviewer" | "lab_report"; entered_by: string | null;
    egfr: number | null; stage: string | null;
  } | null;
  needs_sex: boolean;
  tests: number;
  equation: string;
}

/** One taken / not-taken tick by the family. */
export interface DoseTick { item_id: number; day: string; slot: Slot; status: "taken" | "missed"; recorded_at: string }

/** Reviewer only: 14-day adherence from the family's ticks, with 95% Wilson intervals. */
export interface AdherenceSummary {
  days: number;
  medicines: { item_id: number; brand: string; generic: string | null; taken: number; missed: number; recorded: number;
    expected: number; adherence: Proportion | null }[];
  household: { taken: number; missed: number; recorded: number; expected: number; adherence: Proportion | null };
}
