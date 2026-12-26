"""Pydantic models shared by the API, store, rules engine and agent."""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field, computed_field

LOW_CONFIDENCE = 0.75  # AGENTS.md rule 4

Severity = Literal["red", "amber"]
RoutedTo = Literal["doctor", "pharmacist"]
FlagStatus = Literal["pending_review", "confirmed", "dismissed"]
FlagCode = Literal[
    "DUPLICATE_GENERIC", "THERAPEUTIC_DUPLICATION", "INTERACTION", "BEERS_65", "EXPIRED",
    "ANTICHOLINERGIC_BURDEN", "LOOK_ALIKE_NAMES", "TRIPLE_WHAMMY",
    "KIDNEY_DOSE", "KIDNEY_TEST_DUE", "ANTIBIOTIC_NO_PRESCRIPTION", "STOPP_CRITERION",
]
# Where a medicine came from, picked by the family on the confirm screen (never guessed by a model)
PrescriberKind = Literal["doctor", "village_doctor", "drug_shop", "self", "unknown"]
MatchMethod = Literal["exact", "fuzzy", "web_unverified", "not_found", "manual"]


class PatientIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    name_bn: str | None = Field(default=None, max_length=80)
    age: int = Field(ge=0, le=120)
    district: str | None = Field(default=None, max_length=60)
    conditions: list[str] = Field(default=[], max_length=10)
    is_demo: bool = False


CONSENT_VERSION = "2026-12-26"  # bump when the privacy notice changes; stored with each household
EMAIL_PATTERN = r"^[^@\s]{1,64}@[^@\s]{1,190}\.[^@\s]{2,}$"


class NewPatientIn(PatientIn):
    """A new household, from /start or a new family: an adult, as the forms say. Stored households keep 0-120."""

    age: int = Field(ge=18, le=120)


class PatientCreate(NewPatientIn):
    """A new household from /start. Consent to the privacy notice is required; email is optional."""

    consent: Literal[True]
    family_email: str | None = Field(default=None, max_length=254, pattern=EMAIL_PATTERN)
    email_opt_in: bool = False


class Patient(PatientIn):
    id: int
    created_at: datetime
    last_checked_at: datetime | None = None
    allergies: list[str] = []
    allergies_confirmed_by: str | None = None
    allergies_confirmed_at: datetime | None = None
    emergency_contact_name: str | None = None
    emergency_contact_phone: str | None = None
    last_visit_at: datetime | None = None
    results_seen_at: datetime | None = None
    passport_seen_at: datetime | None = None
    visit_questions: list[str] = []
    ramadan_status: Literal["requested", "approved"] | None = None
    ramadan_requested_at: datetime | None = None
    ramadan_note: str | None = None
    ramadan_approved_by: str | None = None
    ramadan_approved_at: datetime | None = None
    family_email: str | None = None
    email_opt_in: bool = False
    consent_at: datetime | None = None
    consent_version: str | None = None
    sex: Literal["female", "male"] | None = None  # needed for eGFR (CKD-EPI 2021); optional
    missed_grace_min: int = 120
    missed_whatsapp: bool = False
    missed_email: bool = False
    missed_telegram_chat: str | None = None


class PatientPatch(BaseModel):
    """What the family can change. Editing allergies clears the pharmacist's confirmation."""

    allergies: list[str] | None = Field(default=None, max_length=20)
    emergency_contact_name: str | None = Field(default=None, max_length=80)
    emergency_contact_phone: str | None = Field(default=None, max_length=20, pattern=r"^[0-9+\- ]*$")
    visit_questions: list[str] | None = Field(default=None, max_length=20)
    family_email: str | None = Field(default=None, max_length=254, pattern=EMAIL_PATTERN)
    email_opt_in: bool | None = None
    sex: Literal["female", "male"] | None = None
    missed_whatsapp: bool | None = None  # missed-dose messages (Stage F), off until the family turns them on
    missed_email: bool | None = None
    missed_telegram_chat: str | None = Field(default=None, max_length=24, pattern=r"^-?\d{5,20}$")


# the sources the scan and the family app already use (agent.ExtractedItem, the confirm page)
ItemSource = Literal["strip", "box", "prescription", "manual"]
EXPIRY = r"^(\d{4}-(0[1-9]|1[0-2]))?$"  # YYYY-MM, or empty


class MedicineItemIn(BaseModel):
    """What a family member (or the extraction agent) submits for one medicine."""

    brand: str = Field(min_length=1, max_length=120)
    strength: str | None = Field(default=None, max_length=80)
    form: str | None = Field(default=None, max_length=80)
    expiry: str | None = Field(default=None, pattern=EXPIRY, description="YYYY-MM")
    prescriber: str | None = Field(default=None, max_length=80)
    source: ItemSource | None = "manual"
    confidence: float = Field(default=1.0, ge=0, le=1)
    schedule: list[Literal["morning", "noon", "night"]] = []
    pills_left: int | None = Field(default=None, ge=0, le=2000)
    doses_per_day: float | None = Field(default=None, ge=0, le=12)
    per_dose: int = Field(default=1, ge=1, le=10)  # tablets each time
    prescriber_kind: PrescriberKind = "unknown"
    frequency: str | None = Field(default=None, max_length=40)  # as written on the prescription, e.g. "1+0+1"


class MedicineItemPatch(BaseModel):
    brand: str | None = Field(default=None, min_length=1, max_length=120)
    strength: str | None = Field(default=None, max_length=80)
    expiry: str | None = Field(default=None, pattern=EXPIRY)
    prescriber: str | None = Field(default=None, max_length=80)
    schedule: list[Literal["morning", "noon", "night"]] | None = None
    pills_left: int | None = Field(default=None, ge=0, le=2000)
    doses_per_day: float | None = Field(default=None, ge=0, le=12)
    per_dose: int | None = Field(default=None, ge=1, le=10)
    confirmed: bool | None = None
    set_aside: bool | None = None
    prescriber_kind: PrescriberKind | None = None


class ClinicalPatch(BaseModel):
    """Reviewer-only fields on an item: written by the pharmacist or doctor, never by AI."""

    purpose: str | None = Field(default=None, max_length=120)
    purpose_bn: str | None = Field(default=None, max_length=120)
    stopped: bool | None = None
    reviewer: str | None = None  # ignored for personal reviewer logins: the server records who it was


class MedicineItem(MedicineItemIn):
    # stored rows load as they are: the limits above apply to what comes in, not to rows saved before them
    brand: str
    strength: str | None = None
    form: str | None = None
    expiry: str | None = None
    prescriber: str | None = None
    source: str | None = "manual"
    pills_left: int | None = None
    doses_per_day: float | None = None
    id: int
    patient_id: int
    generic: str | None = None
    drug_class: str | None = None
    match_method: MatchMethod = "not_found"
    match_score: float | None = None
    match_source: str | None = None  # data file name or URL
    prompt_version: str | None = None
    model_id: str | None = None
    confirmed: bool = False
    purpose: str | None = None
    purpose_bn: str | None = None
    stopped: bool = False
    stopped_by: str | None = None
    stopped_at: datetime | None = None
    set_aside: bool = False
    schedule_approved_by: str | None = None
    schedule_approved_at: datetime | None = None
    created_at: datetime | None = None
    ramadan_slots: list[Literal["sehri", "iftar"]] = []
    # the OCR second reader: {"strength": agree|disagree|unknown, "expiry": ..., "model", "seen_*"}
    second_read: dict | None = None
    # the medicine card (Stage D), filled per request from approved library rows only, never stored on the item
    image_id: int | None = None
    used_for_bn: str | None = None
    used_for_en: str | None = None
    used_for_source: str | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def aware_group(self) -> str | None:
        """WHO AWaRe group (Access / Watch / Reserve) when the generic is a known antibiotic."""
        from .tables import aware_group
        return aware_group(self.generic)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def needs_review(self) -> bool:
        return (
            self.confidence < LOW_CONFIDENCE
            or self.match_method in ("web_unverified", "not_found")
            or "disagree" in ((self.second_read or {}).get("strength"), (self.second_read or {}).get("expiry"))
        )


class RuleItem(BaseModel):
    """The minimum the rules engine needs to know about one confirmed item."""

    id: int
    brand: str
    generic: str | None
    drug_class: str | None = None
    strength: str | None = None
    expiry: str | None = None
    prescriber: str | None = None
    prescriber_kind: PrescriberKind = "unknown"


class Flag(BaseModel):
    """A safety finding. Only rules.py creates these."""

    key: str
    code: FlagCode
    severity: Severity
    item_ids: list[int]
    evidence: str
    routed_to: RoutedTo
    data_source: str
    meta: dict = {}


class StoredFlag(Flag):
    id: int
    patient_id: int
    status: FlagStatus = "pending_review"
    active: bool = True
    created_at: datetime
    reviewer: str | None = None
    reviewer_id: int | None = None  # the personal reviewer login that decided it (None: demo token)
    note: str | None = None
    reviewed_at: datetime | None = None
    explanation_bn: str | None = None
    opened_at: datetime | None = None  # first opened by a reviewer
    checklist: list[str] = []  # reviewer-only pack observations (never shown to the family)


# Where-did-it-come-from observations the pharmacist can tick with a review. Neutral notes for the
# record: the app never says a medicine is fake, and no model judges authenticity.
PackCheck = Literal["pack_unusual", "unlicensed_seller"]


class ReviewIn(BaseModel):
    status: Literal["confirmed", "dismissed"]
    reviewer: str | None = None  # ignored for personal reviewer logins: the server records who it was
    note: str | None = Field(default=None, max_length=2000)
    checklist: list[PackCheck] = Field(default=[], max_length=2)


class ReviewerAccount(BaseModel):
    """A pharmacist or doctor: a user account (Prompt 22, Step 2) plus this profile with the admin's check.
    Signs in only while status is active. Invite tokens are never stored, only their hash."""

    id: int
    name: str
    role: Literal["pharmacist", "doctor"]
    reg_no: str | None = None
    email: str | None = None
    status: Literal["invited", "verified", "active", "revoked"] = "active"
    user_id: int | None = None
    checked_on: date | None = None  # BMDC checked (doctor) / certificate seen (pharmacist), on this date
    checked_by: str | None = None
    created_at: datetime
    revoked_at: datetime | None = None
    is_demo: bool = False  # the shared demo token or a demo account (DEMO_MODE only), not a real person


class ReviewerInvite(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    email: str = Field(max_length=254, pattern=EMAIL_PATTERN)
    role: Literal["pharmacist", "doctor"]
    reg_no: str = Field(min_length=2, max_length=40)  # BMDC number, or the Pharmacy Council (A-grade) certificate


class Review(ReviewIn):
    id: int
    flag_id: int
    created_at: datetime
