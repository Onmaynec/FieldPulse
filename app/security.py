"""Server-side sessions and centralized authorization boundaries."""
import hashlib
import hmac
import os
import secrets
from datetime import timedelta

from fastapi import Depends, HTTPException, Request
from sqlalchemy import false, select, update
from sqlalchemy.orm import Session

from .config import secret
from .db import get_db
from .models import AuthSession, Site, Ticket, User, now
from .sla import aware

SESSION_SECRET = secret("SESSION_SECRET", "unsafe-development-only-change-me")
SESSION_AGE = 12 * 60 * 60
STAFF_ROLES = ("admin", "dispatcher", "manager")
ALL_ROLES = (*STAFF_ROLES, "engineer", "client")


def hash_password(password):
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return salt.hex() + ":" + digest.hex()


def verify_password(password, value):
    try:
        salt, original = (bytes.fromhex(x) for x in value.split(":"))
        candidate = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
        return hmac.compare_digest(original, candidate)
    except (ValueError, TypeError):
        return False


def token_hash(purpose, value):
    return hmac.new(SESSION_SECRET.encode(), (purpose + ":" + value).encode(),
                    hashlib.sha256).hexdigest()


def session_from_request(request, db):
    cookie = request.cookies.get("fp_session", "")
    if not cookie or len(cookie) > 128:
        return None, None
    row = db.scalar(select(AuthSession).where(AuthSession.token_hash == token_hash("session", cookie)))
    if not row or row.revoked_at or aware(row.expires_at) <= now():
        return None, None
    user = db.get(User, row.user_id, populate_existing=True)
    if not user or not user.active or user.role not in ALL_ROLES:
        return None, None
    return row, user


def issue_session(db, user, request, response):
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    old_token = request.cookies.get("fp_session", "")
    if old_token and len(old_token) <= 128:
        # Do not refresh the User ORM row here: login has just consumed a TOTP.
        prior = db.scalar(select(AuthSession).where(
            AuthSession.token_hash == token_hash("session", old_token), AuthSession.user_id == user.id))
        if prior:
            prior.revoked_at = now()
    row = AuthSession(user_id=user.id, token_hash=token_hash("session", token),
                      csrf_hash=token_hash("csrf", csrf), expires_at=now()+timedelta(seconds=SESSION_AGE),
                      user_agent=request.headers.get("User-Agent", "")[:200])
    db.add(row)
    secure = os.getenv("COOKIE_SECURE", "0") == "1"
    for name, value, http_only in (("fp_session", token, True), ("fp_csrf", csrf, False)):
        response.set_cookie(name, value, max_age=SESSION_AGE, httponly=http_only,
                            secure=secure, samesite="strict", path="/")
    return row


def revoke_user_sessions(db, user_id):
    db.execute(update(AuthSession).where(AuthSession.user_id == user_id,
                                        AuthSession.revoked_at.is_(None)).values(revoked_at=now()))


def scope_for(user):
    if user.role == "admin":
        return {"mode": "all", "permissions": "manage", "areas": [], "departments": []}
    if user.role not in ("dispatcher", "manager"):
        return {}
    value = user.access_scope or {}
    return {"mode": value.get("mode", "none"), "permissions": value.get("permissions", "read"),
            "areas": value.get("areas", []), "departments": value.get("departments", [])}


def unrestricted(user):
    return user.role in STAFF_ROLES and scope_for(user)["mode"] == "all"


def can_manage(user):
    return user.role not in STAFF_ROLES or scope_for(user)["permissions"] == "manage"


def site_visibility(user):
    if user.role == "client":
        return Site.org_id == user.org_id
    if user.role == "engineer":
        return Site.id.in_(select(Ticket.site_id).where(Ticket.assignee_id == user.id))
    if unrestricted(user):
        from sqlalchemy import true
        return true()
    scope = scope_for(user)
    if scope.get("mode") != "restricted" or not (scope["areas"] or scope["departments"]):
        return false()
    from sqlalchemy import and_, true
    return and_(Site.area.in_(scope["areas"]) if scope["areas"] else true(),
                Site.department.in_(scope["departments"]) if scope["departments"] else true())


def current_user(request: Request, db: Session = Depends(get_db)):
    row, user = session_from_request(request, db)
    if not row:
        raise HTTPException(401, detail="Сессия недействительна. Войдите в систему")
    request.state.auth_session = row.id
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        c = request.cookies.get("fp_csrf", "")
        header = request.headers.get("X-CSRF-Token", "")
        if (not c or len(c) > 128 or len(header) > 128 or not c.isascii() or not header.isascii() or not hmac.compare_digest(c, header) or
                not hmac.compare_digest(token_hash("csrf", c), row.csrf_hash)):
            raise HTTPException(403, detail="Не пройдена проверка CSRF")
        # Personal security and filters are not business-data mutations.
        path = request.url.path
        personal = path.startswith("/api/v1/auth/") or path == "/api/v1/tickets/views" or path.startswith("/api/v1/tickets/views/")
        if not personal and not can_manage(user):
            raise HTTPException(403, detail="Набор разрешений: только чтение")
    return user


def roles(*names):
    def guard(user: User = Depends(current_user)):
        if user.role not in names:
            raise HTTPException(403, detail="Недостаточно прав")
        return user
    return guard


def global_staff(user: User = Depends(roles(*STAFF_ROLES))):
    if not unrestricted(user):
        raise HTTPException(403, detail="Общесистемные данные доступны только персоналу с полной областью")
    return user


def access_ticket(db, user, ticket):
    from .ticket_queries import visibility
    if not ticket or not db.scalar(select(Ticket.id).where(Ticket.id == ticket.id, visibility(user))):
        raise HTTPException(404, detail="Заявка не найдена")
    return ticket


def access_site(db, user, site):
    if not site or not db.scalar(select(Site.id).where(Site.id == site.id, site_visibility(user))):
        raise HTTPException(404, detail="Объект не найден")
    if user.role == "engineer":
        raise HTTPException(403, detail="Недостаточно прав")
    return site
