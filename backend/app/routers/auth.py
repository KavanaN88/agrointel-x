import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status

from ..config import settings
from ..db import q_all, q_one, q_exec, transaction
from ..audit import audit
from ..deps import current_user
from ..schemas import (ChangePasswordIn, ForgotIn, LoginIn, ProfileIn, RefreshIn, RegisterIn, ResetIn)
from ..security import (clear_login_failures, create_access_token, hash_password, login_locked, new_refresh_token,
                        password_needs_rehash, password_problems, record_login_failure, sha256, verify_password)
from ..services import notify

router = APIRouter(prefix="/api/auth", tags=["auth"])
USER_COLS = "id, full_name, email, mobile, address, preferred_language, role, created_at"


def _session(user: dict, request: Request) -> dict:
    refresh = new_refresh_token()
    exp = datetime.now(timezone.utc) + timedelta(days=settings.refresh_token_days)
    ip = request.client.host if request.client else None
    row = q_one("""INSERT INTO refresh_tokens (user_id, token_hash, user_agent, ip_address, expires_at)
                   VALUES (%s,%s,%s,%s,%s) RETURNING id""",
                (user["id"], sha256(refresh), (request.headers.get("user-agent") or "")[:200], ip, exp))
    return {"access_token": create_access_token(str(user["id"]), user["role"], str(row["id"])),
            "refresh_token": refresh, "token_type": "bearer", "expires_in": settings.access_token_minutes * 60,
            "user": {k: user[k] for k in ("id", "full_name", "email", "mobile", "address", "preferred_language", "role")}}


@router.post("/register", status_code=201)
def register(body: RegisterIn, request: Request):
    problems = password_problems(body.password)
    if problems:
        raise HTTPException(422, {"password": problems})
    if q_one("SELECT 1 AS x FROM users WHERE lower(email)=lower(%s)", (body.email,)):
        raise HTTPException(409, "An account with this email already exists")
    with transaction() as c:
        user = c.execute(f"""INSERT INTO users (full_name, email, mobile, password_hash, preferred_language, address)
                             VALUES (%s,%s,%s,%s,%s,%s) RETURNING {USER_COLS}""",
                         (body.full_name.strip(), body.email, body.mobile.strip(), hash_password(body.password),
                          body.preferred_language, body.address)).fetchone()
        c.execute("INSERT INTO notification_preferences (user_id) VALUES (%s)", (user["id"],))
    audit("register", str(user["id"]), request)
    return _session(user, request)


@router.post("/login")
def login(body: LoginIn, request: Request):
    email = body.email.lower()
    if login_locked(email):
        raise HTTPException(429, f"Too many failed attempts. Try again in {settings.login_lock_minutes} minutes.")
    row = q_one("SELECT *, password_hash FROM users WHERE lower(email)=%s AND is_active", (email,))
    # verify against a dummy hash when the user does not exist, so timing does not reveal accounts
    ok = verify_password(body.password, row["password_hash"] if row else hash_password("dummy-Password-1!"))
    if not row or not ok:
        record_login_failure(email)
        audit("login_failed", str(row["id"]) if row else None, request, email=email)
        raise HTTPException(401, "Incorrect email or password")
    clear_login_failures(email)
    if password_needs_rehash(row["password_hash"]):
        q_exec("UPDATE users SET password_hash=%s WHERE id=%s", (hash_password(body.password), row["id"]))
    q_exec("UPDATE users SET last_login_at=now() WHERE id=%s", (row["id"],))
    audit("login", str(row["id"]), request)
    return _session(row, request)


@router.post("/refresh")
def refresh(body: RefreshIn):
    h = sha256(body.refresh_token)
    row = q_one("""SELECT t.id, u.id AS uid, u.role FROM refresh_tokens t JOIN users u ON u.id=t.user_id
                   WHERE t.token_hash=%s AND t.revoked_at IS NULL AND t.expires_at > now() AND u.is_active""", (h,))
    if not row:
        raise HTTPException(401, "Session expired")
    new = new_refresh_token()
    q_exec("UPDATE refresh_tokens SET token_hash=%s, last_used_at=now(), expires_at=%s WHERE id=%s",
           (sha256(new), datetime.now(timezone.utc) + timedelta(days=settings.refresh_token_days), row["id"]))
    return {"access_token": create_access_token(str(row["uid"]), row["role"], str(row["id"])), "refresh_token": new,
            "token_type": "bearer", "expires_in": settings.access_token_minutes * 60}


@router.post("/logout", status_code=204)
def logout(request: Request, user: dict = Depends(current_user)):
    audit("logout", str(user["id"]), request)
    q_exec("UPDATE refresh_tokens SET revoked_at=now() WHERE id=%s", (user["sid"],))


@router.get("/me")
def me(user: dict = Depends(current_user)):
    return {k: v for k, v in user.items() if k != "sid"}


@router.patch("/me")
def update_me(body: ProfileIn, user: dict = Depends(current_user)):
    data = body.model_dump(exclude_none=True)
    if data:
        sets = ", ".join(f"{k}=%s" for k in data)
        q_exec(f"UPDATE users SET {sets} WHERE id=%s", (*data.values(), user["id"]))
    return q_one(f"SELECT {USER_COLS} FROM users WHERE id=%s", (user["id"],))


@router.post("/change-password", status_code=204)
def change_password(body: ChangePasswordIn, request: Request, user: dict = Depends(current_user)):
    row = q_one("SELECT password_hash FROM users WHERE id=%s", (user["id"],))
    if not verify_password(body.current_password, row["password_hash"]):
        raise HTTPException(400, "Current password is incorrect")
    problems = password_problems(body.new_password)
    if problems:
        raise HTTPException(422, {"password": problems})
    q_exec("UPDATE users SET password_hash=%s WHERE id=%s", (hash_password(body.new_password), user["id"]))
    q_exec("UPDATE refresh_tokens SET revoked_at=now() WHERE user_id=%s AND id<>%s AND revoked_at IS NULL", (user["id"], user["sid"]))
    audit("password_changed", str(user["id"]), request)


@router.post("/forgot-password")
def forgot(body: ForgotIn):
    """Always answers the same way so it cannot be used to discover which emails have accounts."""
    out: dict = {"message": "If this email has an account, a reset code has been issued."}
    u = q_one("SELECT id, email FROM users WHERE lower(email)=lower(%s) AND is_active", (body.email,))
    if u:
        code = f"{secrets.randbelow(1_000_000):06d}"
        q_exec("UPDATE password_resets SET used_at=now() WHERE user_id=%s AND used_at IS NULL", (u["id"],))
        q_exec("INSERT INTO password_resets (user_id, code_hash, expires_at) VALUES (%s,%s, now() + interval '15 minutes')",
               (u["id"], sha256(code)))
        if notify.email_configured():
            notify.send_email(u["email"], "AGROINTEL-X password reset code", f"Your reset code is {code}. It expires in 15 minutes.")
        if settings.dev_return_reset_code:
            out["dev_code"] = code          # development only: there is no email provider by default
    return out


@router.post("/reset-password", status_code=204)
def reset(body: ResetIn, request: Request):
    problems = password_problems(body.new_password)
    if problems:
        raise HTTPException(422, {"password": problems})
    u = q_one("SELECT id FROM users WHERE lower(email)=lower(%s)", (body.email,))
    r = u and q_one("""SELECT id FROM password_resets WHERE user_id=%s AND code_hash=%s AND used_at IS NULL AND expires_at > now()""",
                    (u["id"], sha256(body.code)))
    if not r:
        raise HTTPException(400, "The code is wrong or has expired")
    q_exec("UPDATE password_resets SET used_at=now() WHERE id=%s", (r["id"],))
    q_exec("UPDATE users SET password_hash=%s WHERE id=%s", (hash_password(body.new_password), u["id"]))
    q_exec("UPDATE refresh_tokens SET revoked_at=now() WHERE user_id=%s AND revoked_at IS NULL", (u["id"],))
    clear_login_failures(body.email.lower())
    audit("password_reset", str(u["id"]), request)


@router.get("/sessions")
def sessions(user: dict = Depends(current_user)):
    rows = q_all("""SELECT id, user_agent, ip_address, created_at, last_used_at FROM refresh_tokens
                    WHERE user_id=%s AND revoked_at IS NULL AND expires_at > now() ORDER BY last_used_at DESC""", (user["id"],))
    return [{**r, "current": str(r["id"]) == user["sid"]} for r in rows]


@router.post("/sessions/revoke-others", status_code=204)
def revoke_others(user: dict = Depends(current_user)):
    q_exec("UPDATE refresh_tokens SET revoked_at=now() WHERE user_id=%s AND id<>%s AND revoked_at IS NULL", (user["id"], user["sid"]))


@router.delete("/sessions/{session_id}", status_code=204)
def revoke(session_id: UUID, user: dict = Depends(current_user)):
    q_exec("UPDATE refresh_tokens SET revoked_at=now() WHERE id=%s AND user_id=%s", (str(session_id), user["id"]))
