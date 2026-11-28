"""Password authentication, per-user MFA and one-time reset capabilities."""
import base64
import hashlib
import hmac
import secrets
import struct
import time
from datetime import timedelta
from urllib.parse import quote

from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select, text, update
from sqlalchemy.orm import Session

from .config import secret, production
from .db import get_db
from .models import AuthAttempt, AuthSession, PasswordReset, SecurityAudit, User, now
from .security import (SESSION_SECRET, current_user, hash_password, issue_session, revoke_user_sessions,
                       scope_for, token_hash, verify_password, roles)
from .sla import aware

router = APIRouter(prefix="/api/v1/auth", tags=["authentication"])
# Same expensive password check for nonexistent users.
DUMMY_PASSWORD = hash_password(secrets.token_urlsafe(32))


def audit(db, actor, action, target, data=None):
    db.add(SecurityAudit(actor_id=actor, action=action, target=target, data=data or {}))


def person(u):
    return {"id": u.id, "name": u.name, "email": u.email, "role": u.role, "area": u.area,
            "skills": u.skills, "scope": scope_for(u), "mfa_enabled": bool(u.mfa_secret)}


def lock_user(db, user_id):
    return db.scalar(select(User).where(User.id == user_id).with_for_update()
                     .execution_options(populate_existing=True))


def fernet():
    key = secret("MFA_ENCRYPTION_KEY")
    # Local demo only; production rejects absent/weak keys during startup.
    return Fernet(key.encode() if key else base64.urlsafe_b64encode(
        hashlib.sha256(("demo-mfa:" + SESSION_SECRET).encode()).digest()))


def otp(seed, step):
    raw = base64.b32decode(seed + "=" * (-len(seed) % 8))
    mac = hmac.new(raw, struct.pack(">Q", step), hashlib.sha1).digest()
    offset = mac[-1] & 15
    return f"{(int.from_bytes(mac[offset:offset+4], 'big') & 0x7fffffff) % 1000000:06d}"


def consume_otp(user, encrypted, code):
    if not code or len(code) != 6 or not code.isascii() or not code.isdigit():
        return False
    try:
        seed = fernet().decrypt(encrypted.encode()).decode()
    except InvalidToken:
        return False
    step = int(time.time()) // 30
    matches = [s for s in (step-1, step, step+1) if s > (user.mfa_last_step or -1)
               and hmac.compare_digest(otp(seed, s), code)]
    if not matches:
        return False
    user.mfa_last_step = max(matches)
    return True


def fingerprints(email, request):
    remote = request.client.host if request.client else "unknown"
    return [(token_hash("login-account", email), 5), (token_hash("login-ip", remote), 50)]


def throttle(db, keys):
    cutoff = now() - timedelta(minutes=15)
    # Locks serialize all account/IP checks, including simultaneous failed requests.
    if db.bind.dialect.name == "postgresql":
        for key, _ in sorted(keys):
            db.execute(text("SELECT pg_advisory_xact_lock(:key)"),
                       {"key": int.from_bytes(bytes.fromhex(key)[:8], "big", signed=True)})
    # Old attempts are pruned by the worker (not by concurrent logins).
    for key, limit in keys:
        failures = db.scalar(select(func.count(AuthAttempt.id)).where(
            AuthAttempt.fingerprint == key, AuthAttempt.created_at >= cutoff)) or 0
        if failures >= limit:
            raise HTTPException(429, detail="Слишком много попыток. Повторите через 15 минут")


def failed(db, keys):
    db.add_all([AuthAttempt(fingerprint=key, created_at=now()) for key, _ in keys])
    db.commit()


class LoginInput(BaseModel):
    email: str = Field(max_length=200)
    password: str = Field(max_length=256)
    code: str = Field(default="", max_length=6)


class VerifyInput(BaseModel):
    password: str = Field(max_length=256)
    code: str = Field(default="", max_length=6)


class PasswordInput(VerifyInput):
    new_password: str = Field(min_length=12, max_length=256)


class ResetInput(BaseModel):
    token: str = Field(min_length=32, max_length=128)
    new_password: str = Field(min_length=12, max_length=256)
    code: str = Field(default="", max_length=6)


@router.get("/config")
def auth_config():
    return {"demo": not production()}


@router.post("/login")
def login(data: LoginInput, request: Request, response: Response, db: Session = Depends(get_db)):
    email = data.email.strip().lower()
    keys = fingerprints(email, request)
    throttle(db, keys)
    u = db.scalar(select(User).where(User.email == email).with_for_update())
    verified = verify_password(data.password, u.password_hash if u else DUMMY_PASSWORD)
    if not u or not u.active or not verified:
        failed(db, keys)
        raise HTTPException(401, detail="Неверные учётные данные")
    if u.mfa_secret:
        if not data.code:
            # Password is valid; require OTP but create no partial session.
            raise HTTPException(401, detail={"code": "MFA_REQUIRED"})
        if not consume_otp(u, u.mfa_secret, data.code):
            failed(db, keys)
            raise HTTPException(401, detail="Неверный или уже использованный код")
    # Clear account failures only; IP-global failures are retained.
    db.query(AuthAttempt).filter(AuthAttempt.fingerprint == keys[0][0]).delete(synchronize_session=False)
    issue_session(db, u, request, response)
    audit(db, u.id, "login", u.id)
    db.commit()
    return person(u)


def require_password(db, user, data, request, *, mfa=True):
    keys = fingerprints(user.email, request)
    throttle(db, keys)
    u = lock_user(db, user.id)
    if not u or not u.active or not verify_password(data.password, u.password_hash) or (
        mfa and u.mfa_secret and not consume_otp(u, u.mfa_secret, data.code)
    ):
        failed(db, keys)
        raise HTTPException(401, detail="Не пройдена повторная аутентификация")
    return u


@router.get("/me")
def me(user: User = Depends(current_user)):
    return person(user)


@router.post("/logout")
def logout(request: Request, response: Response, user: User = Depends(current_user),
           db: Session = Depends(get_db)):
    db.execute(update(AuthSession).where(AuthSession.id == request.state.auth_session).values(revoked_at=now()))
    audit(db, user.id, "logout", user.id)
    db.commit()
    response.delete_cookie("fp_session", path="/")
    response.delete_cookie("fp_csrf", path="/")
    return {"ok": True}


@router.get("/sessions")
def sessions(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(AuthSession).where(AuthSession.user_id == user.id,
                     AuthSession.revoked_at.is_(None), AuthSession.expires_at > now())
                     .order_by(AuthSession.created_at.desc()).limit(100)).all()
    return [{"id": r.id, "created_at": aware(r.created_at).isoformat(),
             "expires_at": aware(r.expires_at).isoformat(), "user_agent": r.user_agent,
             "current": r.id == request.state.auth_session} for r in rows]


@router.delete("/sessions/{session_id}")
def revoke(session_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)):
    r = db.scalar(select(AuthSession).where(AuthSession.id == session_id, AuthSession.user_id == user.id)
                  .with_for_update())
    if not r:
        raise HTTPException(404, detail="Сессия не найдена")
    if not r.revoked_at:
        r.revoked_at = now()
        audit(db, user.id, "session_revoked", r.id)
        db.commit()
    return {"ok": True}


@router.post("/password/change")
def change_password(data: PasswordInput, request: Request, user: User = Depends(current_user),
                    db: Session = Depends(get_db)):
    u = require_password(db, user, data, request)
    u.password_hash = hash_password(data.new_password)
    u.mfa_pending = u.mfa_pending_until = None
    revoke_user_sessions(db, u.id)
    db.execute(update(PasswordReset).where(PasswordReset.user_id == u.id,
               PasswordReset.used_at.is_(None)).values(used_at=now()))
    audit(db, u.id, "password_changed", u.id)
    db.commit()
    return {"ok": True}


@router.post("/mfa/start")
def start_mfa(data: VerifyInput, request: Request, user: User = Depends(current_user),
              db: Session = Depends(get_db)):
    u = require_password(db, user, data, request)
    if u.mfa_secret:
        raise HTTPException(409, detail="Двухфакторная защита уже включена")
    seed = base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")
    u.mfa_pending = fernet().encrypt(seed.encode()).decode()
    u.mfa_pending_until = now() + timedelta(minutes=10)
    db.commit()
    return {"secret": seed, "uri": f"otpauth://totp/FieldPulse:{quote(u.email, safe='')}?secret={seed}&issuer=FieldPulse&digits=6&period=30"}


@router.post("/mfa/confirm")
def confirm_mfa(data: VerifyInput, request: Request, user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    u = require_password(db, user, data, request)
    if u.mfa_secret or not u.mfa_pending or not u.mfa_pending_until or aware(u.mfa_pending_until) <= now():
        raise HTTPException(409, detail="Нет активной настройки 2FA")
    if not consume_otp(u, u.mfa_pending, data.code):
        failed(db, fingerprints(u.email, request))
        raise HTTPException(422, detail="Неверный код")
    u.mfa_secret, u.mfa_pending, u.mfa_pending_until = u.mfa_pending, None, None
    revoke_user_sessions(db, u.id)
    audit(db, u.id, "mfa_enabled", u.id)
    db.commit()
    return {"ok": True}


@router.post("/mfa/disable")
def disable_mfa(data: VerifyInput, request: Request, user: User = Depends(current_user),
                db: Session = Depends(get_db)):
    u = require_password(db, user, data, request)
    if not u.mfa_secret:
        raise HTTPException(409, detail="2FA не включена")
    u.mfa_secret = u.mfa_pending = u.mfa_pending_until = u.mfa_last_step = None
    revoke_user_sessions(db, u.id)
    audit(db, u.id, "mfa_disabled", u.id)
    db.commit()
    return {"ok": True}


@router.post("/password/reset/{user_id}")
def issue_reset(user_id: str, data: VerifyInput, request: Request,
                actor: User = Depends(roles("admin")), db: Session = Depends(get_db)):
    # Do not hold the administrator row while taking another administrator lock.
    require_password(db, actor, data, request)
    db.commit()
    target = lock_user(db, user_id)
    if not target or not target.active or (target.role == "admin" and target.id != actor.id):
        raise HTTPException(404, detail="Пользователь недоступен")
    db.execute(update(PasswordReset).where(PasswordReset.user_id == target.id,
               PasswordReset.used_at.is_(None)).values(used_at=now()))
    value = secrets.token_urlsafe(32)
    db.add(PasswordReset(user_id=target.id, token_hash=token_hash("reset", value),
                         expires_at=now()+timedelta(minutes=30)))
    audit(db, actor.id, "password_reset_issued", target.id)
    db.commit()
    return {"token": value, "expires_in_seconds": 1800}


@router.post("/password/reset")
def reset_password(data: ResetInput, request: Request, db: Session = Depends(get_db)):
    digest = token_hash("reset", data.token)
    row = db.scalar(select(PasswordReset).where(PasswordReset.token_hash == digest))
    if not row:
        raise HTTPException(400, detail="Недействительный или истёкший токен")
    # Lock order: throttle -> user -> reset (same order as issue/change).
    identity = db.get(User, row.user_id)
    keys = fingerprints(identity.email, request)
    throttle(db, keys)
    u = lock_user(db, row.user_id)
    row = db.scalar(select(PasswordReset).where(PasswordReset.id == row.id)
                    .with_for_update().execution_options(populate_existing=True))
    if not u.active or row.used_at or aware(row.expires_at) <= now():
        raise HTTPException(400, detail="Недействительный или истёкший токен")
    if u.mfa_secret and not consume_otp(u, u.mfa_secret, data.code):
        failed(db, keys)
        raise HTTPException(401, detail="Требуется действующий код 2FA")
    row.used_at = now()
    u.password_hash = hash_password(data.new_password)
    u.mfa_pending = u.mfa_pending_until = None
    revoke_user_sessions(db, u.id)
    audit(db, u.id, "password_reset_used", u.id)
    db.commit()
    return {"ok": True}
