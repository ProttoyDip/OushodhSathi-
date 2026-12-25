"""The demo household from BUILD_PLAN.md. Invented data, always labelled as such."""
from __future__ import annotations

from datetime import date, timedelta

from .models import MedicineItemIn, PatientIn

DEMO_LABEL = "Demo household — invented data"

DEMO_PATIENT = PatientIn(
    name="Rahima Begum", name_bn="রহিমা বেগম", age=68, district="Cumilla",
    conditions=["hypertension", "type 2 diabetes"], is_demo=True,
)

DR_A = "Dr. A (Cumilla Medical College OPD)"
VILLAGE = "Village doctor"
SHOP = "Local drug shop"

DEMO_ITEMS: list[MedicineItemIn] = [
    MedicineItemIn(brand="Napa", strength="500 mg", form="tablet", expiry="2027-03", prescriber=SHOP,
                   source="strip", confidence=0.96, schedule=["morning", "night"], pills_left=14, doses_per_day=2),
    MedicineItemIn(brand="Ace", strength="500 mg", form="tablet", expiry="2026-12", prescriber=VILLAGE,
                   source="strip", confidence=0.91, schedule=["noon"], pills_left=9, doses_per_day=1),
    MedicineItemIn(brand="Camlodin", strength="5 mg", form="tablet", expiry="2027-06", prescriber=DR_A,
                   source="box", confidence=0.97, schedule=["morning"], pills_left=22, doses_per_day=1),
    MedicineItemIn(brand="Amdocal", strength="5 mg", form="tablet", expiry="2027-01", prescriber=VILLAGE,
                   source="strip", confidence=0.82, schedule=["night"], pills_left=12, doses_per_day=1),
    MedicineItemIn(brand="Angilock", strength="50 mg", form="tablet", expiry="2027-08", prescriber=DR_A,
                   source="box", confidence=0.95, schedule=["morning"], pills_left=4, doses_per_day=1),
    MedicineItemIn(brand="Clofenac", strength="50 mg", form="tablet", expiry="2026-11", prescriber=SHOP,
                   source="strip", confidence=0.88, schedule=["noon", "night"], pills_left=10, doses_per_day=2),
    MedicineItemIn(brand="Rivotril", strength="0.5 mg", form="tablet", expiry="2027-02", prescriber=VILLAGE,
                   source="strip", confidence=0.9, schedule=["night"], pills_left=18, doses_per_day=1),
    MedicineItemIn(brand="Tryptin", strength="10 mg", form="tablet", expiry="2026-09", prescriber=VILLAGE,
                   source="strip", confidence=0.68, schedule=["night"], pills_left=6, doses_per_day=1),
    MedicineItemIn(brand="Comet", strength="500 mg", form="tablet", expiry="2027-05", prescriber=DR_A,
                   source="box", confidence=0.94, schedule=["morning", "night"], pills_left=8, doses_per_day=2),
]

# shown only with the "who to call first" prototype (ML_TRIAGE), so the household has something to rank
DEMO_INSULIN = MedicineItemIn(brand="NovoMix", strength="100 IU/ml", form="injection", expiry="2027-04", prescriber=DR_A,
                              source="box", confidence=0.93, schedule=["morning", "night"])
DEMO_INSULIN_MATCH = {"generic": "biphasic insulin aspart", "drug_class": "insulin", "match_method": "exact",
                      "match_score": None, "match_source": "Medicinal Products in Bangladesh (Mendeley Data)"}
# invented relatives: accounts nobody can sign in to, at an address that cannot exist (RFC 2606)
DEMO_MEMBERS = [("karim@demo.invalid", "Karim (son)", "owner"), ("nasrin@demo.invalid", "Nasrin (daughter)", "caregiver")]

# three more invented households for the same prototype, so the queue shows a high, a medium and a low one after Rahima:
# (patient, medicines, a week of blood pressure, times "not taken")
DEMO_OTHERS = [
    (PatientIn(name="Jamal Uddin", name_bn="জামাল উদ্দিন", age=79, district="Bogura", conditions=["hypertension"], is_demo=True),
     [MedicineItemIn(brand="Camlodin", strength="5 mg", form="tablet", expiry="2027-06", prescriber=DR_A, source="box",
                     schedule=["morning"], pills_left=20, doses_per_day=1),
      MedicineItemIn(brand="Rivotril", strength="0.5 mg", form="tablet", expiry="2027-05", prescriber=VILLAGE,
                     source="strip", schedule=["night"], pills_left=12, doses_per_day=1)],
     [(150, 88), (153, 90), (157, 91), (160, 93), (164, 95), (167, 96), (171, 98)], 0),
    (PatientIn(name="Shahida Khatun", name_bn="শাহিদা খাতুন", age=64, district="Khulna", conditions=["type 2 diabetes"], is_demo=True),
     [MedicineItemIn(brand="Comet", strength="500 mg", form="tablet", expiry="2027-07", prescriber=DR_A, source="box",
                     schedule=["morning", "night"], pills_left=24, doses_per_day=2)],
     [(138, 84), (142, 86), (161, 92), (140, 85), (137, 84), (141, 86), (139, 85)], 3),
    (PatientIn(name="Rafiqul Islam", name_bn="রফিকুল ইসলাম", age=58, district="Sylhet", conditions=[], is_demo=True),
     [MedicineItemIn(brand="Seclo", strength="20 mg", form="capsule", prescriber=SHOP, source="strip",  # expires this month
                     schedule=["morning"], pills_left=10, doses_per_day=1)],
     [(126, 80), (124, 78), (128, 82), (125, 79), (127, 81), (124, 80), (126, 79)], 0),
]

DEMO_BP = [(168, 98), (164, 96), (159, 94), (162, 97), (150, 92), (146, 90), (142, 88)]

# Sample clinician notes used only by `seed_demo.py --reviewed` (labelled demo).
DEMO_NOTES = {
    "DUPLICATE_GENERIC:paracetamol": "Both strips are paracetamol. Please bring both strips to the next visit so we can decide together.",
    "DUPLICATE_GENERIC:amlodipine": "Two prescribers gave amlodipine. I have contacted Dr. A so that only one prescription continues.",
}


def demo_bp_dates(today: date | None = None) -> list[str]:
    today = today or date.today()
    return [(today - timedelta(days=6 - i)).isoformat() for i in range(7)]

# What each medicine is for, as the demo pharmacist wrote it (invented, labelled demo).
DEMO_PURPOSE = {
    "Napa": ("Pain or fever", "ব্যথা বা জ্বর"),
    "Ace": ("Pain or fever", "ব্যথা বা জ্বর"),
    "Camlodin": ("Blood pressure", "রক্তচাপ"),
    "Amdocal": ("Blood pressure", "রক্তচাপ"),
    "Angilock": ("Blood pressure", "রক্তচাপ"),
    "Clofenac": ("Joint pain", "গিঁটের ব্যথা"),
    "Rivotril": ("Sleep or worry", "ঘুম বা দুশ্চিন্তা"),
    "Tryptin": ("Sleep or low mood", "ঘুম বা মন খারাপ"),
    "Comet": ("Diabetes", "ডায়াবেটিস"),
}
DEMO_ALLERGIES = ["Penicillin"]
# not a real number: the 1000 prefix is not issued in Bangladesh
DEMO_CONTACT = ("Nusrat (daughter)", "+880 1000 000000")


# Kidney function (demo data, invented): creatinine 1.4 mg/dL for a woman of 68 gives an eGFR of
# about 41 mL/min/1.73 m2 (CKD-EPI 2021, stage G3b), so the demo shows one amber KIDNEY_DOSE on
# Comet (metformin, eGFR below 45). Dated two months before the demo is opened.
DEMO_SEX = "female"
DEMO_CREATININE_MG_DL = 1.4
DEMO_KIDNEY_DAYS_AGO = 60
