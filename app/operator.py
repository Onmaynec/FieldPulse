"""Offline operator-only first administrator and audited MFA recovery."""
import argparse
import getpass
import os

from sqlalchemy import select, text, update

from .auth import audit
from .db import SessionLocal
from .models import Organization, PasswordReset, User, now
from .security import hash_password, revoke_user_sessions


def bootstrap(db, email, name, organization, password):
    email = email.strip().lower()
    if email.count("@") != 1 or any(not part or any(c.isspace() for c in part) for part in email.split("@")) or len(email) > 200:
        raise ValueError("Некорректная электронная почта")
    if not name.strip() or len(name) > 120 or not organization.strip() or len(organization) > 160:
        raise ValueError("Некорректное имя или организация")
    if len(password) < 16 or len(password) > 256:
        raise ValueError("Пароль администратора: 16–256 символов")
    if db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(846093225)"))
    if db.scalar(select(User.id).where(User.role == "admin").limit(1)):
        raise ValueError("Администратор уже существует")
    org = db.scalar(select(Organization).where(Organization.name == organization))
    if not org:
        org = Organization(name=organization)
        db.add(org)
        db.flush()
    user = User(email=email.strip().lower(), name=name, org_id=org.id,
                password_hash=hash_password(password), role="admin", active=True)
    db.add(user)
    db.flush()
    audit(db, user.id, "administrator_bootstrapped", user.id)
    db.commit()
    return user.id


def recover_mfa(db, email):
    user = db.scalar(select(User).where(User.email == email.strip().lower()).with_for_update())
    if not user:
        raise ValueError("Пользователь не найден")
    user.mfa_secret = user.mfa_pending = user.mfa_pending_until = user.mfa_last_step = None
    revoke_user_sessions(db, user.id)
    db.execute(update(PasswordReset).where(PasswordReset.user_id == user.id,
               PasswordReset.used_at.is_(None)).values(used_at=now()))
    audit(db, None, "operator_mfa_recovery", user.id)
    db.commit()


def main():
    parser = argparse.ArgumentParser(description="FieldPulse operator (local trusted shell)")
    parser.add_argument("action", choices=("bootstrap-admin", "recover-mfa"))
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", default="Администратор")
    parser.add_argument("--organization", default="FieldPulse")
    parser.add_argument("--confirm-recovery", action="store_true")
    args = parser.parse_args()
    with SessionLocal() as db:
        if args.action == "bootstrap-admin":
            if not os.isatty(0):
                parser.error("Interactive terminal is required")
            password = getpass.getpass("Пароль: ")
            if password != getpass.getpass("Повторите пароль: "):
                parser.error("Пароли не совпадают")
            from .media import bucket_ready, client
            bucket_ready(client())
            print("Администратор создан:", bootstrap(db, args.email, args.name, args.organization, password))
        else:
            if not args.confirm_recovery:
                parser.error("Verify identity and --confirm-recovery")
            recover_mfa(db, args.email)
            print("2FA сброшена; все сессии и коды сброса отозваны")


if __name__ == "__main__":
    main()
