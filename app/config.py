"""Configuration from environment or mounted secret files, never both."""
import os
from pathlib import Path

from sqlalchemy.engine import URL


def secret(name, default=""):
    value, filename = os.getenv(name), os.getenv(name + "_FILE")
    if value is not None and filename:
        raise RuntimeError(f"Specify only {name} or {name}_FILE")
    if filename:
        result = Path(filename).read_text(encoding="utf-8").rstrip("\r\n")
        if not result:
            raise RuntimeError(f"Empty secret file for {name}")
        return result
    return value if value is not None else default


def production():
    return os.getenv("FP_ENV", "development") == "production"


def database_url():
    if os.getenv("DB_PASSWORD_FILE"):
        if os.getenv("DATABASE_URL") or os.getenv("DATABASE_URL_FILE"):
            raise RuntimeError("Conflicting database configuration")
        return URL.create("postgresql+psycopg", username=os.environ["DB_USER"],
                          password=secret("DB_PASSWORD"), host=os.getenv("DB_HOST", "postgres"),
                          database=os.getenv("DB_NAME", "fieldpulse"))
    return secret("DATABASE_URL", "sqlite:///./fieldpulse.db")


def validate_api_config():
    if not production():
        return
    from cryptography.fernet import Fernet
    from sqlalchemy.engine import make_url
    session = secret("SESSION_SECRET")
    if len(session) < 43 or session.startswith(("unsafe", "set-a-", "change-to-")):
        raise RuntimeError("Production requires a strong SESSION_SECRET")
    if os.getenv("COOKIE_SECURE") != "1":
        raise RuntimeError("Production requires COOKIE_SECURE=1")
    try:
        key = secret("MFA_ENCRYPTION_KEY")
        Fernet(key.encode())
    except (ValueError, TypeError):
        raise RuntimeError("Production requires a separate valid MFA_ENCRYPTION_KEY") from None
    if key == session:
        raise RuntimeError("MFA and session keys must differ")
    if make_url(database_url()).get_backend_name() != "postgresql":
        raise RuntimeError("Production requires PostgreSQL")
    if len(secret("S3_SECRET_KEY")) < 24 or secret("S3_SECRET_KEY") == "local-dev-object-storage":
        raise RuntimeError("Production requires a strong S3_SECRET_KEY")
