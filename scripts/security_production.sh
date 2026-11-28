#!/usr/bin/env bash
# Disposable production-shaped stack, never use on a live host.
set -Eeuo pipefail
cd "$(dirname "$0")/.."
export FP_SECRETS_DIR
FP_SECRETS_DIR=$(mktemp -d)
export FP_PUBLIC_HOST=localhost FP_HTTP_PORT=8081 FP_HTTPS_PORT=8443
out="$PWD/security-artifacts"
mkdir -p "$out"
compose=(docker compose -p "fp-security-${GITHUB_RUN_ID:-$$}-${GITHUB_RUN_ATTEMPT:-1}" -f compose.production.yaml)
cleanup() {
  code=$?
  if [ "$code" -ne 0 ]; then "${compose[@]}" logs --tail 100 || true; fi
  "${compose[@]}" down -v --remove-orphans || true
  rm -rf "$FP_SECRETS_DIR"
}
trap cleanup EXIT
for file in postgres_password db_owner_password db_runtime_password db_backup_password s3_password session_secret; do
  openssl rand -hex 32 > "$FP_SECRETS_DIR/$file"
done
openssl rand -base64 32 | tr '+/' '-_' > "$FP_SECRETS_DIR/mfa_key"
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj "/CN=localhost"   -keyout "$FP_SECRETS_DIR/tls_key" -out "$FP_SECRETS_DIR/tls_certificate" 2>/dev/null
# File mounts are read-only; parent directory is private on the host.
chmod 700 "$FP_SECRETS_DIR"
chmod 444 "$FP_SECRETS_DIR"/*
"${compose[@]}" config -q
"${compose[@]}" up -d --build
for n in {1..50}; do
  if curl -kfsS https://localhost:8443/health/ready; then break; fi
  sleep 3
done
curl -kfsS https://localhost:8443/health/ready
# A fresh stack has no preconfigured credentials, bootstrap only via trusted shell.
"${compose[@]}" exec -T api python - <<'PY'
from app.db import SessionLocal
from app.media import bucket_ready, client
from app.operator import bootstrap
from sqlalchemy import select
from app.models import User
with SessionLocal() as db:
    assert not db.scalar(select(User.id).limit(1))
    bootstrap(db, "operator@example.test", "Operator", "Test service", "throwaway-CI-password-2026")
bucket_ready(client())
PY
"${compose[@]}" exec -T api python - <<'PY'
from app.db import SessionLocal
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
with SessionLocal() as db:
    assert db.execute(text("SELECT current_user")).scalar() == "fp_runtime"
    assert not db.execute(text("SELECT rolsuper FROM pg_roles WHERE rolname=current_user")).scalar()
    for stmt in ("CREATE TABLE forbidden_test(id int)", "UPDATE security_audit SET action='tampered'",
                 "DELETE FROM admin_audit", "TRUNCATE events", "ALTER TABLE users ADD COLUMN forbidden_test int"):
        try:
            db.execute(text(stmt))
        except DBAPIError:
            db.rollback()
        else:
            db.rollback()
            raise AssertionError(stmt)
PY
"${compose[@]}" --profile backup run --rm --no-deps -T backup python - <<'PY'
from app.db import SessionLocal
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
with SessionLocal() as db:
    assert db.execute(text("SELECT current_user")).scalar() == "fp_backup"
    assert db.execute(text("SELECT count(*) FROM users")).scalar() == 1
    try:
        db.execute(text("UPDATE users SET active=false"))
    except DBAPIError:
        db.rollback()
    else:
        raise AssertionError("Backup user can write")
PY
"${compose[@]}" --profile backup run --rm --no-deps -T backup python -m app.backup_scheduler --once --keep 1 > "$out/production-backup.json"
python - "$out" <<'PY'
import http.cookiejar, json, pathlib, ssl, sys, urllib.request, urllib.error
out = pathlib.Path(sys.argv[1])
root = "https://localhost:8443"
ctx = ssl.create_default_context()
ctx.check_hostname = False
ctx.verify_mode = ssl.CERT_NONE  # Disposable self-signed certificate in this test only.
cookies = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=ctx), urllib.request.HTTPCookieProcessor(cookies))
def req(path, data=None, method=None, headers=None):
    headers = dict(headers or {})
    if data is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(data).encode()
    return opener.open(urllib.request.Request(root + path, data=data, method=method, headers=headers), timeout=15)
assert json.load(req("/api/v1/auth/config")) == {"demo":False}
assert json.load(req("/health/storage"))["status"] == "ok"
try:
    req("/api/docs")
    raise AssertionError("Public Swagger active")
except urllib.error.HTTPError as exc:
    assert exc.code == 404
with req("/api/v1/auth/login", {"email":"operator@example.test","password":"throwaway-CI-password-2026"}) as response:
    assert response.headers["Strict-Transport-Security"].startswith("max-age=")
    assert response.headers["Cache-Control"] == "no-store"
    tokens=response.headers.get_all("Set-Cookie")
    assert any("fp_session=" in x and "HttpOnly" in x and "Secure" in x and "SameSite=strict" in x for x in tokens), tokens
    assert json.load(response)["role"] == "admin"
assert json.load(req("/api/v1/auth/me"))["role"] == "admin"
csrf = next(c.value for c in cookies if c.name=="fp_csrf")
assert json.load(req("/api/v1/auth/logout", {}, headers={"X-CSRF-Token":csrf}))["ok"]
try:
    req("/api/v1/auth/me")
    raise AssertionError("Revoked session still authenticated")
except urllib.error.HTTPError as exc:
    assert exc.code == 401
assert json.load(open(out/"production-backup.json"))["state"] == "ok"
(out/"production-security.json").write_text(json.dumps({"tls_cookie":True,"superuser":False,
    "runtime_ddl_denied":True,"audit_mutations_denied":True,"backup_read_only":True,
    "fresh_setup":True,"demo_disabled":True,"session_revocation":True},indent=2))
PY
