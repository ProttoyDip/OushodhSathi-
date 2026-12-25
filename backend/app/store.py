"""Persistence. Tables: patients, items, flags, reviews, cache, bp_readings.

SQLite (stdlib sqlite3) by default; Postgres (psycopg 3) when DATABASE_URL is set, so data
survives restarts on hosts without a disk. Both run the same SQL: `?` placeholders become
`%s` on Postgres, inserts use RETURNING id, upserts use ON CONFLICT.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import secrets
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .models import (
    CONSENT_VERSION, Flag, MedicineItem, MedicineItemIn, Patient, PatientIn, ReviewerAccount, ReviewIn,
    StoredFlag,
)

DEFAULT_DB = Path(__file__).resolve().parent.parent / "oushodh.db"
OFFICIAL_DOMAINS = Path(__file__).resolve().parent.parent / "data" / "official_domains.csv"

REVIEWER_INVITE_DAYS = 7  # a reviewer invite link works once, for a week
TABLES = ("savings_approval", "official_domain", "family_notice", "recall_alert", "pack_report", "push_subscription", "password_resets", "family_invites", "family_members", "sessions", "audit_log", "job_lock", "rate_counter", "email_queue", "generic_info", "medicine_image", "wa_inbound", "wa_messages", "wa_checkins", "call_attempts", "call_schedules", "dose_events", "kidney_tests", "notifications", "reviewers", "activity", "sathi_events", "questions", "bp_readings", "reviews", "flags", "items", "cache", "patients", "families", "users")

# {id}: auto-increment key, {ref}: foreign key column, {real}: floating point
SCHEMA = """
CREATE TABLE IF NOT EXISTS patients (
  id {id}, name TEXT NOT NULL, name_bn TEXT, age INTEGER NOT NULL,
  district TEXT, conditions TEXT NOT NULL DEFAULT '[]', is_demo INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL, last_checked_at TEXT, family_key TEXT
);
CREATE TABLE IF NOT EXISTS items (
  id {id}, patient_id {ref} NOT NULL REFERENCES patients(id),
  brand TEXT NOT NULL, strength TEXT, form TEXT, expiry TEXT, prescriber TEXT, source TEXT,
  confidence {real} NOT NULL DEFAULT 1, schedule TEXT NOT NULL DEFAULT '[]',
  pills_left INTEGER, doses_per_day {real},
  generic TEXT, drug_class TEXT, match_method TEXT NOT NULL DEFAULT 'not_found',
  match_score {real}, match_source TEXT, prompt_version TEXT, model_id TEXT,
  confirmed INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS flags (
  id {id}, patient_id {ref} NOT NULL REFERENCES patients(id),
  key TEXT NOT NULL, code TEXT NOT NULL, severity TEXT NOT NULL, item_ids TEXT NOT NULL,
  evidence TEXT NOT NULL, routed_to TEXT NOT NULL, data_source TEXT NOT NULL,
  meta TEXT NOT NULL DEFAULT '{{}}', status TEXT NOT NULL DEFAULT 'pending_review',
  active INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL,
  reviewer TEXT, note TEXT, reviewed_at TEXT, explanation_bn TEXT,
  UNIQUE (patient_id, key)
);
CREATE TABLE IF NOT EXISTS reviews (
  id {id}, flag_id {ref} NOT NULL REFERENCES flags(id),
  status TEXT NOT NULL, reviewer TEXT NOT NULL, note TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS cache (
  key TEXT PRIMARY KEY, value TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bp_readings (
  id {id}, patient_id {ref} NOT NULL REFERENCES patients(id),
  taken_on TEXT NOT NULL, systolic INTEGER NOT NULL, diastolic INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS questions (
  id {id}, patient_id {ref} NOT NULL REFERENCES patients(id),
  text TEXT NOT NULL, created_at TEXT NOT NULL,
  reply TEXT, replied_by TEXT, replied_at TEXT, reply_seen_at TEXT
);
CREATE TABLE IF NOT EXISTS activity (
  id {id}, patient_id {ref} NOT NULL REFERENCES patients(id), kind TEXT NOT NULL, n INTEGER,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sathi_events (
  id {id}, patient_id {ref}, kind TEXT NOT NULL, lang TEXT, guide_ids TEXT,
  latency_ms INTEGER, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS reviewers (
  id {id}, name TEXT NOT NULL, role TEXT NOT NULL, reg_no TEXT,
  token_hash TEXT NOT NULL UNIQUE, created_at TEXT NOT NULL, revoked_at TEXT
);
CREATE TABLE IF NOT EXISTS dose_events (
  id {id}, patient_id {ref} NOT NULL REFERENCES patients(id), item_id {ref} NOT NULL REFERENCES items(id),
  day TEXT NOT NULL, slot TEXT NOT NULL, status TEXT NOT NULL, recorded_at TEXT NOT NULL,
  UNIQUE (patient_id, item_id, day, slot)
);
CREATE TABLE IF NOT EXISTS kidney_tests (
  id {id}, patient_id {ref} NOT NULL REFERENCES patients(id), taken_on TEXT NOT NULL,
  creatinine_mg_dl {real} NOT NULL, entered_by TEXT, source TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS recall_alert (
  id {id}, brand TEXT NOT NULL, batch TEXT, maker TEXT, reason TEXT NOT NULL, source_url TEXT NOT NULL,
  issued_on TEXT NOT NULL, created_by TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS official_domain (
  domain TEXT PRIMARY KEY, name TEXT NOT NULL, source_url TEXT NOT NULL, checked_on TEXT NOT NULL,
  added_by TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS pack_report (
  id {id}, brand TEXT NOT NULL, maker TEXT, batch TEXT, expiry TEXT, note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notifications (
  id {id}, patient_id {ref} NOT NULL, kind TEXT NOT NULL, period TEXT NOT NULL, sent_at TEXT NOT NULL,
  UNIQUE (patient_id, kind, period)
);
CREATE TABLE IF NOT EXISTS call_schedules (
  patient_id {ref} PRIMARY KEY REFERENCES patients(id), phone_enc TEXT, local_time TEXT NOT NULL,
  slots TEXT NOT NULL DEFAULT '[]', consent_at TEXT NOT NULL, consent_by TEXT NOT NULL,
  active INTEGER NOT NULL DEFAULT 1, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS call_attempts (
  id {id}, patient_id {ref} NOT NULL REFERENCES patients(id), day TEXT NOT NULL, scheduled_for TEXT NOT NULL,
  attempt_no INTEGER NOT NULL, status TEXT NOT NULL, provider TEXT NOT NULL, provider_call_id TEXT UNIQUE,
  steps TEXT NOT NULL DEFAULT '[]', step_index INTEGER NOT NULL DEFAULT 0, repeated INTEGER NOT NULL DEFAULT 0,
  seq INTEGER NOT NULL DEFAULT 0, answers TEXT NOT NULL DEFAULT '{{}}', created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS wa_checkins (
  id {id}, patient_id {ref} NOT NULL REFERENCES patients(id), day TEXT NOT NULL, provider TEXT NOT NULL,
  status TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'daily', slots TEXT NOT NULL DEFAULT '[]',
  answers TEXT NOT NULL DEFAULT '{{}}', transcript TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS wa_messages (
  wamid TEXT PRIMARY KEY, checkin_id {ref} NOT NULL REFERENCES wa_checkins(id), created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS wa_inbound (
  message_id TEXT PRIMARY KEY, received_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
  id {id}, email TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL, name TEXT NOT NULL,
  locale TEXT NOT NULL DEFAULT 'bn', role TEXT NOT NULL DEFAULT 'family', created_at TEXT NOT NULL,
  email_verified_at TEXT
);
CREATE TABLE IF NOT EXISTS sessions (
  id {id}, user_id {ref} NOT NULL REFERENCES users(id), token_hash TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL, expires_at TEXT NOT NULL, revoked_at TEXT
);
CREATE TABLE IF NOT EXISTS families (
  id {id}, name TEXT NOT NULL, created_by {ref} REFERENCES users(id), created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS family_members (
  family_id {ref} NOT NULL REFERENCES families(id), user_id {ref} NOT NULL REFERENCES users(id),
  role TEXT NOT NULL, joined_at TEXT NOT NULL, PRIMARY KEY (family_id, user_id)
);
CREATE TABLE IF NOT EXISTS family_invites (
  id {id}, family_id {ref} NOT NULL REFERENCES families(id), token_hash TEXT NOT NULL UNIQUE, role TEXT NOT NULL,
  created_by {ref}, created_at TEXT NOT NULL, expires_at TEXT NOT NULL, used_at TEXT, used_by {ref}
);
CREATE TABLE IF NOT EXISTS password_resets (
  id {id}, user_id {ref} NOT NULL REFERENCES users(id), token_hash TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL, expires_at TEXT NOT NULL, used_at TEXT
);
CREATE TABLE IF NOT EXISTS audit_log (
  id {id}, at TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, target TEXT, detail TEXT NOT NULL DEFAULT '{{}}'
);
CREATE TABLE IF NOT EXISTS job_lock (
  name TEXT PRIMARY KEY, locked_until {real}, last_run {real}
);
CREATE TABLE IF NOT EXISTS rate_counter (
  key TEXT NOT NULL, window_start BIGINT NOT NULL, count INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (key, window_start)
);
CREATE TABLE IF NOT EXISTS generic_info (
  generic TEXT PRIMARY KEY, used_for_bn TEXT NOT NULL, used_for_en TEXT NOT NULL, source_url TEXT,
  written_by TEXT NOT NULL, written_at TEXT NOT NULL, approved_by TEXT, approved_at TEXT, review_by TEXT,
  is_demo INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS medicine_image (
  id {id}, brand TEXT NOT NULL, file TEXT NOT NULL, source TEXT NOT NULL, licence TEXT NOT NULL,
  uploaded_by TEXT NOT NULL, uploaded_at TEXT NOT NULL, approved_by TEXT, approved_at TEXT
);
CREATE TABLE IF NOT EXISTS email_queue (
  id {id}, to_addr TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS push_subscription (
  id {id}, patient_id INTEGER NOT NULL REFERENCES patients(id) ON DELETE CASCADE,
  endpoint TEXT NOT NULL UNIQUE, p256dh TEXT NOT NULL, auth TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS savings_approval (
  item_id {ref} NOT NULL, basis TEXT NOT NULL, patient_id {ref} NOT NULL, approved_by TEXT NOT NULL,
  created_at TEXT NOT NULL, PRIMARY KEY (item_id, basis)
);
CREATE TABLE IF NOT EXISTS family_notice (
  id {id}, patient_id {ref} NOT NULL, user_id {ref}, sent_by TEXT NOT NULL, urgent INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
"""

# Columns added after the first release. Applied to fresh and existing databases alike.
ADDED_COLUMNS = {
    # Stage D photo matching: normalised name, brands_full.csv brand, strength, and the pharmacist's aliases
    "medicine_image": {"brand_key": "TEXT", "brand_id": "TEXT", "strength": "TEXT", "aliases": "TEXT"},
    "patients": {
        "family_key": "TEXT",
        "results_seen_at": "TEXT",        # family opened confirmed results
        "passport_seen_at": "TEXT",       # family opened or printed the passport
        "allergies": "TEXT NOT NULL DEFAULT '[]'",
        "allergies_confirmed_by": "TEXT",  # pharmacist who confirmed the family's list
        "allergies_confirmed_at": "TEXT",
        "emergency_contact_name": "TEXT",
        "emergency_contact_phone": "TEXT",
        "emergency_token": "TEXT",        # read-only emergency page; the family can revoke it
        "last_visit_at": "TEXT",          # last doctor visit the family marked
        "visit_questions": "TEXT NOT NULL DEFAULT '[]'",  # the family's questions for the next visit
        "ramadan_status": "TEXT",          # requested | approved (empty: no Ramadan plan)
        "ramadan_requested_at": "TEXT",
        "ramadan_note": "TEXT",            # the clinician's note with the approved plan
        "ramadan_approved_by": "TEXT",
        "ramadan_approved_at": "TEXT",
        "family_email": "TEXT",            # optional; only for "results ready" and the weekly report
        "email_opt_in": "INTEGER NOT NULL DEFAULT 0",
        "consent_at": "TEXT",              # the family accepted the privacy notice at /start
        "consent_version": "TEXT",
        "key_rotated_at": "TEXT",
        "sex": "TEXT",                     # female | male, for eGFR; optional
        "family_id": "{ref}",              # the account family that holds this patient (Stage B); NULL = family-key only
        "claimed_at": "TEXT",              # when an old family-key household moved into a family
        "missed_grace_min": "INTEGER NOT NULL DEFAULT 120",  # Stage F: set by the pharmacist
        "missed_whatsapp": "INTEGER NOT NULL DEFAULT 0",     # missed-dose channels the family turned on
        "missed_email": "INTEGER NOT NULL DEFAULT 0",
        "missed_telegram_chat": "TEXT",
    },
    "reviewers": {  # Prompt 22, Step 2: a reviewer is a user account; this row is their profile and checks
        "user_id": "{ref}",                # set when they accept the invite and choose a password
        "email": "TEXT",
        "status": "TEXT NOT NULL DEFAULT 'revoked'",  # invited | verified | active | revoked (old token rows: revoked)
        "invite_expires_at": "TEXT",       # token_hash holds the invite's hash until it is used
        "checked_on": "TEXT",              # the date the admin checked BMDC / the Pharmacy Council certificate
        "checked_by": "TEXT",
        "is_demo": "INTEGER NOT NULL DEFAULT 0",  # the two demo accounts (DEMO_MODE only)
    },
    "items": {
        "purpose": "TEXT",                # what it is for, written by the reviewing pharmacist
        "purpose_bn": "TEXT",
        "stopped": "INTEGER NOT NULL DEFAULT 0",  # marked stopped/duplicate by the reviewer
        "stopped_by": "TEXT",
        "stopped_at": "TEXT",
        "set_aside": "INTEGER NOT NULL DEFAULT 0",  # family put the strip away (expired or stopped)
        "per_dose": "INTEGER NOT NULL DEFAULT 1",   # tablets each time
        "schedule_approved_by": "TEXT",
        "schedule_approved_at": "TEXT",
        "ramadan_slots": "TEXT NOT NULL DEFAULT '[]'",  # sehri / iftar, set only by a reviewer
        "prescriber_kind": "TEXT NOT NULL DEFAULT 'unknown'",  # doctor | village_doctor | drug_shop | self | unknown
        "second_read": "TEXT",  # JSON: the OCR second reader's verdict on strength and expiry (app/ocr_check.py)
        "frequency": "TEXT",    # as written on the prescription, e.g. "1+0+1" (Stage D)
    },
    "flags": {"opened_at": "TEXT", "reviewer_id": "{ref}", "checklist": "TEXT NOT NULL DEFAULT '[]'"},  # opened_at: review-time evidence
    "reviews": {"seconds": "{real}", "reviewer_id": "{ref}", "checklist": "TEXT NOT NULL DEFAULT '[]'"},  # seconds: opened -> decided
    "bp_readings": {"pulse": "INTEGER", "source": "TEXT"},
    "dose_events": {"source": "TEXT NOT NULL DEFAULT 'app'"},  # app | call | whatsapp (the daily check-in)
    "push_subscription": {"user_id": "{ref}"},  # who turned push on, when signed in; NULL = a family-link device
    "call_schedules": {"channel": "TEXT NOT NULL DEFAULT 'call'"},  # call | whatsapp
}

SQLITE_TYPES = {"id": "INTEGER PRIMARY KEY", "ref": "INTEGER", "real": "REAL"}
PG_TYPES = {"id": "BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY", "ref": "BIGINT", "real": "DOUBLE PRECISION"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_family_key() -> str:
    return secrets.token_urlsafe(16)


class StorageError(RuntimeError):
    """The API would keep real families' data somewhere that gets wiped: refuse to start."""


def check_storage(demo: bool) -> str:
    """Where data lives: "postgres" (survives restarts) or "temporary" (a SQLite file, which a free host's
    disk wipes on every sleep and redeploy). A pilot (DEMO_MODE off) must not run on a file that vanishes:
    without DATABASE_URL it refuses to start, unless OUSHODH_DB names a SQLite file on purpose (local work)."""
    if os.getenv("DATABASE_URL"):
        return "postgres"
    if not demo and not os.getenv("OUSHODH_DB"):
        raise StorageError(
            "DATABASE_URL is not set and DEMO_MODE is off: real families' data would be lost when the server "
            "sleeps or redeploys. Set DATABASE_URL (see docs/DEPLOY.md), or OUSHODH_DB for a local SQLite file.")
    return "temporary"


def token_hash(token: str) -> str:
    """Reviewer tokens are stored only as a SHA-256 hash: a database leak does not leak logins."""
    return hashlib.sha256(token.encode()).hexdigest()


class Store:
    def __init__(self, path: str | Path | None = None, url: str | None = None):
        # an explicit path (tests, scripts) always means SQLite
        self.url = url or (None if path else os.getenv("DATABASE_URL") or None)
        self.pg = bool(self.url)
        self.path = None if self.pg else str(path or os.getenv("OUSHODH_DB") or DEFAULT_DB)
        self._lock = threading.RLock()
        self._connect()
        self._migrate()

    # ---- connection and dialect -----------------------------------------
    def _connect(self) -> None:
        if self.pg:
            import psycopg
            from psycopg.rows import dict_row

            # prepare_threshold=None: poolers in transaction mode (Supabase :6543) reject prepared statements
            self.db = psycopg.connect(self.url, row_factory=dict_row, prepare_threshold=None, connect_timeout=10)
        else:
            self.db = sqlite3.connect(self.path, check_same_thread=False)
            self.db.row_factory = sqlite3.Row
            self.db.execute("PRAGMA foreign_keys = ON")

    def _migrate(self) -> None:
        types = PG_TYPES if self.pg else SQLITE_TYPES
        with self._lock:
            if self.pg:
                self.db.execute(SCHEMA.format(**types))
            else:
                self.db.executescript(SCHEMA.format(**types))
            for table, cols in ADDED_COLUMNS.items():
                if self.pg:
                    for col, ddl in cols.items():
                        self.db.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {col} {ddl.format(**types)}")
                else:
                    have = {r["name"] for r in self.db.execute(f"PRAGMA table_info({table})")}
                    for col, ddl in cols.items():
                        if col not in have:
                            self.db.execute(f"ALTER TABLE {table} ADD COLUMN {col} {ddl.format(**types)}")
            self.db.commit()
        # households created before private links existed get one now
        for r in self._all("SELECT id FROM patients WHERE family_key IS NULL"):
            self._exec("UPDATE patients SET family_key = ? WHERE id = ?", (new_family_key(), r["id"]))

    def _sql(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.pg else sql

    def _run(self, fn):
        """Runs fn() under the lock and commits; rolls back on error. On Postgres a dropped
        connection (idle pooler timeout, database resumed) is reopened once and retried."""
        with self._lock:
            for attempt in (0, 1):
                try:
                    out = fn()
                    self.db.commit()
                    return out
                except Exception as e:
                    if self.pg and attempt == 0 and _is_disconnect(e):
                        self._connect()
                        continue
                    try:
                        self.db.rollback()
                    except Exception:  # noqa: BLE001 - the original error matters, not this one
                        pass
                    raise

    def _exec(self, sql: str, args: tuple = ()) -> int:
        """Returns the number of rows changed."""
        return self._run(lambda: self.db.execute(self._sql(sql), args).rowcount)

    def _insert(self, sql: str, args: tuple = ()) -> int:
        """INSERT ... RETURNING id; returns the new id."""
        return self._run(lambda: self.db.execute(self._sql(sql + " RETURNING id"), args).fetchone()["id"])

    def _all(self, sql: str, args: tuple = ()) -> list[dict]:
        return self._run(lambda: [dict(r) for r in self.db.execute(self._sql(sql), args).fetchall()])

    def _many(self, statements: list[tuple[str, tuple]]) -> None:
        """Several statements in one transaction."""
        def go():
            for sql, args in statements:
                self.db.execute(self._sql(sql), args)
        self._run(go)

    def reset(self) -> None:
        """Drops every table and recreates the schema (seed_demo.py --reset)."""
        self._many([(f"DROP TABLE IF EXISTS {t}", ()) for t in TABLES])
        self._migrate()

    def close(self) -> None:
        self.db.close()

    def audit(self, actor: str, action: str, target: str | None = None, detail: dict | None = None) -> None:
        """Every admin action is written here: who, when, what, on which record, and why. Never patient names."""
        self._insert("INSERT INTO audit_log (at, actor, action, target, detail) VALUES (?, ?, ?, ?, ?)",
                     (now(), actor, action, target, json.dumps(detail or {}, ensure_ascii=False)))

    @property
    def storage(self) -> str:
        return "postgres" if self.pg else "temporary"

    # ---- rate limits that survive restarts and sleeping -------------------
    def rate_hit(self, key: str, limit: int, window: int, at: float | None = None) -> bool:
        """Counts one hit in the current fixed window; False when the key is already over `limit`."""
        t = int(at if at is not None else datetime.now(timezone.utc).timestamp())
        start = t - t % window

        def go():
            n = self.db.execute(self._sql(
                "INSERT INTO rate_counter (key, window_start, count) VALUES (?, ?, 1) "
                "ON CONFLICT (key, window_start) DO UPDATE SET count = rate_counter.count + 1 RETURNING count"),
                (key, start)).fetchone()["count"]
            if n == 1:  # first hit of a new window: drop windows older than two days
                self.db.execute(self._sql("DELETE FROM rate_counter WHERE window_start < ?"), (t - 2 * 86400,))
            return n

        return self._run(go) <= limit

    def rate_count(self, key: str, window: int, at: float | None = None) -> int:
        """The current window's count for a key, without counting a hit."""
        t = int(at if at is not None else datetime.now(timezone.utc).timestamp())
        rows = self._all("SELECT count FROM rate_counter WHERE key = ? AND window_start = ?", (key, t - t % window))
        return rows[0]["count"] if rows else 0

    # ---- public pack check (Stage G): recall alerts from the admin, and reports with no sender --
    def recall_add(self, brand: str, batch: str | None, maker: str | None, reason: str, source_url: str,
                   issued_on: str, created_by: str) -> int:
        return self._insert("INSERT INTO recall_alert (brand, batch, maker, reason, source_url, issued_on, created_by, "
                            "created_at) VALUES (?,?,?,?,?,?,?,?)",
                            (brand, batch, maker, reason, source_url, issued_on, created_by, now()))

    def recalls(self, brand: str | None = None) -> list[dict]:
        if brand is None:
            return self._all("SELECT * FROM recall_alert ORDER BY issued_on DESC, id DESC")
        return self._all("SELECT * FROM recall_alert WHERE LOWER(brand) = LOWER(?) ORDER BY issued_on DESC", (brand,))

    def official_domains(self) -> list[dict]:
        """The sites a pack's QR may be checked against. A new database starts from data/official_domains.csv; a
        removed one stays as active = 0, so the file never brings it back."""
        if not self._all("SELECT domain FROM official_domain LIMIT 1"):
            with OFFICIAL_DOMAINS.open(encoding="utf-8", newline="") as f:
                self._many([("INSERT INTO official_domain (domain, name, source_url, checked_on, added_by) VALUES (?,?,?,?,?) "
                             "ON CONFLICT (domain) DO NOTHING",
                             (r["domain"], r["name"], r["source_url"], r["checked_on"], "seed")) for r in csv.DictReader(f)])
        return self._all("SELECT domain, name, source_url, checked_on, added_by FROM official_domain WHERE active = 1 ORDER BY name")

    def official_domain_put(self, domain: str, name: str, source_url: str, checked_on: str, added_by: str) -> None:
        self.official_domains()  # the seed goes in before the first change
        self._exec("INSERT INTO official_domain (domain, name, source_url, checked_on, added_by) VALUES (?,?,?,?,?) "
                   "ON CONFLICT (domain) DO UPDATE SET name = excluded.name, source_url = excluded.source_url, "
                   "checked_on = excluded.checked_on, added_by = excluded.added_by, active = 1",
                   (domain, name, source_url, checked_on, added_by))

    def official_domain_remove(self, domain: str) -> bool:
        self.official_domains()
        return self._exec("UPDATE official_domain SET active = 0 WHERE domain = ? AND active = 1", (domain,)) > 0

    def pack_report_add(self, brand: str, maker: str | None, batch: str | None, expiry: str | None, note: str) -> None:
        self._insert("INSERT INTO pack_report (brand, maker, batch, expiry, note, created_at) VALUES (?,?,?,?,?,?)",
                     (brand, maker, batch, expiry, note, now()))

    def pack_report_count(self) -> int:
        return self._all("SELECT COUNT(*) AS n FROM pack_report")[0]["n"]

    def rate_count(self, key: str, window: int) -> int:
        """Hits so far in the current window, without counting one."""
        t = int(datetime.now(timezone.utc).timestamp())
        rows = self._all("SELECT count FROM rate_counter WHERE key = ? AND window_start = ?", (key, t - t % window))
        return rows[0]["count"] if rows else 0

    # ---- Web Push devices (one row per browser endpoint) ----------------
    def push_add(self, pid: int, endpoint: str, p256dh: str, auth: str, user_id: int | None = None) -> None:
        self._exec("INSERT INTO push_subscription (patient_id, endpoint, p256dh, auth, created_at, user_id) VALUES (?,?,?,?,?,?) "
                   "ON CONFLICT (endpoint) DO UPDATE SET patient_id = excluded.patient_id, p256dh = excluded.p256dh, "
                   "auth = excluded.auth, user_id = excluded.user_id", (pid, endpoint, p256dh, auth, now(), user_id))

    def push_remove(self, endpoint: str, pid: int | None = None) -> None:
        if pid is None:
            self._exec("DELETE FROM push_subscription WHERE endpoint = ?", (endpoint,))
        else:
            self._exec("DELETE FROM push_subscription WHERE endpoint = ? AND patient_id = ?", (endpoint, pid))

    def push_subscriptions(self, pid: int | None = None) -> list[dict]:
        if pid is None:
            return self._all("SELECT * FROM push_subscription ORDER BY patient_id, id")
        return self._all("SELECT * FROM push_subscription WHERE patient_id = ? ORDER BY id", (pid,))

    # ---- emails waiting for tomorrow's cap ------------------------------
    def email_queue_add(self, to: str, subject: str, body: str) -> None:
        self._insert("INSERT INTO email_queue (to_addr, subject, body, created_at) VALUES (?, ?, ?, ?)",
                     (to, subject, body, now()))

    def email_queue_take(self, limit: int) -> list[dict]:
        return self._all("SELECT * FROM email_queue ORDER BY id LIMIT ?", (limit,))

    def email_queue_delete(self, qid: int) -> None:
        self._exec("DELETE FROM email_queue WHERE id = ?", (qid,))

    def email_queue_count(self) -> int:
        return self._all("SELECT COUNT(*) AS n FROM email_queue")[0]["n"]

    # ---- medicine cards: "What it's for" and pack photos (Stage D) -------
    def generic_info_put(self, generic: str, fields: dict, by: str, is_demo: bool = False) -> None:
        """Writes or rewrites the text; any change takes the approval away until a pharmacist approves again."""
        self._exec(
            "INSERT INTO generic_info (generic, used_for_bn, used_for_en, source_url, review_by, written_by, written_at,"
            " is_demo) VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (generic) DO UPDATE SET used_for_bn = excluded.used_for_bn,"
            " used_for_en = excluded.used_for_en, source_url = excluded.source_url, review_by = excluded.review_by,"
            " written_by = excluded.written_by, written_at = excluded.written_at, is_demo = excluded.is_demo,"
            " approved_by = NULL, approved_at = NULL",
            (generic, fields["used_for_bn"], fields["used_for_en"], fields.get("source_url"), fields.get("review_by"),
             by, now(), int(is_demo)))

    def generic_info_approve(self, generic: str, by: str) -> bool:
        """A year until the next review unless the writer set a date."""
        next_review = (datetime.now(timezone.utc) + timedelta(days=365)).date().isoformat()
        return self._exec("UPDATE generic_info SET approved_by = ?, approved_at = ?, review_by = COALESCE(review_by, ?)"
                          " WHERE generic = ?", (by, now(), next_review, generic)) > 0

    def generic_info_shown(self, generic: str, demo: bool) -> dict | None:
        """Only approved text, not past its review date; demo placeholders only on a demo server."""
        rows = self._all("SELECT * FROM generic_info WHERE generic = ? AND approved_by IS NOT NULL", (generic,))
        if not rows:
            return None
        r = rows[0]
        if (r["is_demo"] and not demo) or (r["review_by"] and r["review_by"] < datetime.now(timezone.utc).date().isoformat()):
            return None
        return r

    def image_add(self, brand: str, file: str, source: str, licence: str, by: str, *, brand_key: str,
                  brand_id: str | None, strength: str) -> int:
        return self._insert("INSERT INTO medicine_image (brand, file, source, licence, uploaded_by, uploaded_at,"
                            " brand_key, brand_id, strength, aliases) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '[]')",
                            (brand, file, source, licence, by, now(), brand_key, brand_id, strength))

    def image_set_aliases(self, iid: int, aliases: list[str]) -> bool:
        return self._exec("UPDATE medicine_image SET aliases = ? WHERE id = ?",
                          (json.dumps(aliases, ensure_ascii=False), iid)) > 0

    def approved_images(self) -> list[dict]:
        """Matching data only (no bytes), newest approval first."""
        return self._all("SELECT id, brand_key, brand_id, strength, aliases FROM medicine_image"
                         " WHERE approved_by IS NOT NULL ORDER BY approved_at DESC, id DESC")

    def photo_usage(self) -> dict:
        r = self._all("SELECT COUNT(*) AS n, COALESCE(SUM(LENGTH(file)), 0) AS chars FROM medicine_image")[0]
        return {"photos": int(r["n"]), "chars": int(r["chars"])}

    def image_approve(self, iid: int, by: str) -> bool:
        return self._exec("UPDATE medicine_image SET approved_by = ?, approved_at = ? WHERE id = ?", (by, now(), iid)) > 0

    def image_get(self, iid: int) -> dict | None:
        rows = self._all("SELECT * FROM medicine_image WHERE id = ?", (iid,))
        return rows[0] if rows else None

    def library(self) -> dict:
        """Everything, approved or not, for the team's library page (no image bytes)."""
        return {"generic_info": self._all("SELECT * FROM generic_info ORDER BY generic"),
                "images": self._all("SELECT id, brand, strength, aliases, brand_id, source, licence, uploaded_by, uploaded_at, approved_by, approved_at"
                                    " FROM medicine_image ORDER BY id DESC")}

    # ---- patients -------------------------------------------------------
    def _patient(self, r: dict) -> Patient:
        d = {k: v for k, v in r.items() if k in Patient.model_fields}
        d["conditions"] = json.loads(r["conditions"])
        d["allergies"] = json.loads(r.get("allergies") or "[]")
        d["visit_questions"] = json.loads(r.get("visit_questions") or "[]")
        d["is_demo"] = bool(r["is_demo"])
        for col in ("email_opt_in", "missed_whatsapp", "missed_email"):
            d[col] = bool(r.get(col))
        return Patient(**d)

    def update_patient(self, pid: int, **fields) -> Patient | None:
        for col in ("allergies", "visit_questions"):
            if col in fields:
                fields[col] = json.dumps(fields[col], ensure_ascii=False)
        for col in ("email_opt_in", "missed_whatsapp", "missed_email"):
            if col in fields:
                fields[col] = int(bool(fields[col]))
        if fields:
            sets = ", ".join(f"{k} = ?" for k in fields)
            self._exec(f"UPDATE patients SET {sets} WHERE id = ?", (*fields.values(), pid))
        return self.get_patient(pid)

    def emergency_token(self, pid: int) -> str | None:
        rows = self._all("SELECT emergency_token FROM patients WHERE id = ?", (pid,))
        return rows[0]["emergency_token"] if rows else None

    def patient_by_emergency_token(self, token: str) -> Patient | None:
        rows = self._all("SELECT * FROM patients WHERE emergency_token = ?", (token,))
        return self._patient(rows[0]) if rows else None

    def create_patient(self, p: PatientIn, family_email: str | None = None, email_opt_in: bool = False,
                       consent: bool = False) -> Patient:
        ts = now()
        pid = self._insert(
            "INSERT INTO patients (name, name_bn, age, district, conditions, is_demo, created_at, family_key, "
            "family_email, email_opt_in, consent_at, consent_version) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (p.name, p.name_bn, p.age, p.district, json.dumps(p.conditions), int(p.is_demo), ts, new_family_key(),
             family_email, int(bool(family_email and email_opt_in)),
             ts if consent else None, CONSENT_VERSION if consent else None),
        )
        return self.get_patient(pid)  # type: ignore[return-value]

    def rotate_family_key(self, pid: int) -> str:
        """A new private link; the old one stops working at once (a link was shared too widely)."""
        key = new_family_key()
        self._exec("UPDATE patients SET family_key = ?, key_rotated_at = ? WHERE id = ?", (key, now(), pid))
        return key

    def delete_household(self, pid: int) -> None:
        """Everything about a household is removed, then the household itself (the family's right to delete)."""
        self.reset_household(pid)
        self._many([
            ("DELETE FROM notifications WHERE patient_id = ?", (pid,)),
            ("DELETE FROM patients WHERE id = ?", (pid,)),
        ])

    def get_patient(self, pid: int) -> Patient | None:
        rows = self._all("SELECT * FROM patients WHERE id = ?", (pid,))
        return self._patient(rows[0]) if rows else None

    def family_key(self, pid: int) -> str | None:
        rows = self._all("SELECT family_key FROM patients WHERE id = ?", (pid,))
        return rows[0]["family_key"] if rows else None

    def list_patients(self) -> list[Patient]:
        return [self._patient(r) for r in self._all("SELECT * FROM patients ORDER BY id")]

    def real_household_count(self) -> int:
        """Households that are not seed data (SYNTHETIC_DATA_ONLY refuses to start if any exist)."""
        return self._all("SELECT COUNT(*) AS n FROM patients WHERE is_demo = 0")[0]["n"]

    def mark_checked(self, pid: int) -> None:
        self._exec("UPDATE patients SET last_checked_at = ? WHERE id = ?", (now(), pid))

    # ---- items ----------------------------------------------------------
    def _item(self, r: dict) -> MedicineItem:
        d = dict(r)
        d["schedule"] = json.loads(d["schedule"])
        d["ramadan_slots"] = json.loads(d.get("ramadan_slots") or "[]")
        d["second_read"] = json.loads(d["second_read"]) if d.get("second_read") else None
        for b in ("confirmed", "stopped", "set_aside"):
            d[b] = bool(d[b])
        return MedicineItem(**d)

    def add_item(self, pid: int, item: MedicineItemIn, **match) -> MedicineItem:
        """`match` holds generic, drug_class, match_method, match_score, match_source,
        prompt_version, model_id, confirmed."""
        cols = dict(item.model_dump(), **match)
        cols["schedule"] = json.dumps(cols.get("schedule") or [])
        if isinstance(cols.get("second_read"), dict):
            cols["second_read"] = json.dumps(cols["second_read"])
        cols["confirmed"] = int(bool(cols.get("confirmed", False)))
        cols["patient_id"] = pid
        cols["created_at"] = now()
        names = ", ".join(cols)
        marks = ", ".join("?" for _ in cols)
        item_id = self._insert(f"INSERT INTO items ({names}) VALUES ({marks})", tuple(cols.values()))
        return self.get_item(item_id)  # type: ignore[return-value]

    def get_item(self, item_id: int) -> MedicineItem | None:
        rows = self._all("SELECT * FROM items WHERE id = ?", (item_id,))
        return self._item(rows[0]) if rows else None

    def list_items(self, pid: int, confirmed_only: bool = False) -> list[MedicineItem]:
        sql = "SELECT * FROM items WHERE patient_id = ?" + (" AND confirmed = 1" if confirmed_only else "")
        return [self._item(r) for r in self._all(sql + " ORDER BY id", (pid,))]

    def newest_item_at(self, pid: int, confirmed_only: bool = False) -> str | None:
        sql = "SELECT MAX(created_at) AS t FROM items WHERE patient_id = ?"
        if confirmed_only:
            sql += " AND confirmed = 1"
        rows = self._all(sql, (pid,))
        return rows[0]["t"] if rows else None

    def update_item(self, item_id: int, **fields) -> MedicineItem | None:
        if not fields:
            return self.get_item(item_id)
        for col in ("schedule", "ramadan_slots"):
            if col in fields:
                fields[col] = json.dumps(fields[col])
        for b in ("confirmed", "stopped", "set_aside"):
            if b in fields:
                fields[b] = int(bool(fields[b]))
        sets = ", ".join(f"{k} = ?" for k in fields)
        self._exec(f"UPDATE items SET {sets} WHERE id = ?", (*fields.values(), item_id))
        return self.get_item(item_id)

    def clear_items(self, pid: int) -> None:
        self._exec("DELETE FROM dose_events WHERE patient_id = ?", (pid,))  # they point at the items
        self._exec("DELETE FROM items WHERE patient_id = ?", (pid,))

    def delete_item(self, item_id: int) -> bool:
        self._exec("DELETE FROM dose_events WHERE item_id = ?", (item_id,))
        return self._exec("DELETE FROM items WHERE id = ?", (item_id,)) > 0

    # ---- flags ----------------------------------------------------------
    def _flag(self, r: dict) -> StoredFlag:
        d = dict(r)
        d["item_ids"] = json.loads(d["item_ids"])
        d["meta"] = json.loads(d["meta"])
        d["active"] = bool(d["active"])
        d["checklist"] = json.loads(d.get("checklist") or "[]")
        return StoredFlag(**d)

    def sync_flags(self, pid: int, flags: list[Flag]) -> list[StoredFlag]:
        """Upsert flags by key. A flag that already exists keeps its review decision;
        a flag the rules no longer produce is marked inactive (resolved), not deleted."""
        keys = [f.key for f in flags]
        statements = [(
            """INSERT INTO flags (patient_id, key, code, severity, item_ids, evidence, routed_to,
                                  data_source, meta, created_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT (patient_id, key) DO UPDATE SET
                 item_ids = excluded.item_ids, evidence = excluded.evidence,
                 meta = excluded.meta, active = 1""",
            (pid, f.key, f.code, f.severity, json.dumps(f.item_ids), f.evidence, f.routed_to,
             f.data_source, json.dumps(f.meta), now()),
        ) for f in flags]
        marks = ", ".join("?" for _ in keys) or "''"
        statements.append((f"UPDATE flags SET active = 0 WHERE patient_id = ? AND key NOT IN ({marks})", (pid, *keys)))
        self._many(statements)
        return self.list_flags(pid)

    def list_flags(self, pid: int | None = None, statuses: tuple[str, ...] | None = None,
                   active_only: bool = True) -> list[StoredFlag]:
        sql, args = "SELECT * FROM flags WHERE 1=1", []
        if pid is not None:
            sql += " AND patient_id = ?"
            args.append(pid)
        if statuses:
            sql += f" AND status IN ({', '.join('?' for _ in statuses)})"
            args += list(statuses)
        if active_only:
            sql += " AND active = 1"
        sql += " ORDER BY CASE severity WHEN 'red' THEN 0 ELSE 1 END, created_at, id"
        return [self._flag(r) for r in self._all(sql, tuple(args))]

    def get_flag(self, flag_id: int) -> StoredFlag | None:
        rows = self._all("SELECT * FROM flags WHERE id = ?", (flag_id,))
        return self._flag(rows[0]) if rows else None

    def mark_flag_opened(self, flag_id: int) -> None:
        """First time a reviewer opens a finding: the start of the review-time clock."""
        self._exec("UPDATE flags SET opened_at = ? WHERE id = ? AND opened_at IS NULL", (now(), flag_id))

    def review_flag(self, flag_id: int, review: ReviewIn, explanation_bn: str | None,
                    seconds: float | None = None, reviewer_id: int | None = None) -> StoredFlag:
        ts = now()
        checklist = json.dumps(sorted(set(getattr(review, "checklist", []) or [])))
        self._many([
            ("UPDATE flags SET status = ?, reviewer = ?, reviewer_id = ?, note = ?, reviewed_at = ?, "
             "explanation_bn = ?, checklist = ? WHERE id = ?",
             (review.status, review.reviewer, reviewer_id, review.note, ts, explanation_bn, checklist, flag_id)),
            ("INSERT INTO reviews (flag_id, status, reviewer, reviewer_id, note, created_at, seconds, checklist) "
             "VALUES (?,?,?,?,?,?,?,?)",
             (flag_id, review.status, review.reviewer, reviewer_id, review.note, ts, seconds, checklist)),
        ])
        return self.get_flag(flag_id)  # type: ignore[return-value]

    def undo_review(self, flag_id: int, reviewer: str, reviewer_id: int | None = None) -> StoredFlag:
        ts = now()
        self._many([
            ("UPDATE flags SET status = 'pending_review', reviewer = NULL, reviewer_id = NULL, note = NULL, "
             "reviewed_at = NULL, explanation_bn = NULL, checklist = '[]' WHERE id = ?", (flag_id,)),
            ("INSERT INTO reviews (flag_id, status, reviewer, reviewer_id, note, created_at) VALUES (?,?,?,?,?,?)",
             (flag_id, "undone", reviewer, reviewer_id, None, ts)),
        ])
        return self.get_flag(flag_id)  # type: ignore[return-value]

    def review_seconds(self) -> list[float]:
        rows = self._all("SELECT seconds FROM reviews WHERE seconds IS NOT NULL AND status IN ('confirmed', 'dismissed')")
        return [float(r["seconds"]) for r in rows]

    def reviews_by(self, reviewer: str) -> int:
        rows = self._all("SELECT COUNT(*) AS n FROM reviews WHERE reviewer = ? AND status IN ('confirmed', 'dismissed')",
                         (reviewer,))
        return int(rows[0]["n"]) if rows else 0

    def list_reviews(self, pid: int) -> list[dict]:
        return self._all(
            """SELECT r.*, f.code, f.severity, f.evidence FROM reviews r JOIN flags f ON f.id = r.flag_id
               WHERE f.patient_id = ? ORDER BY r.created_at DESC, r.id DESC""", (pid,),
        )

    # ---- BP readings ----------------------------------------------------
    def add_bp(self, pid: int, taken_on: str, systolic: int, diastolic: int,
               pulse: int | None = None, source: str = "manual") -> None:
        self._exec("INSERT INTO bp_readings (patient_id, taken_on, systolic, diastolic, pulse, source) "
                   "VALUES (?,?,?,?,?,?)", (pid, taken_on, systolic, diastolic, pulse, source))

    def list_bp(self, pid: int, limit: int = 7, since: str | None = None) -> list[dict]:
        sql, args = "SELECT taken_on, systolic, diastolic FROM bp_readings WHERE patient_id = ?", [pid]
        if since:
            sql += " AND taken_on >= ?"
            args.append(since)
        rows = self._all(sql + " ORDER BY taken_on DESC, id DESC LIMIT ?", (*args, limit))
        return list(reversed(rows))

    # ---- taken / missed ticks: one row per (medicine, day, slot); a second tap updates it --
    def record_dose(self, pid: int, item_id: int, day: str, slot: str, status: str, source: str = "app") -> dict:
        self._exec(
            "INSERT INTO dose_events (patient_id, item_id, day, slot, status, recorded_at, source) VALUES (?,?,?,?,?,?,?) "
            "ON CONFLICT (patient_id, item_id, day, slot) DO UPDATE SET status = excluded.status, "
            "recorded_at = excluded.recorded_at, source = excluded.source", (pid, item_id, day, slot, status, now(), source))
        return self._all("SELECT item_id, day, slot, status, recorded_at, source FROM dose_events WHERE patient_id = ? "
                         "AND item_id = ? AND day = ? AND slot = ?", (pid, item_id, day, slot))[0]

    def list_doses(self, pid: int, since: str) -> list[dict]:
        return self._all("SELECT item_id, day, slot, status, recorded_at, source FROM dose_events WHERE patient_id = ? "
                         "AND day >= ? ORDER BY day, item_id, slot", (pid, since))

    # ---- daily check-in calls (app/voice_calls): consent + schedule, and one row per call ---------
    def get_call_schedule(self, pid: int) -> dict | None:
        rows = self._all("SELECT * FROM call_schedules WHERE patient_id = ?", (pid,))
        return rows[0] if rows else None

    def set_call_schedule(self, pid: int, local_time: str, consent_by: str, phone_enc: str | None,
                          keep_phone: bool) -> dict:
        ts = now()
        old = self.get_call_schedule(pid)
        enc = old["phone_enc"] if (keep_phone and old) else phone_enc
        if old:
            self._exec("UPDATE call_schedules SET local_time = ?, consent_by = ?, consent_at = ?, phone_enc = ?, "
                       "active = 1, updated_at = ? WHERE patient_id = ?", (local_time, consent_by, ts, enc, ts, pid))
        else:
            self._exec("INSERT INTO call_schedules (patient_id, phone_enc, local_time, consent_at, consent_by, active, "
                       "updated_at) VALUES (?,?,?,?,?,1,?)", (pid, enc, local_time, ts, consent_by, ts))
        return self.get_call_schedule(pid)  # type: ignore[return-value]

    def set_checkin_channel(self, pid: int, channel: str) -> None:
        self._exec("UPDATE call_schedules SET channel = ? WHERE patient_id = ?", (channel, pid))

    # ---- WhatsApp check-ins (app/whatsapp_checkin) ------------------------------------------------
    def add_checkin(self, pid: int, day: str, provider: str, slots: list[str]) -> dict:
        ts = now()
        cid = self._insert("INSERT INTO wa_checkins (patient_id, day, provider, status, slots, created_at, updated_at) "
                           "VALUES (?,?,?,?,?,?,?)", (pid, day, provider, "sending", json.dumps(slots), ts, ts))
        return self.get_checkin(cid)  # type: ignore[return-value]

    def get_checkin(self, cid: int) -> dict | None:
        rows = self._all("SELECT * FROM wa_checkins WHERE id = ?", (cid,))
        return self._checkin(rows[0]) if rows else None

    def update_checkin(self, cid: int, **fields) -> dict:
        allowed = {"status", "state", "answers", "transcript"}
        sets = {k: (json.dumps(v, ensure_ascii=False) if k in ("answers", "transcript") else v)
                for k, v in fields.items() if k in allowed}
        if sets:
            cols = ", ".join(f"{k} = ?" for k in sets)
            self._exec(f"UPDATE wa_checkins SET {cols}, updated_at = ? WHERE id = ?", (*sets.values(), now(), cid))
        return self.get_checkin(cid)  # type: ignore[return-value]

    def list_checkins(self, pid: int, since_day: str = "0000-00-00", day: str | None = None) -> list[dict]:
        sql, args = "SELECT * FROM wa_checkins WHERE patient_id = ? AND day >= ?", [pid, since_day]
        if day:
            sql += " AND day = ?"
            args.append(day)
        return [self._checkin(r) for r in self._all(sql + " ORDER BY id", tuple(args))]

    def link_wa_message(self, wamid: str, cid: int) -> None:
        self._exec("INSERT INTO wa_messages (wamid, checkin_id, created_at) VALUES (?,?,?) ON CONFLICT (wamid) DO NOTHING",
                   (wamid, cid, now()))

    def checkin_for_message(self, wamid: str) -> dict | None:
        rows = self._all("SELECT checkin_id FROM wa_messages WHERE wamid = ?", (wamid,))
        return self.get_checkin(rows[0]["checkin_id"]) if rows else None

    def first_time_inbound(self, message_id: str) -> bool:
        """True the first time a WhatsApp message id is seen (Meta may deliver a webhook more than once)."""
        if self._all("SELECT 1 FROM wa_inbound WHERE message_id = ?", (message_id,)):
            return False
        self._exec("INSERT INTO wa_inbound (message_id, received_at) VALUES (?,?) ON CONFLICT (message_id) DO NOTHING",
                   (message_id, now()))
        return True

    @staticmethod
    def _checkin(row: dict) -> dict:
        return {**row, "slots": json.loads(row["slots"] or "[]"), "answers": json.loads(row["answers"] or "{}"),
                "transcript": json.loads(row["transcript"] or "[]")}

    def stop_calls(self, pid: int) -> None:
        """The family stops calls: no more calls, and the number is erased at once."""
        self._exec("UPDATE call_schedules SET active = 0, phone_enc = NULL, updated_at = ? WHERE patient_id = ?",
                   (now(), pid))

    def active_call_schedules(self) -> list[dict]:
        return self._all("SELECT * FROM call_schedules WHERE active = 1 ORDER BY patient_id")

    def add_call_attempt(self, pid: int, day: str, scheduled_for: str, attempt_no: int, provider: str,
                         steps: list[str]) -> int:
        ts = now()
        return self._insert(
            "INSERT INTO call_attempts (patient_id, day, scheduled_for, attempt_no, status, provider, steps, "
            "created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (pid, day, scheduled_for, attempt_no, "ringing", provider, json.dumps(steps), ts, ts))

    def get_call_attempt(self, aid: int) -> dict | None:
        rows = self._all("SELECT * FROM call_attempts WHERE id = ?", (aid,))
        return self._attempt(rows[0]) if rows else None

    def call_attempt_by_provider_id(self, provider_call_id: str) -> dict | None:
        rows = self._all("SELECT * FROM call_attempts WHERE provider_call_id = ?", (provider_call_id,))
        return self._attempt(rows[0]) if rows else None

    def update_call_attempt(self, aid: int, **fields) -> None:
        allowed = {"status", "provider_call_id", "step_index", "repeated", "seq", "answers"}
        sets = {k: (json.dumps(v) if k == "answers" else v) for k, v in fields.items() if k in allowed}
        if sets:
            cols = ", ".join(f"{k} = ?" for k in sets)
            self._exec(f"UPDATE call_attempts SET {cols}, updated_at = ? WHERE id = ?", (*sets.values(), now(), aid))

    def list_call_attempts(self, pid: int, since_day: str = "0000-00-00", day: str | None = None) -> list[dict]:
        sql, args = "SELECT * FROM call_attempts WHERE patient_id = ? AND day >= ?", [pid, since_day]
        if day:
            sql += " AND day = ?"
            args.append(day)
        return [self._attempt(r) for r in self._all(sql + " ORDER BY id", tuple(args))]

    def count_call_attempts(self, day: str) -> int:
        """Calls on this day across all households (CALLS_DAILY_CAP)."""
        return self._all("SELECT COUNT(*) AS n FROM call_attempts WHERE day = ?", (day,))[0]["n"]

    @staticmethod
    def _attempt(row: dict) -> dict:
        return {**row, "steps": json.loads(row["steps"] or "[]"), "answers": json.loads(row["answers"] or "{}")}

    # ---- kidney tests: creatinine only; eGFR is computed on read (app/kidney.py) --
    def add_kidney_test(self, pid: int, taken_on: str, creatinine_mg_dl: float, entered_by: str | None,
                        source: str) -> dict:
        kid = self._insert("INSERT INTO kidney_tests (patient_id, taken_on, creatinine_mg_dl, entered_by, source, "
                           "created_at) VALUES (?,?,?,?,?,?)", (pid, taken_on, creatinine_mg_dl, entered_by, source, now()))
        return self._all("SELECT * FROM kidney_tests WHERE id = ?", (kid,))[0]

    def list_kidney_tests(self, pid: int) -> list[dict]:
        return self._all("SELECT * FROM kidney_tests WHERE patient_id = ? ORDER BY taken_on DESC, id DESC", (pid,))

    def latest_kidney_test(self, pid: int) -> dict | None:
        rows = self.list_kidney_tests(pid)
        return rows[0] if rows else None

    # ---- questions to the pharmacist -----------------------------------
    def add_question(self, pid: int, text: str) -> dict:
        qid = self._insert("INSERT INTO questions (patient_id, text, created_at) VALUES (?,?,?)", (pid, text, now()))
        return self.get_question(qid)  # type: ignore[return-value]

    def get_question(self, qid: int) -> dict | None:
        rows = self._all("SELECT * FROM questions WHERE id = ?", (qid,))
        return rows[0] if rows else None

    def list_questions(self, pid: int | None = None, open_only: bool = False) -> list[dict]:
        sql, args = "SELECT * FROM questions WHERE 1=1", []
        if pid is not None:
            sql += " AND patient_id = ?"
            args.append(pid)
        if open_only:
            sql += " AND reply IS NULL"
        return self._all(sql + " ORDER BY created_at DESC, id DESC", tuple(args))

    def reply_question(self, qid: int, reply: str, reviewer: str) -> dict:
        self._exec("UPDATE questions SET reply = ?, replied_by = ?, replied_at = ?, reply_seen_at = NULL WHERE id = ?",
                   (reply, reviewer, now(), qid))
        return self.get_question(qid)  # type: ignore[return-value]

    def mark_replies_seen(self, pid: int) -> None:
        self._exec("UPDATE questions SET reply_seen_at = ? WHERE patient_id = ? AND reply IS NOT NULL "
                   "AND reply_seen_at IS NULL", (now(), pid))

    # ---- activity: anonymised milestones for the family (a kind and a count, never names) --
    def log_activity(self, pid: int, kind: str, n: int | None = None) -> None:
        self._exec("INSERT INTO activity (patient_id, kind, n, created_at) VALUES (?,?,?,?)", (pid, kind, n, now()))

    def list_activity(self, pid: int, limit: int = 30) -> list[dict]:
        return self._all("SELECT kind, n, created_at FROM activity WHERE patient_id = ? "
                         "ORDER BY created_at DESC, id DESC LIMIT ?", (pid, limit))

    def savings_approvals(self, pid: int) -> set[tuple[int, str]]:
        return {(r["item_id"], r["basis"]) for r in self._all("SELECT item_id, basis FROM savings_approval WHERE patient_id = ?", (pid,))}

    def savings_approve(self, pid: int, item_id: int, basis: str, show: bool, by: str) -> None:
        if show:
            self._exec("INSERT INTO savings_approval (item_id, basis, patient_id, approved_by, created_at) VALUES (?,?,?,?,?) "
                       "ON CONFLICT (item_id, basis) DO NOTHING", (item_id, basis, pid, by, now()))
        else:
            self._exec("DELETE FROM savings_approval WHERE item_id = ? AND patient_id = ?", (item_id, pid))

    def reset_household(self, pid: int) -> None:
        """Back to an empty household (the demo reset). The patient row and its keys stay."""
        self._many([
            ("DELETE FROM reviews WHERE flag_id IN (SELECT id FROM flags WHERE patient_id = ?)", (pid,)),
            ("DELETE FROM flags WHERE patient_id = ?", (pid,)),
            ("DELETE FROM dose_events WHERE patient_id = ?", (pid,)),
            ("DELETE FROM call_attempts WHERE patient_id = ?", (pid,)),
            ("DELETE FROM wa_messages WHERE checkin_id IN (SELECT id FROM wa_checkins WHERE patient_id = ?)", (pid,)),
            ("DELETE FROM wa_checkins WHERE patient_id = ?", (pid,)),
            ("DELETE FROM call_schedules WHERE patient_id = ?", (pid,)),
            ("DELETE FROM push_subscription WHERE patient_id = ?", (pid,)),
            ("DELETE FROM family_notice WHERE patient_id = ?", (pid,)),
            ("DELETE FROM savings_approval WHERE patient_id = ?", (pid,)),
            ("DELETE FROM job_lock WHERE name = ?", (f"family_notice:{pid}",)),
            ("DELETE FROM items WHERE patient_id = ?", (pid,)),
            ("DELETE FROM bp_readings WHERE patient_id = ?", (pid,)),
            ("DELETE FROM questions WHERE patient_id = ?", (pid,)),
            ("DELETE FROM sathi_events WHERE patient_id = ?", (pid,)),
            ("DELETE FROM activity WHERE patient_id = ?", (pid,)),
            ("DELETE FROM notifications WHERE patient_id = ?", (pid,)),
            ("DELETE FROM kidney_tests WHERE patient_id = ?", (pid,)),
            ("UPDATE patients SET last_checked_at = NULL, results_seen_at = NULL, passport_seen_at = NULL, "
             "visit_questions = '[]', last_visit_at = NULL, ramadan_status = NULL, ramadan_requested_at = NULL, "
             "ramadan_note = NULL, ramadan_approved_by = NULL, ramadan_approved_at = NULL WHERE id = ?", (pid,)),
        ])

    # ---- Sathi events (anonymised: kind, language and guide ids, never the text) --
    def log_sathi_event(self, pid: int | None, kind: str, lang: str, guide_ids: list[str], latency_ms: int) -> None:
        self._exec("INSERT INTO sathi_events (patient_id, kind, lang, guide_ids, latency_ms, created_at) "
                   "VALUES (?,?,?,?,?,?)", (pid, kind, lang, json.dumps(guide_ids), latency_ms, now()))

    def last_sathi_event(self, pid: int, kind: str) -> str | None:
        rows = self._all("SELECT created_at FROM sathi_events WHERE patient_id = ? AND kind = ? "
                         "ORDER BY created_at DESC LIMIT 1", (pid, kind))
        return rows[0]["created_at"] if rows else None

    def sathi_event_counts(self) -> dict[str, int]:
        return {r["kind"]: r["n"] for r in self._all("SELECT kind, COUNT(*) AS n FROM sathi_events GROUP BY kind")}

    # ---- reviewers: user accounts with a checked profile (Prompt 22, Step 2) ----
    def _reviewer(self, r: dict) -> ReviewerAccount:
        return ReviewerAccount(**{k: v for k, v in r.items() if k in ReviewerAccount.model_fields})

    def get_reviewer(self, rid: int) -> ReviewerAccount | None:
        rows = self._all("SELECT * FROM reviewers WHERE id = ?", (rid,))
        return self._reviewer(rows[0]) if rows else None

    def list_reviewers(self) -> list[ReviewerAccount]:
        return [self._reviewer(r) for r in self._all("SELECT * FROM reviewers WHERE is_demo = 0 ORDER BY id")]

    def reviewer_by_user(self, uid: int) -> ReviewerAccount | None:
        rows = self._all("SELECT * FROM reviewers WHERE user_id = ?", (uid,))
        return self._reviewer(rows[0]) if rows else None

    def reviewer_by_invite(self, token: str) -> dict | None:
        rows = self._all("SELECT * FROM reviewers WHERE token_hash = ?", (token_hash(token),))
        return rows[0] if rows else None

    def _new_invite(self) -> tuple[str, str]:
        token = secrets.token_urlsafe(24)
        expires = (datetime.now(timezone.utc) + timedelta(days=REVIEWER_INVITE_DAYS)).isoformat(timespec="seconds")
        return token, expires

    def invite_reviewer(self, name: str, email: str, role: str, reg_no: str) -> tuple[ReviewerAccount, str]:
        """The invite link's token is returned once; only its hash is stored."""
        token, expires = self._new_invite()
        rid = self._insert("INSERT INTO reviewers (name, role, reg_no, email, token_hash, status, invite_expires_at, "
                           "created_at) VALUES (?,?,?,?,?,'invited',?,?)",
                           (name.strip(), role, reg_no.strip(), email, token_hash(token), expires, now()))
        return self.get_reviewer(rid), token  # type: ignore[return-value]

    def reinvite_reviewer(self, rid: int) -> str:
        """A new link (lost, expired or revoked); the old one stops working and the check must be done again."""
        token, expires = self._new_invite()
        self._exec("UPDATE reviewers SET token_hash = ?, invite_expires_at = ?, status = 'invited', checked_on = NULL, "
                   "checked_by = NULL, revoked_at = NULL WHERE id = ?", (token_hash(token), expires, rid))
        return token

    def accept_reviewer_invite(self, rid: int, uid: int) -> str:
        """Spends the invite (its hash is replaced) and links the account. Active only once checked."""
        self._exec("UPDATE reviewers SET user_id = ?, token_hash = ?, "
                   "status = CASE WHEN status = 'verified' THEN 'active' ELSE status END WHERE id = ?",
                   (uid, token_hash(secrets.token_urlsafe(24)), rid))
        return self.get_reviewer(rid).status  # type: ignore[union-attr]

    def verify_reviewer(self, rid: int, checked_on: str, by: str) -> ReviewerAccount | None:
        self._exec("UPDATE reviewers SET checked_on = ?, checked_by = ?, "
                   "status = CASE WHEN user_id IS NULL THEN 'verified' ELSE 'active' END "
                   "WHERE id = ? AND status IN ('invited', 'verified')", (checked_on, by, rid))
        return self.get_reviewer(rid)

    def revoke_reviewer(self, rid: int) -> ReviewerAccount | None:
        """Locked out at once: every session of the account ends too."""
        rev = self.get_reviewer(rid)
        if rev is None:
            return None
        stamp = now()
        self._many([
            ("UPDATE reviewers SET status = 'revoked', revoked_at = ?, token_hash = ? WHERE id = ?",
             (stamp, token_hash(secrets.token_urlsafe(24)), rid)),
            ("UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL", (stamp, rev.user_id)),
        ])
        return self.get_reviewer(rid)

    def demo_reviewer(self, role: str) -> int:
        """The demo pharmacist or doctor account (user id), made on first use. It has no usable password (signed
        in only through the demo button) and is refused whenever DEMO_MODE is off."""
        email = f"demo-{role}@demo.invalid"
        rows = self._all("SELECT id FROM users WHERE email = ?", (email,))
        if rows:
            return rows[0]["id"]
        name = "Demo pharmacist" if role == "pharmacist" else "Demo doctor"
        uid = self._insert("INSERT INTO users (email, password_hash, name, locale, role, created_at) "
                           "VALUES (?, '!', ?, 'bn', ?, ?)", (email, name, f"reviewer_{role}", now()))
        self._insert("INSERT INTO reviewers (name, role, email, token_hash, status, is_demo, user_id, checked_on, "
                     "created_at) VALUES (?, ?, ?, ?, 'active', 1, ?, NULL, ?)",
                     (name, role, email, token_hash(secrets.token_urlsafe(24)), uid, now()))
        return uid

    # ---- notifications: each (household, kind, period) is sent at most once --
    def notification_once(self, pid: int, kind: str, period: str) -> bool:
        """Records the send and returns True, or False if it was already sent for this period."""
        n = self._exec("INSERT INTO notifications (patient_id, kind, period, sent_at) VALUES (?,?,?,?) "
                       "ON CONFLICT (patient_id, kind, period) DO NOTHING", (pid, kind, period, now()))
        return n > 0

    def count_notifications(self, kind_like: str, period_like: str, pid: int | None = None) -> int:
        q, args = "SELECT COUNT(*) AS n FROM notifications WHERE kind LIKE ? AND period LIKE ?", [kind_like, period_like]
        if pid is not None:
            q, args = q + " AND patient_id = ?", [*args, pid]
        return self._all(q, tuple(args))[0]["n"]

    # ---- cache ----------------------------------------------------------
    def cache_get(self, key: str) -> str | None:
        rows = self._all("SELECT value FROM cache WHERE key = ?", (key,))
        return rows[0]["value"] if rows else None

    def cache_set(self, key: str, value: str) -> None:
        self._exec(
            "INSERT INTO cache (key, value, created_at) VALUES (?,?,?) "
            "ON CONFLICT (key) DO UPDATE SET value = excluded.value, created_at = excluded.created_at",
            (key, value, now()),
        )


def _is_disconnect(e: Exception) -> bool:
    try:
        import psycopg
    except ImportError:
        return False
    return isinstance(e, (psycopg.OperationalError, psycopg.InterfaceError))
