"""Family email: "results are ready" and the weekly report. Fixed templates, no AI.

Only for households that gave an email AND opted in at /start or in settings. What an email may
carry: counts, and the brand and generic names of CONFIRMED findings (the family's own medicines).
What it never carries: the reviewer's note, the Bangla explanation, evidence, or the family key.
The link opens the app; the family's own device holds the key.

Sending is Resend over HTTPS (RESEND_API_KEY, NOTIFY_FROM). Without a key nothing is sent and
nothing fails: WhatsApp sharing in the app is the main channel.
"""
from __future__ import annotations

import base64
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
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GMAIL_SEND_URL = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"
CAP_KEY, DAY = "email:day", 86400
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


def _gmail() -> tuple[str, str, str, str] | None:
    """(client id, client secret, refresh token, sender) for the Gmail API: HTTPS, so it works where SMTP ports
    are blocked (Render's free plan). The refresh token comes from scripts/gmail_oauth_setup.py."""
    vals = tuple(os.getenv(k, "").strip() for k in
                 ("GMAIL_CLIENT_ID", "GMAIL_CLIENT_SECRET", "GMAIL_REFRESH_TOKEN", "GMAIL_SENDER"))
    return vals if all(vals) else None  # type: ignore[return-value]


def transport() -> str | None:
    """The sender in use: Resend key -> Gmail API -> SMTP -> None (log only)."""
    if os.getenv("RESEND_API_KEY", "").strip():
        return "resend"
    if _gmail():
        return "gmail_api"
    if _smtp():
        return "smtp"
    return None


def configured() -> bool:
    return transport() is not None


def daily_cap() -> int:
    """At most this many emails a day (Gmail's personal limit is about 500); the rest wait for tomorrow."""
    try:
        return max(0, int(os.getenv("EMAIL_DAILY_CAP") or 400))
    except ValueError:
        return 400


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


def _message(email: Email, html: str, mailbox: str) -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"], msg["To"] = email.subject, email.to
    msg["From"] = os.getenv("NOTIFY_FROM") or f"OushodhSathi <{mailbox}>"
    msg.set_content(email.text)
    msg.add_alternative(html, subtype="html")
    return msg


def send(email: Email) -> None:
    """Fire and forget on a daemon thread, outside any database lock, so a failed send never breaks the request
    that caused it. Never logs addresses or text. Sender order: see transport()."""
    kind = transport()
    if kind is None:
        log.info("email not sent: no sender is configured")
        return
    html = html_body(email)

    def go() -> None:
        try:
            if kind == "resend":
                sender = os.getenv("NOTIFY_FROM") or "OushodhSathi <onboarding@resend.dev>"
                r = httpx.post(RESEND_URL, timeout=10,
                               headers={"Authorization": f"Bearer {os.getenv('RESEND_API_KEY', '').strip()}"},
                               json={"from": sender, "to": [email.to], "subject": email.subject,
                                     "text": email.text, "html": html})
                if r.status_code >= 300:
                    log.warning("email not accepted: HTTP %s", r.status_code)
                return
            if kind == "gmail_api":
                client_id, client_secret, refresh, mailbox = _gmail()  # type: ignore[misc]
                tok = httpx.post(GOOGLE_TOKEN_URL, timeout=10, data={
                    "client_id": client_id, "client_secret": client_secret, "refresh_token": refresh,
                    "grant_type": "refresh_token"})
                tok.raise_for_status()
                raw = base64.urlsafe_b64encode(_message(email, html, mailbox).as_bytes()).decode()
                r = httpx.post(GMAIL_SEND_URL, timeout=10, json={"raw": raw},
                               headers={"Authorization": f"Bearer {tok.json()['access_token']}"})
                if r.status_code >= 300:
                    log.warning("email not accepted: HTTP %s", r.status_code)
                return
            host, user, password = _smtp()  # type: ignore[misc]
            msg = _message(email, html, user)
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
        except (httpx.HTTPError, smtplib.SMTPException, OSError, KeyError, ValueError) as e:
            log.warning("email failed: %s", type(e).__name__)

    threading.Thread(target=go, daemon=True).start()


def deliver(store, email: Email, queue: bool = True) -> str:
    """Send within today's cap (EMAIL_DAILY_CAP, counted in the database). Over the cap the email waits in
    email_queue for tomorrow's /jobs/tick, unless queue=False (a link that expires): then it is dropped.
    -> "sent" | "queued" | "dropped" | "off"."""
    if not configured():
        send(email)  # logs that nothing is configured
        return "off"
    if store.rate_hit(CAP_KEY, daily_cap(), DAY):
        send(email)
        return "sent"
    if queue:
        store.email_queue_add(email.to, email.subject, email.text)
        return "queued"
    log.warning("email cap reached: a time-limited email was not sent")
    return "dropped"


def flush_queue(store) -> dict:
    """Sends waiting emails while today's cap allows (called by /jobs/tick)."""
    sent = 0
    if configured():
        for row in store.email_queue_take(50):
            if not store.rate_hit(CAP_KEY, daily_cap(), DAY):
                break
            send(Email(row["to_addr"], row["subject"], row["body"]))
            store.email_queue_delete(row["id"])
            sent += 1
    return {"sent": sent, "queued": store.email_queue_count()}


def usage(store) -> dict:
    """For /admin: today's count against the cap, and how many wait."""
    return {"transport": transport(), "cap": daily_cap(),
            "sent_today": min(store.rate_count(CAP_KEY, DAY), daily_cap()), "queued": store.email_queue_count()}
