"""Accounts and families (Prompt 20, Stage B).

Email + password (Argon2id), a session in an HttpOnly, Secure, SameSite=Lax cookie (only its SHA-256 hash is
stored), and families: one family holds one or more elderly patients and up to 8 members (the size of a WhatsApp
group), each an owner, a caregiver or a viewer. Owners and caregivers write; viewers only read; anyone outside
the family gets 404. Permissions are enforced in `main.family_access`, never only in the UI.

Old households that only have a family key keep working. A signed-in member can claim one into their family;
the old link keeps working for 30 days after that, then only reads.
"""
from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Callable, Literal

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field

from . import notify
from .models import EMAIL_PATTERN, NewPatientIn
from .store import Store, token_hash

log = logging.getLogger("oushodh")

COOKIE = "__Host-session"  # __Host-: Secure, Path=/, no Domain, so no subdomain can set or read it
SESSION_DAYS = 30
INVITE_DAYS = 7
RESET_HOURS = 2
MAX_MEMBERS = 8
KEY_GRACE_DAYS = 30  # an old family link keeps writing this long after the household is claimed
WRITERS = ("owner", "caregiver")

_hasher = PasswordHasher()  # Argon2id with the library's recommended parameters
_DUMMY_HASH = _hasher.hash("timing-equaliser")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(t: datetime) -> str:
    return t.isoformat(timespec="seconds")


def _past(stamp: str | None) -> bool:
    return bool(stamp) and datetime.fromisoformat(stamp) <= _now()  # type: ignore[arg-type]


def _email(e: str) -> str:
    return e.strip().lower()


# ---- who is signed in, and what may they do -------------------------------------------------------

def session_user(store: Store, token: str | None) -> dict | None:
    if not token:
        return None
    rows = store._all(
        "SELECT u.id, u.email, u.name, u.locale, u.role, s.expires_at FROM sessions s JOIN users u ON u.id = s.user_id "
        "WHERE s.token_hash = ? AND s.revoked_at IS NULL", (token_hash(token),))
    if not rows or _past(rows[0]["expires_at"]):
        return None
    u = rows[0]
    return {"id": u["id"], "email": u["email"], "name": u["name"], "locale": u["locale"], "role": u["role"]}


def member_role(store: Store, family_id: int | None, user_id: int) -> str | None:
    if not family_id:
        return None
    rows = store._all("SELECT role FROM family_members WHERE family_id = ? AND user_id = ?", (family_id, user_id))
    return rows[0]["role"] if rows else None


def patient_family(store: Store, pid: int) -> tuple[int | None, str | None]:
    rows = store._all("SELECT family_id, claimed_at FROM patients WHERE id = ?", (pid,))
    return (rows[0]["family_id"], rows[0]["claimed_at"]) if rows else (None, None)


def key_read_only(claimed_at: str | None) -> bool:
    """An old family link turns read-only KEY_GRACE_DAYS after its household was claimed into a family."""
    return bool(claimed_at) and datetime.fromisoformat(claimed_at) + timedelta(days=KEY_GRACE_DAYS) <= _now()  # type: ignore[arg-type]


def send_reset(store: Store, email: str, link: str) -> None:
    """Emails the reset link. Without email configured it is logged, on a local setup only. Never queued over the
    daily cap: the link expires in 2 hours, and a stored link would be a live token in the database."""
    if notify.configured():
        notify.deliver(store, queue=False, email=notify.Email(
            to=email, subject="পাসওয়ার্ড নতুন করুন · Reset your password",
            text=("এই লিংক থেকে নতুন পাসওয়ার্ড দিন (২ ঘণ্টা কাজ করবে):\n"
                  f"Set a new password with this link (it works for 2 hours):\n\n{link}\n\n"
                  "আপনি না চাইলে এই ইমেইল উপেক্ষা করুন। If you did not ask for this, ignore this email.")))
    elif notify.app_url().startswith(("http://localhost", "http://127.0.0.1")):
        log.warning("password reset link (local only, email is not configured): %s", link)


# ---- request bodies ----------------------------------------------------------------------------

class SignupIn(BaseModel):
    email: str = Field(max_length=254, pattern=EMAIL_PATTERN)
    password: str = Field(min_length=10, max_length=200)
    name: str = Field(min_length=1, max_length=80)
    locale: Literal["bn", "en"] = "bn"


class LoginIn(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=200)


class ForgotIn(BaseModel):
    email: str = Field(max_length=254)


class ResetIn(BaseModel):
    token: str = Field(max_length=200)
    password: str = Field(min_length=10, max_length=200)


class FamilyIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    consent: Literal[True]  # the privacy notice, as on /start
    patient: NewPatientIn


class InviteIn(BaseModel):
    role: Literal["caregiver", "viewer"]


class AcceptIn(BaseModel):
    token: str = Field(max_length=200)


class RoleIn(BaseModel):
    role: Literal["owner", "caregiver", "viewer"]


class ClaimIn(BaseModel):
    family_id: int | None = None


class ReviewerAcceptIn(BaseModel):
    token: str = Field(max_length=200)
    password: str = Field(min_length=10, max_length=200)


class DemoReviewerIn(BaseModel):
    role: Literal["pharmacist", "doctor"]


REVIEWER_ROLES = ("reviewer_pharmacist", "reviewer_doctor")


def start_session(store: Store, response: Response, user_id: int) -> None:
    token = secrets.token_urlsafe(32)
    now = _now()
    store._insert("INSERT INTO sessions (user_id, token_hash, created_at, expires_at) VALUES (?, ?, ?, ?)",
                  (user_id, token_hash(token), _iso(now), _iso(now + timedelta(days=SESSION_DAYS))))
    response.set_cookie(COOKIE, token, max_age=SESSION_DAYS * 86400, httponly=True, secure=True,
                        samesite="lax", path="/")


def public(u: dict) -> dict:
    return {k: u[k] for k in ("id", "email", "name", "locale", "role")}


def hash_password(password: str) -> str:
    return _hasher.hash(password)


# ---- the routes --------------------------------------------------------------------------------

def make_router(get_store: Callable[[], Store], limit_auth: Callable, limit_writes: Callable,
                demo_mode: Callable[[], bool]) -> APIRouter:
    r = APIRouter()

    def user_or_401(request: Request, store: Store = Depends(get_store)) -> dict:
        u = session_user(store, request.cookies.get(COOKIE))
        if u is None:
            raise HTTPException(401, "Please sign in")
        return u

    def family_or_404(store: Store, fid: int, user: dict) -> str:
        role = member_role(store, fid, user["id"])
        if role is None:
            raise HTTPException(404, "Family not found")
        return role

    def owner_only(role: str) -> None:
        if role != "owner":
            raise HTTPException(403, "Only the family's owner can do this")

    def members(store: Store, fid: int) -> list[dict]:
        return store._all("SELECT m.user_id, u.name, m.role, m.joined_at FROM family_members m "
                          "JOIN users u ON u.id = m.user_id WHERE m.family_id = ? ORDER BY m.joined_at", (fid,))

    def owners(store: Store, fid: int) -> int:
        return sum(m["role"] == "owner" for m in members(store, fid))

    # -- signing up, in and out --
    @r.post("/auth/signup", status_code=201, dependencies=[Depends(limit_auth)])
    def signup(body: SignupIn, response: Response, store: Store = Depends(get_store)) -> dict:
        email = _email(body.email)
        if store._all("SELECT id FROM users WHERE email = ?", (email,)):
            raise HTTPException(409, "An account with this email already exists. Sign in instead.")
        uid = store._insert("INSERT INTO users (email, password_hash, name, locale, created_at) VALUES (?, ?, ?, ?, ?)",
                            (email, _hasher.hash(body.password), body.name.strip(), body.locale, _iso(_now())))
        start_session(store, response, uid)
        return {"user": {"id": uid, "email": email, "name": body.name.strip(), "locale": body.locale, "role": "family"}}

    @r.post("/auth/login", dependencies=[Depends(limit_auth)])
    def login(body: LoginIn, response: Response, store: Store = Depends(get_store)) -> dict:
        rows = store._all("SELECT * FROM users WHERE email = ?", (_email(body.email),))
        try:
            _hasher.verify(rows[0]["password_hash"] if rows else _DUMMY_HASH, body.password)  # same work either way
            ok = bool(rows)
        except (VerificationError, InvalidHashError):
            ok = False
        if not ok:
            raise HTTPException(401, "Email or password is wrong")
        if rows[0]["role"] in REVIEWER_ROLES:  # only an active (checked, not revoked) reviewer signs in
            rev = store.reviewer_by_user(rows[0]["id"])
            if rev is None or rev.status != "active" or rev.is_demo:
                raise HTTPException(403, "This reviewer account is not active. Ask the admin.")
        start_session(store, response, rows[0]["id"])
        return {"user": public(rows[0])}

    @r.post("/auth/logout", status_code=204)
    def logout(request: Request, store: Store = Depends(get_store)) -> Response:
        token = request.cookies.get(COOKIE)
        if token:
            store._exec("UPDATE sessions SET revoked_at = ? WHERE token_hash = ? AND revoked_at IS NULL",
                        (_iso(_now()), token_hash(token)))
        out = Response(status_code=204)
        out.delete_cookie(COOKIE, path="/", httponly=True, secure=True, samesite="lax")
        return out

    @r.get("/auth/me")
    def me(user: dict = Depends(user_or_401), store: Store = Depends(get_store)) -> dict:
        fams = store._all("SELECT f.id, f.name, m.role FROM family_members m JOIN families f ON f.id = m.family_id "
                          "WHERE m.user_id = ? ORDER BY f.id", (user["id"],))
        for f in fams:
            f["patients"] = store._all("SELECT id, name FROM patients WHERE family_id = ? ORDER BY id", (f["id"],))
        return {"user": public(user), "families": fams}

    @r.post("/auth/forgot", status_code=202, dependencies=[Depends(limit_auth)])
    def forgot(body: ForgotIn, store: Store = Depends(get_store)) -> dict:
        """Always the same answer, so nobody can learn which emails have accounts."""
        rows = store._all("SELECT id, email FROM users WHERE email = ?", (_email(body.email),))
        if rows:
            token = secrets.token_urlsafe(32)
            now = _now()
            store._insert("INSERT INTO password_resets (user_id, token_hash, created_at, expires_at) VALUES (?, ?, ?, ?)",
                          (rows[0]["id"], token_hash(token), _iso(now), _iso(now + timedelta(hours=RESET_HOURS))))
            send_reset(store, rows[0]["email"], f"{notify.app_url()}/reset?token={token}")
        return {"status": "If this email has an account, a reset link is on its way."}

    @r.post("/auth/reset", status_code=204, dependencies=[Depends(limit_auth)])
    def reset(body: ResetIn, store: Store = Depends(get_store)) -> Response:
        rows = store._all("SELECT * FROM password_resets WHERE token_hash = ?", (token_hash(body.token),))
        if not rows:
            raise HTTPException(404, "This reset link is not valid")
        if rows[0]["used_at"] or _past(rows[0]["expires_at"]):
            raise HTTPException(410, "This reset link has expired. Ask for a new one.")
        now = _iso(_now())
        store._many([
            ("UPDATE users SET password_hash = ? WHERE id = ?", (_hasher.hash(body.password), rows[0]["user_id"])),
            ("UPDATE password_resets SET used_at = ? WHERE id = ?", (now, rows[0]["id"])),
            ("UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL", (now, rows[0]["user_id"])),
        ])
        return Response(status_code=204)

    # -- reviewer invites (Prompt 22, Step 2): the link sets the password; the admin's check makes it active --
    def invite_or_error(store: Store, token: str) -> dict:
        inv = store.reviewer_by_invite(token)
        if inv is None:
            raise HTTPException(404, "This invite link is not valid")
        if inv["status"] == "revoked" or _past(inv["invite_expires_at"]):
            raise HTTPException(410, "This invite link has expired. Ask the admin for a new one.")
        return inv

    @r.get("/reviewer-invites/{token}", dependencies=[Depends(limit_auth)])
    def reviewer_invite(token: str, store: Store = Depends(get_store)) -> dict:
        inv = invite_or_error(store, token)
        return {"name": inv["name"], "email": inv["email"], "role": inv["role"]}

    @r.post("/reviewer-invites/accept", dependencies=[Depends(limit_auth)])
    def accept_reviewer_invite(body: ReviewerAcceptIn, store: Store = Depends(get_store)) -> dict:
        inv = invite_or_error(store, body.token)
        pw = _hasher.hash(body.password)
        if inv["user_id"]:  # a re-invite: same account, new password, old sessions end
            store._many([("UPDATE users SET password_hash = ? WHERE id = ?", (pw, inv["user_id"])),
                         ("UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                          (_iso(_now()), inv["user_id"]))])
            uid = inv["user_id"]
        else:
            if store._all("SELECT id FROM users WHERE email = ?", (inv["email"],)):
                raise HTTPException(409, "An account with this email already exists. Ask the admin.")
            uid = store._insert("INSERT INTO users (email, password_hash, name, locale, role, created_at) "
                                "VALUES (?, ?, ?, 'bn', ?, ?)",
                                (inv["email"], pw, inv["name"], f"reviewer_{inv['role']}", _iso(_now())))
        return {"status": store.accept_reviewer_invite(inv["id"], uid)}

    @r.post("/auth/demo-reviewer", dependencies=[Depends(limit_auth)])
    def demo_reviewer(body: DemoReviewerIn, response: Response, store: Store = Depends(get_store)) -> dict:
        """The judge demo's two buttons: sign in as the demo pharmacist or doctor. Off (404) on the pilot."""
        if not demo_mode():
            raise HTTPException(404, "Not Found")
        uid = store.demo_reviewer(body.role)
        start_session(store, response, uid)
        return {"user": public(store._all("SELECT * FROM users WHERE id = ?", (uid,))[0])}

    # -- families --
    @r.post("/families", status_code=201, dependencies=[Depends(limit_writes)])
    def create_family(body: FamilyIn, user: dict = Depends(user_or_401), store: Store = Depends(get_store)) -> dict:
        now = _iso(_now())
        fid = store._insert("INSERT INTO families (name, created_by, created_at) VALUES (?, ?, ?)",
                            (body.name.strip(), user["id"], now))
        store._exec("INSERT INTO family_members (family_id, user_id, role, joined_at) VALUES (?, ?, 'owner', ?)",
                    (fid, user["id"], now))
        p = store.create_patient(body.patient.model_copy(update={"is_demo": False}), consent=True)
        store._exec("UPDATE patients SET family_id = ? WHERE id = ?", (fid, p.id))
        return {"family": {"id": fid, "name": body.name.strip(), "role": "owner"},
                "patient": {"id": p.id, "name": p.name}}

    @r.get("/families/{fid}")
    def get_family(fid: int, user: dict = Depends(user_or_401), store: Store = Depends(get_store)) -> dict:
        role = family_or_404(store, fid, user)
        fam = store._all("SELECT id, name FROM families WHERE id = ?", (fid,))[0]
        return {**fam, "role": role, "members": members(store, fid),
                "patients": store._all("SELECT id, name FROM patients WHERE family_id = ? ORDER BY id", (fid,))}

    @r.post("/families/{fid}/invites", status_code=201, dependencies=[Depends(limit_writes)])
    def create_invite(fid: int, body: InviteIn, user: dict = Depends(user_or_401),
                      store: Store = Depends(get_store)) -> dict:
        owner_only(family_or_404(store, fid, user))
        if len(members(store, fid)) >= MAX_MEMBERS:
            raise HTTPException(409, f"A family can have {MAX_MEMBERS} members")
        token = secrets.token_urlsafe(24)
        now = _now()
        expires = _iso(now + timedelta(days=INVITE_DAYS))
        store._insert("INSERT INTO family_invites (family_id, token_hash, role, created_by, created_at, expires_at) "
                      "VALUES (?, ?, ?, ?, ?, ?)", (fid, token_hash(token), body.role, user["id"], _iso(now), expires))
        return {"token": token, "link": f"{notify.app_url()}/invite/{token}", "role": body.role, "expires_at": expires}

    @r.post("/invites/accept", dependencies=[Depends(limit_writes)])
    def accept_invite(body: AcceptIn, user: dict = Depends(user_or_401), store: Store = Depends(get_store)) -> dict:
        rows = store._all("SELECT * FROM family_invites WHERE token_hash = ?", (token_hash(body.token),))
        if not rows:
            raise HTTPException(404, "This invite link is not valid")
        inv = rows[0]
        already = member_role(store, inv["family_id"], user["id"])
        if already:
            return {"family_id": inv["family_id"], "role": already}
        if inv["used_at"] or _past(inv["expires_at"]):
            raise HTTPException(410, "This invite link has been used or has expired. Ask for a new one.")
        if len(members(store, inv["family_id"])) >= MAX_MEMBERS:
            raise HTTPException(409, f"This family already has {MAX_MEMBERS} members")
        now = _iso(_now())
        store._many([
            ("INSERT INTO family_members (family_id, user_id, role, joined_at) VALUES (?, ?, ?, ?)",
             (inv["family_id"], user["id"], inv["role"], now)),
            ("UPDATE family_invites SET used_at = ?, used_by = ? WHERE id = ?", (now, user["id"], inv["id"])),
        ])
        return {"family_id": inv["family_id"], "role": inv["role"]}

    @r.patch("/families/{fid}/members/{uid}", dependencies=[Depends(limit_writes)])
    def change_role(fid: int, uid: int, body: RoleIn, user: dict = Depends(user_or_401),
                    store: Store = Depends(get_store)) -> dict:
        owner_only(family_or_404(store, fid, user))
        current = member_role(store, fid, uid)
        if current is None:
            raise HTTPException(404, "Member not found")
        if current == "owner" and body.role != "owner" and owners(store, fid) == 1:
            raise HTTPException(409, "A family needs at least one owner")
        store._exec("UPDATE family_members SET role = ? WHERE family_id = ? AND user_id = ?", (body.role, fid, uid))
        return {"user_id": uid, "role": body.role}

    @r.delete("/families/{fid}/members/{uid}", status_code=204, dependencies=[Depends(limit_writes)])
    def remove_member(fid: int, uid: int, user: dict = Depends(user_or_401),
                      store: Store = Depends(get_store)) -> Response:
        role = family_or_404(store, fid, user)
        if uid != user["id"]:
            owner_only(role)  # anyone may leave; only an owner removes others
        current = member_role(store, fid, uid)
        if current is None:
            raise HTTPException(404, "Member not found")
        if current == "owner" and owners(store, fid) == 1:
            raise HTTPException(409, "A family needs at least one owner")
        store._exec("DELETE FROM family_members WHERE family_id = ? AND user_id = ?", (fid, uid))
        return Response(status_code=204)

    # -- an old family-key household moves into a family --
    @r.post("/patients/{pid}/claim", dependencies=[Depends(limit_writes)])
    def claim(pid: int, body: ClaimIn | None = None, x_family_key: str | None = Header(default=None),
              user: dict = Depends(user_or_401), store: Store = Depends(get_store)) -> dict:
        p = store.get_patient(pid)
        key = store.family_key(pid) if p else None
        if p is None or p.is_demo or not (x_family_key and key and secrets.compare_digest(x_family_key, key)):
            raise HTTPException(404, "Patient not found")
        family_id, _ = patient_family(store, pid)
        if family_id:
            raise HTTPException(409, "This household already belongs to a family")
        now = _iso(_now())
        if body and body.family_id:
            if member_role(store, body.family_id, user["id"]) not in WRITERS:
                raise HTTPException(404, "Family not found")
            fid = body.family_id
        else:
            fid = store._insert("INSERT INTO families (name, created_by, created_at) VALUES (?, ?, ?)",
                                (p.name, user["id"], now))
            store._exec("INSERT INTO family_members (family_id, user_id, role, joined_at) VALUES (?, ?, 'owner', ?)",
                        (fid, user["id"], now))
        store._exec("UPDATE patients SET family_id = ?, claimed_at = ? WHERE id = ?", (fid, now, pid))
        name = store._all("SELECT name FROM families WHERE id = ?", (fid,))[0]["name"]
        return {"family": {"id": fid, "name": name}, "patient": {"id": pid, "name": p.name}}

    return r
