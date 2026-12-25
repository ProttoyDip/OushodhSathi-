"""What does the pack's QR code point to? (switch QR_VERIFY, used by POST /check/qr)

- a link to a site on the admin's list of official sites: opened here (https, 5 s, no cookies) and quoted, with
  the site's name and the time; the app adds no verdict of its own
- any other link: never opened
- anything else (a serial, a batch): the pack has its own code to check by the SMS number printed on it

A copied code can point to the official site too, so no answer here says that a pack is genuine, and a verdict word
on the site's page is not repeated: the family opens the page itself. Only the host is ever logged.
"""
from __future__ import annotations

import ipaddress
import logging
import re
import socket
import time
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import httpx

log = logging.getLogger("oushodh.qr_verify")
logging.getLogger("httpx").setLevel(logging.WARNING)  # its INFO line holds the whole link, serial included

SECONDS = 5
MAX_BYTES = 200_000
MAX_HOPS = 3
SAYS_MAX = 240
_VERDICT = re.compile(r"genuine|\breal\b|authentic|original|fake|counterfeit|আসল|নকল|খাঁটি", re.I)
_LINK = re.compile(r"^[a-z][a-z0-9+.-]*://|^www\.|^[a-z0-9-]+(\.[a-z0-9-]+)+(/|$)", re.I)
_LABEL = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
_DOMAIN = re.compile(rf"(?:{_LABEL}\.)+[a-z]{{2,24}}")
_SHARED = re.compile(r"(?:com|net|org|gov|edu|ac|co|info|mil)\.[a-z]{2}")  # com.bd: anyone's, not one official site


def clean_domain(raw: str) -> str:
    """A domain the admin may list; ValueError for one that is malformed, a lookalike or far too wide."""
    d = raw.strip().lower()
    if not _DOMAIN.fullmatch(d) or "xn--" in d or _SHARED.fullmatch(d):
        raise ValueError("not a domain that can be listed")
    return d


def listed(url: str, domains: list[dict]) -> dict | None:
    """The list entry this link belongs to, or None. Strict on purpose: browsers and Python read odd links differently."""
    if not url.isascii() or re.search(r"[\s\\\x00-\x1f\x7f]", url):
        return None
    try:
        u = urlsplit(url)
        host, port = u.hostname or "", u.port
    except ValueError:
        return None
    if u.scheme != "https" or "@" in u.netloc or port not in (None, 443) or not _DOMAIN.fullmatch(host) or "xn--" in host:
        return None
    return next((d for d in domains if host == d["domain"] or host.endswith("." + d["domain"])), None)


def _is_public(host: str) -> bool:
    try:
        return all(ipaddress.ip_address(a[4][0]).is_global for a in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM))
    except (OSError, ValueError):
        return False


def _transport() -> httpx.BaseTransport | None:
    return None  # tests put a fake internet here


_clock = time.monotonic


class _Text(HTMLParser):
    """The title, headings and paragraphs of a page; no script, style, menu or form text."""
    KEEP, SKIP = {"title", "h1", "h2", "h3", "p"}, {"script", "style", "nav", "header", "footer", "noscript"}

    def __init__(self) -> None:
        super().__init__()
        self.open: list[str] = []
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in self.KEEP | self.SKIP:
            self.open.append(tag)

    def handle_endtag(self, tag):
        if tag in self.open:
            while self.open.pop() != tag:
                pass

    def handle_data(self, data):
        if self.open and self.open[-1] in self.KEEP and not self.SKIP & set(self.open) and data.strip():
            self.parts.append(" ".join(data.split()))


def _read(url: str, domains: list[dict]) -> tuple[str, str | None]:
    """("official" | "official_unread" | "unknown_site", what the page says). Every hop must be on the list."""
    end = _clock() + SECONDS
    with httpx.Client(transport=_transport(), timeout=SECONDS, follow_redirects=False, trust_env=False,
                      headers={"User-Agent": "Mozilla/5.0 (pack check)", "Accept": "text/html"}) as http:
        for _ in range(MAX_HOPS + 1):
            if not _is_public(urlsplit(url).hostname or ""):
                return "official_unread", None
            http.cookies.clear()
            with http.stream("GET", url) as r:
                if r.is_redirect:
                    url = urljoin(url, r.headers.get("location", ""))
                    if not listed(url, domains):
                        return "unknown_site", None
                    continue
                if r.status_code != 200 or "text/html" not in r.headers.get("content-type", ""):
                    return "official_unread", None
                body = b""
                for chunk in r.iter_bytes():
                    body += chunk
                    if _clock() > end:
                        return "official_unread", None
                    if len(body) >= MAX_BYTES:
                        break
                page = _Text()
                page.feed(body[:MAX_BYTES].decode(r.charset_encoding or "utf-8", "replace"))
                says = " · ".join(dict.fromkeys(page.parts))
                if not says or _VERDICT.search(says):
                    return "official_unread", None
                return "official", says if len(says) <= SAYS_MAX else says[:SAYS_MAX - 1].rstrip() + "…"
    return "official_unread", None


def look(text: str, domains: list[dict]) -> dict:
    text = text.strip()
    out = {"checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    if not _LINK.match(text):
        return {"result": "code", **out}
    site = listed(text, domains)
    if not site:
        log.info("qr link to a site that is not listed")
        return {"result": "unknown_site", **out}
    host = urlsplit(text).hostname
    try:
        result, says = _read(text, domains)
    except (httpx.HTTPError, httpx.InvalidURL, LookupError, ValueError) as e:
        log.info("qr %s: %s", host, type(e).__name__)
        result, says = "official_unread", None
    log.info("qr %s: %s", host, result)
    if result == "unknown_site":
        return {"result": result, **out}
    return {"result": result, "host": host, "site": site["name"], "url": text, **({"says": says} if says else {}), **out}
