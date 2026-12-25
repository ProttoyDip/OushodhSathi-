"""The admin (Prompt 22, Step 2 = Prompt 20, Stage C).

An admin is a signed-in user with role admin. ADMIN_SETUP_TOKEN does one thing: /admin/setup makes the first
admin, once (5 tries an hour per IP). The route is 404 while the token is unset and as soon as any admin exists,
so it cannot be probed; the token is compared in constant time and opens nothing else. The admin invites pharmacists and doctors
by email, checks each one by hand (a doctor's BMDC number on https://verify.bmdc.org.bd, a pharmacist's
Pharmacy Council A-grade certificate; no scraping), revokes and re-invites them, and reads the audit log.
Every admin action is written to audit_log. Permissions are checked here, never only in the UI.
"""
from __future__ import annotations

import hmac
import os
from datetime import date, timedelta
from typing import Callable, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel, Field, field_validator

from . import accounts, notify, ratelimit
from .models import EMAIL_PATTERN, ReviewerInvite
from .store import Store

BMDC_VERIFY_URL = "https://verify.bmdc.org.bd"


class SetupIn(BaseModel):
    email: str = Field(max_length=254, pattern=EMAIL_PATTERN)
    password: str = Field(min_length=10, max_length=200)
    name: str = Field(min_length=1, max_length=80)


class VerifyIn(BaseModel):
    checked: Literal[True]  # "BMDC checked" (doctor) / "certificate seen" (pharmacist)
    checked_on: date

    @field_validator("checked_on")
    @classmethod
    def not_in_the_future(cls, v: date) -> date:
        if v > date.today() + timedelta(days=1):  # a day of slack for Dhaka being ahead of UTC
            raise ValueError("The check date cannot be in the future")
        return v


def invite_url(token: str) -> str:
    return f"{notify.app_url()}/review/invite/{token}"


def make_router(get_store: Callable[[], Store], require_admin: Callable, limit_auth: Callable) -> APIRouter:
    r = APIRouter()

    def reviewer_or_404(store: Store, rid: int):
        rev = store.get_reviewer(rid)
        if rev is None or rev.is_demo:
            raise HTTPException(404, "Reviewer not found")
        return rev

    def shown(rev, token: str | None = None) -> dict:
        out = rev.model_dump(mode="json")
        if rev.role == "doctor":
            out["verify_url"] = BMDC_VERIFY_URL
        if token:  # shown once, right after inviting; send it privately
            out |= {"token": token, "invite_url": invite_url(token)}
        return out

    @r.post("/admin/setup", status_code=201, include_in_schema=False, dependencies=[Depends(limit_auth), Depends(ratelimit.limit_setup)])
    def setup(body: SetupIn, response: Response, x_admin_token: str | None = Header(default=None),
              store: Store = Depends(get_store)) -> dict:
        expected = os.getenv("ADMIN_SETUP_TOKEN", "").strip()
        if not expected or store._all("SELECT id FROM users WHERE role = 'admin'") or \
                store._all("SELECT id FROM audit_log WHERE action = 'admin.setup'"):
            raise HTTPException(404, "Not Found")
        if not (x_admin_token and hmac.compare_digest(x_admin_token.encode(), expected.encode())):
            raise HTTPException(401, "Setup token required")
        email = body.email.strip().lower()
        if store._all("SELECT id FROM users WHERE email = ?", (email,)):
            raise HTTPException(409, "An account with this email already exists")
        uid = store._insert("INSERT INTO users (email, password_hash, name, locale, role, created_at) "
                            "VALUES (?, ?, ?, 'bn', 'admin', ?)",
                            (email, accounts.hash_password(body.password), body.name.strip(), accounts._iso(accounts._now())))
        store.audit(email, "admin.setup", f"user:{uid}")
        accounts.start_session(store, response, uid)
        return {"user": accounts.public(store._all("SELECT * FROM users WHERE id = ?", (uid,))[0])}

    @r.get("/admin/reviewers")
    def list_reviewers(admin: dict = Depends(require_admin), store: Store = Depends(get_store)) -> list[dict]:
        return [shown(rev) for rev in store.list_reviewers()]

    @r.post("/admin/reviewers", status_code=201)
    def invite(body: ReviewerInvite, admin: dict = Depends(require_admin), store: Store = Depends(get_store)) -> dict:
        email = body.email.strip().lower()
        if store._all("SELECT id FROM users WHERE email = ?", (email,)) or \
                store._all("SELECT id FROM reviewers WHERE email = ?", (email,)):
            raise HTTPException(409, "This email already has an account or an invite. Re-invite them instead.")
        rev, token = store.invite_reviewer(body.name, email, body.role, body.reg_no)
        store.audit(admin["email"], "reviewer.invite", f"reviewer:{rev.id}", {"role": rev.role, "reg_no": rev.reg_no})
        return shown(rev, token)

    @r.post("/admin/reviewers/{rid}/verify")
    def verify(rid: int, body: VerifyIn, admin: dict = Depends(require_admin),
               store: Store = Depends(get_store)) -> dict:
        rev = reviewer_or_404(store, rid)
        if rev.status not in ("invited", "verified"):
            raise HTTPException(409, f"This reviewer is {rev.status}")
        rev = store.verify_reviewer(rid, body.checked_on.isoformat(), admin["email"])
        store.audit(admin["email"], "reviewer.verify", f"reviewer:{rid}",
                    {"checked_on": body.checked_on.isoformat(), "what": "BMDC" if rev.role == "doctor" else "certificate"})  # type: ignore[union-attr]
        return shown(rev)

    @r.post("/admin/reviewers/{rid}/revoke")
    def revoke(rid: int, admin: dict = Depends(require_admin), store: Store = Depends(get_store)) -> dict:
        reviewer_or_404(store, rid)
        rev = store.revoke_reviewer(rid)
        store.audit(admin["email"], "reviewer.revoke", f"reviewer:{rid}")
        return shown(rev)

    @r.post("/admin/reviewers/{rid}/reinvite")
    def reinvite(rid: int, admin: dict = Depends(require_admin), store: Store = Depends(get_store)) -> dict:
        reviewer_or_404(store, rid)
        token = store.reinvite_reviewer(rid)
        store.audit(admin["email"], "reviewer.reinvite", f"reviewer:{rid}")
        return shown(store.get_reviewer(rid), token)

    @r.get("/admin/audit")
    def audit(admin: dict = Depends(require_admin), store: Store = Depends(get_store),
              actor: str | None = Query(default=None, max_length=254),
              action: str | None = Query(default=None, max_length=60),
              since: date | None = None, until: date | None = None,
              limit: int = Query(default=200, ge=1, le=1000)) -> list[dict]:
        """Newest first. since/until are dates (UTC), until inclusive."""
        where, args = [], []
        if actor:
            where.append("actor = ?"); args.append(actor.strip().lower())
        if action:
            where.append("action = ?"); args.append(action)
        if since:
            where.append("at >= ?"); args.append(since.isoformat())
        if until:
            where.append("at < ?"); args.append((until + timedelta(days=1)).isoformat())
        sql = "SELECT * FROM audit_log" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id DESC LIMIT ?"
        return store._all(sql, (*args, limit))

    @r.get("/admin/email")
    def email_usage(admin: dict = Depends(require_admin), store: Store = Depends(get_store)) -> dict:
        """Today's emails against EMAIL_DAILY_CAP and how many wait for tomorrow. Counts only, no addresses."""
        return notify.usage(store)

    return r
