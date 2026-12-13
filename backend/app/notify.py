"""Family email: "results are ready" and the weekly report. Fixed templates, no AI.

Only for households that gave an email AND opted in at /start or in settings. What an email may
carry: counts, and the brand and generic names of CONFIRMED findings (the family's own medicines).
What it never carries: the reviewer's note, the Bangla explanation, evidence, or the family key.
The link opens the app; the family's own device holds the key.

Sending is Resend over HTTPS (RESEND_API_KEY, NOTIFY_FROM). Without a key nothing is sent and
nothing fails: WhatsApp sharing in the app is the main channel.
"""
from __future__ import annotations

import logging
import os
import re
import smtplib
import threading
from dataclasses import dataclass
from email.message import EmailMessage
from html import escape

import httpx

log = logging.getLogger("oushodh.notify")

RESEND_URL = "https://api.resend.com/emails"
CODE_BN = {
    "DUPLICATE_GENERIC": "একই ওষুধ দুইবার",
    "THERAPEUTIC_DUPLICATION": "একই ধরনের দুটি ওষুধ",
    "INTERACTION": "দুটি ওষুধ একসাথে ঝুঁকিপূর্ণ",
    "BEERS_65": "৬৫ বছরের পরে সাবধানে খাওয়ার ওষুধ",
    "EXPIRED": "মেয়াদ শেষ",
    "ANTICHOLINERGIC_BURDEN": "মাথা ঘোরা ও পড়ে যাওয়ার ঝুঁকি",
    "LOOK_ALIKE_NAMES": "নাম প্রায় একই, ওষুধ আলাদা",
    "TRIPLE_WHAMMY": "তিনটি ওষুধ একসাথে কিডনির ঝুঁকি",
    "KIDNEY_DOSE": "কিডনির কার্যক্ষমতা অনুযায়ী দেখা দরকার",
    "KIDNEY_TEST_DUE": "কিডনির পরীক্ষার সময় হয়েছে",
    "ANTIBIOTIC_NO_PRESCRIPTION": "প্রেসক্রিপশন ছাড়া এন্টিবায়োটিক",
    "STOPP_CRITERION": "বয়স্কদের জন্য আবার ভেবে দেখার ওষুধ",
}
CODE_EN = {
    "DUPLICATE_GENERIC": "Same medicine twice",
    "THERAPEUTIC_DUPLICATION": "Two medicines of the same kind",
    "INTERACTION": "Two medicines that can interact",
    "BEERS_65": "Needs care after age 65",
    "EXPIRED": "Expired strip",
    "ANTICHOLINERGIC_BURDEN": "Risk of confusion and falls",
    "LOOK_ALIKE_NAMES": "Similar names, different medicines",
    "TRIPLE_WHAMMY": "Three medicines together: kidney risk",
    "KIDNEY_DOSE": "Needs a look at the kidney test result",
    "KIDNEY_TEST_DUE": "Kidney test due",
    "ANTIBIOTIC_NO_PRESCRIPTION": "Antibiotic without a prescription",
    "STOPP_CRITERION": "Worth reviewing for an older adult (STOPP)",
}
FOOTER = (
    "\n\n—\nওষুধসাথী কখনো কোনো ওষুধ বন্ধ বা পরিবর্তন করতে বলে না। ডাক্তারের সাথে কথা না বলে কোনো ওষুধ বন্ধ করবেন না।\n"
    "OushodhSathi never tells anyone to stop or change a medicine. Talk to the doctor before changing anything.\n"
    "To stop these emails, turn them off in Settings in the app."
)


@dataclass
class Email:
    to: str
    subject: str
    text: str


def _smtp() -> tuple[str, str, str] | None:
    """(host, user, password) when SMTP is set, e.g. Gmail with an app password."""
    host, user, password = (os.getenv(k, "").strip() for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD"))
    return (host, user, password) if host and user and password else None


def configured() -> bool:
    return bool(os.getenv("RESEND_API_KEY", "").strip()) or _smtp() is not None


def app_url() -> str:
    return (os.getenv("PUBLIC_APP_URL") or "https://oushodhsathi.vercel.app").rstrip("/")


def results_ready(pid: int, findings: list[dict]) -> tuple[str, str]:
    """findings: [{"code", "brands": [...], "generics": [...]}] for CONFIRMED flags only."""
    link = f"{app_url()}/p/{pid}/results"
    if findings:
        lines_bn = [f"• {CODE_BN.get(f['code'], f['code'])}: {', '.join(f['brands'])}" for f in findings]
        lines_en = [f"• {CODE_EN.get(f['code'], f['code'])}: {', '.join(f['brands'])}" for f in findings]
        head_bn = f"ফার্মাসিস্ট বা ডাক্তার তালিকাটি দেখেছেন এবং {len(findings)}টি বিষয় নিশ্চিত করেছেন।"
        head_en = f"A pharmacist or doctor checked the list and confirmed {len(findings)} finding(s)."
    else:
        lines_bn, lines_en = [], []
        head_bn = "ফার্মাসিস্ট বা ডাক্তার তালিকাটি দেখেছেন। নিশ্চিত করার মতো কোনো সমস্যা পাওয়া যায়নি।"
        head_en = "A pharmacist or doctor checked the list. No problem needed confirming."
    text = "\n".join([
        head_bn, *lines_bn, "", f"সহজ বাংলায় ব্যাখ্যা অ্যাপে দেখুন: {link}", "", head_en, *lines_en, "",
        f"Read the plain-language explanation in the app: {link}",
    ]) + FOOTER
    return "ওষুধের তালিকা দেখা হয়েছে · Your medicine check is ready", text


def weekly(pid: int, report: dict) -> tuple[str, str]:
    """report: the dict from build_weekly_report (counts and refill names only are used)."""
    link = f"{app_url()}/p/{pid}/report"
    f = report.get("flags") or {}
    refills = report.get("refills_due") or []
    bp = (report.get("bp") or {}).get("readings") or []
    refill_bn = [f"• {r['brand']}: আর {r['days_left']} দিনের ওষুধ আছে" for r in refills]
    refill_en = [f"• {r['brand']}: about {r['days_left']} day(s) left" for r in refills]
    text = "\n".join([
        "এই সপ্তাহের সারসংক্ষেপ",
        f"• নিশ্চিত সতর্কতা খোলা: {f.get('confirmed_open', 0)}",
        f"• রক্তচাপ লেখা হয়েছে: {len(bp)} বার",
        *(["• শীঘ্রই কিনতে হবে:"] + refill_bn if refills else []),
        f"পুরো রিপোর্ট: {link}", "",
        "This week",
        f"• Confirmed findings still open: {f.get('confirmed_open', 0)}",
        f"• Blood pressure readings: {len(bp)}",
        *(["• Running out soon:"] + refill_en if refills else []),
        f"Full report: {link}",
    ]) + FOOTER
    return "সাপ্তাহিক রিপোর্ট · Weekly report", text


_URL = re.compile(r"https?://[^\s<]+")
_FONT = "'Hind Siliguri','Noto Sans Bengali',Arial,sans-serif"


def html_body(email: Email) -> str:
    """The same text in the app's look (DESIGN.md): deep-lapis band with the wordmark, a turmeric kantha stitch,
    a white card on porcelain, one lapis button. Inline styles and tables, because mail apps drop stylesheets.
    Every line of text is escaped; nothing is added that the plain-text part does not say."""
    body, _, foot = email.text.partition("\n\n—\n")
    link = _URL.search(body)
    paras = "".join(
        f'<p style="margin:0 0 14px;font:16px/1.7 {_FONT};color:#0D1530">'
        + _URL.sub(lambda m: f'<a href="{m.group(0)}" style="color:#23408E">{m.group(0)}</a>',
                   escape(p).replace("\n", "<br>")) + "</p>"
        for p in body.split("\n\n") if p.strip())
    button = (f'<p style="margin:22px 0 4px"><a href="{escape(link.group(0))}" style="display:inline-block;'
              f'background:#23408E;color:#FFFFFF;text-decoration:none;font:600 16px {_FONT};padding:13px 24px;'
              'border-radius:12px">অ্যাপে খুলুন · Open the app</a></p>') if link else ""
    footer = escape(foot).replace("\n", "<br>")
    return f"""<!doctype html><html><body style="margin:0;background:#F2F4F8">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#F2F4F8"><tr><td align="center" style="padding:28px 12px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px">
<tr><td style="background:#182C66;border-radius:16px 16px 0 0;padding:20px 28px">
<span style="font:600 22px 'Anek Bangla',{_FONT};color:#FFFFFF">ওষুধসাথী</span>
<span style="font:500 16px Poppins,Arial,sans-serif;color:#C9D3F5;padding-left:8px">OushodhSathi</span></td></tr>
<tr><td style="background:#182C66;padding:0 28px 12px"><div style="border-top:2px dashed #B7791F"></div></td></tr>
<tr><td style="background:#FFFFFF;border:1px solid #DDE2EC;border-top:0;border-radius:0 0 16px 16px;padding:28px">
<h1 style="margin:0 0 18px;font:600 20px/1.4 {_FONT};color:#0D1530">{escape(email.subject)}</h1>
{paras}{button}</td></tr>
<tr><td style="padding:18px 8px;font:13px/1.6 {_FONT};color:#5B6478">{footer}</td></tr>
</table></td></tr></table></body></html>"""


def send(email: Email) -> None:
    """Fire and forget on a daemon thread, outside any database lock. Never logs addresses or text.
    Resend when RESEND_API_KEY is set, else SMTP (SMTP_HOST/PORT/USER/PASSWORD), else nothing."""
    key = os.getenv("RESEND_API_KEY", "").strip()
    smtp = _smtp()
    if not key and not smtp:
        return
    html = html_body(email)

    def go() -> None:
        try:
            if key:
                sender = os.getenv("NOTIFY_FROM") or "OushodhSathi <onboarding@resend.dev>"
                r = httpx.post(RESEND_URL, timeout=10, headers={"Authorization": f"Bearer {key}"},
                               json={"from": sender, "to": [email.to], "subject": email.subject,
                                     "text": email.text, "html": html})
                if r.status_code >= 300:
                    log.warning("email not accepted: HTTP %s", r.status_code)
                return
            host, user, password = smtp  # type: ignore[misc]
            msg = EmailMessage()
            msg["Subject"], msg["To"] = email.subject, email.to
            msg["From"] = os.getenv("NOTIFY_FROM") or f"OushodhSathi <{user}>"
            msg.set_content(email.text)
            msg.add_alternative(html, subtype="html")
            port = int(os.getenv("SMTP_PORT") or 587)
            if port == 465:
                with smtplib.SMTP_SSL(host, port, timeout=15) as s:
                    s.login(user, password)
                    s.send_message(msg)
            else:
                with smtplib.SMTP(host, port, timeout=15) as s:
                    s.starttls()
                    s.login(user, password)
                    s.send_message(msg)
        except (httpx.HTTPError, smtplib.SMTPException, OSError) as e:
            log.warning("email failed: %s", type(e).__name__)

    threading.Thread(target=go, daemon=True).start()
