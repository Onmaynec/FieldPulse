import time
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select
from itsdangerous import URLSafeTimedSerializer

from app.main import app
from app.auth import otp, fernet
from app.models import User, AuthSession, PasswordReset, SecurityAudit, Attachment, Act, Event, now
from app.security import SESSION_SECRET, token_hash
from conftest import signin, create_ticket, post

BASE = "/api/v1"


def patch(client, path, data):
    return client.put(BASE + path, json=data, headers={"X-CSRF-Token": client.cookies["fp_csrf"]})


def delete(client, path):
    return client.delete(BASE + path, headers={"X-CSRF-Token": client.cookies["fp_csrf"]})


def uid(session, email):
    with session() as db:
        return db.scalar(select(User.id).where(User.email == email))


def test_session_revocation_and_bound_csrf(env):
    a, Session, _ = env
    signin(a, "a@test.local")
    cookie = a.cookies["fp_session"]
    with Session() as db:
        row = db.scalar(select(AuthSession))
        assert row.token_hash == token_hash("session", cookie)
        assert row.token_hash != cookie
    with TestClient(app) as b:
        signin(b, "a@test.local")
        sessions = a.get(BASE + "/auth/sessions").json()
        other = next(x for x in sessions if not x["current"])
        a.cookies.set("fp_csrf", b.cookies["fp_csrf"], domain="testserver.local", path="/")
        assert delete(a, "/auth/sessions/" + other["id"]).status_code == 403
        signin(a, "a@test.local")
        assert delete(a, "/auth/sessions/" + other["id"]).status_code == 200
        assert b.get(BASE + "/auth/me").status_code == 401
        assert a.get(BASE + "/auth/me").status_code == 200
    assert a.get(BASE + "/auth/me").headers["cache-control"] == "no-store"


def test_forged_old_cookie_and_expiry(env):
    c, Session, _ = env
    user_id = uid(Session, "a@test.local")
    c.cookies.set("fp_session", URLSafeTimedSerializer(SESSION_SECRET, salt="fieldpulse-session-v1").dumps(user_id))
    assert c.get(BASE + "/auth/me").status_code == 401
    c.cookies.clear()
    signin(c, "a@test.local")
    with Session() as db:
        row = db.scalar(select(AuthSession))
        row.expires_at = now() - timedelta(seconds=1)
        db.commit()
    assert c.get(BASE + "/auth/me").status_code == 401


def test_mfa_replay_encrypted_and_password_change(env, monkeypatch):
    c, Session, _ = env
    current = int(time.time()) // 30
    monkeypatch.setattr("app.auth.time.time", lambda: 30*current)
    csrf = signin(c, "a@test.local")
    setup = post(c, "/auth/mfa/start", {"password": "test-pass"}, csrf)
    assert setup.status_code == 200, setup.text
    seed = setup.json()["secret"]
    code = otp(seed, current)
    assert post(c, "/auth/mfa/confirm", {"password": "test-pass", "code": code}, csrf).status_code == 200
    assert c.get(BASE + "/auth/me").status_code == 401
    with Session() as db:
        u = db.get(User, uid(Session, "a@test.local"))
        assert u.mfa_secret != seed
        assert fernet().decrypt(u.mfa_secret.encode()).decode() == seed
    login = {"email": "a@test.local", "password": "test-pass"}
    assert c.post(BASE + "/auth/login", json=login).json()["details"]["code"] == "MFA_REQUIRED"
    assert c.post(BASE + "/auth/login", json={**login, "code": code}).status_code == 401
    current += 1
    assert c.post(BASE + "/auth/login", json={**login, "code": otp(seed, current)}).status_code == 200
    assert c.post(BASE + "/auth/login", json={**login, "code": otp(seed, current)}).status_code == 401
    current += 1
    # An existing valid cookie must not overwrite the uncommitted consumed TOTP.
    assert c.post(BASE + "/auth/login", json={**login, "code": otp(seed, current)}).status_code == 200
    assert c.post(BASE + "/auth/login", json={**login, "code": otp(seed, current)}).status_code == 401
    current += 1
    result = post(c, "/auth/password/change",
                  {"password": "test-pass", "new_password": "changed-password-2026", "code": otp(seed, current)},
                  c.cookies["fp_csrf"])
    assert result.status_code == 200, result.text
    assert c.get(BASE + "/auth/me").status_code == 401


def test_totp_rfc_vector():
    # RFC 6238 SHA1 59s -> 94287082, six-digit truncation 287082.
    assert otp("GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", 1) == "287082"


def test_password_reset_single_use_and_disable(env):
    c, Session, _ = env
    user_id = uid(Session, "a@test.local")
    with TestClient(app) as old:
        signin(old, "a@test.local")
        admin_csrf = signin(c, "admin@test.local")
        result = post(c, "/auth/password/reset/" + user_id, {"password": "test-pass"}, admin_csrf)
        assert result.status_code == 200
        token = result.json()["token"]
        with Session() as db:
            row = db.scalar(select(PasswordReset))
            assert row.token_hash == token_hash("reset", token)
        payload = {"token": token, "new_password": "reset-password-2026"}
        assert c.post(BASE + "/auth/password/reset", json=payload).status_code == 200
        assert c.post(BASE + "/auth/password/reset", json=payload).status_code == 400
        assert old.get(BASE + "/auth/me").status_code == 401
        assert old.post(BASE + "/auth/login", json={"email": "a@test.local", "password": payload["new_password"]}).status_code == 200
        data = {"active": False, "password": "test-pass"}
        assert patch(c, "/admin/users/" + user_id + "/access", data).status_code == 200
        assert old.get(BASE + "/auth/me").status_code == 401
        assert patch(c, "/admin/users/" + user_id + "/access", {**data, "active": True}).status_code == 200
        assert old.get(BASE + "/auth/me").status_code == 401
    with Session() as db:
        events = db.scalars(select(SecurityAudit)).all()
        assert all(token not in str(x.data) and "test-pass" not in str(x.data) for x in events)


def test_account_throttle_cannot_be_bypassed_by_different_forwarded_ip(env):
    c, _, _ = env
    for n in range(5):
        assert c.post(BASE+"/auth/login", json={"email": "A@test.local", "password": "no"},
                      headers={"X-Forwarded-For": "10.0.0."+str(n)}).status_code == 401
    assert c.post(BASE+"/auth/login", json={"email": "a@test.local", "password": "test-pass"}).status_code == 429


def test_manager_scope_and_cross_resource_isolation(env):
    c, Session, ids = env
    a = create_ticket(c, ids, signin(c, "a@test.local")).json()
    b = create_ticket(c, ids, signin(c, "b@test.local"), "b").json()
    with Session() as db:
        db.add_all([
            Attachment(ticket_id=b["id"], uploader_id=uid(Session, "b@test.local"),
                       storage_key="hidden", thumb_key="hidden-thumb", checksum="1"*64,
                       mime="image/jpeg", size=1),
            Act(ticket_id=b["id"], version=1, status="pending", content={"hidden": True}),
            Event(ticket_id=b["id"], event_key="scope-test", type="sla_reaction_breached", data={}),
        ])
        db.commit()
        hidden_attachment = db.scalar(select(Attachment.id))
        hidden_act = db.scalar(select(Act.id))
        org_id = db.get(User, uid(Session, "admin@test.local")).org_id
        manager = User(name="Manager", email="manager@test.local", org_id=org_id,
                       role="manager", password_hash=db.get(User, uid(Session, "a@test.local")).password_hash)
        db.add(manager)
        db.commit()
        manager_id = manager.id
    signin(c, "manager@test.local")
    assert c.get(BASE+"/tickets").json() == []
    assert c.get(BASE+"/sites").json() == []
    signin(c, "admin@test.local")
    assert patch(c, "/admin/sites/"+ids["a_site"]+"/department", {"department": "Service A"}).status_code == 200
    scope = {"active": True, "mode": "restricted", "permissions": "read", "areas": ["north"],
             "departments": ["Service A"], "password": "test-pass"}
    assert patch(c, "/admin/users/"+manager_id+"/access", scope).status_code == 200
    csrf = signin(c, "manager@test.local")
    assert {x["id"] for x in c.get(BASE+"/tickets").json()} == {a["id"]}
    for p in ("/tickets/search", "/tickets/seek"):
        assert {x["id"] for x in c.get(BASE+p).json()["items"]} == {a["id"]}
    assert c.get(BASE+"/board/summary").json()["total"] == 1
    assert c.get(BASE+"/reports/overview").json()["total"] == 1
    assert c.get(BASE+"/reports/sites").json()["total_sites"] == 1
    assert c.get(BASE+"/sla/violations").json() == []
    assert c.get(BASE+"/acts").json() == []
    for path in (f"/tickets/{b['id']}", f"/tickets/{b['id']}/timeline",
                 f"/tickets/{b['id']}/attachments", f"/tickets/{b['id']}/worklogs",
                 f"/tickets/{b['id']}/checklist", f"/reports/tickets/{b['id']}/reconcile",
                 f"/assets?site_id={ids['b_site']}", f"/acts/{hidden_act}",
                 f"/attachments/{hidden_attachment}", f"/attachments/{hidden_attachment}?thumb=true",
                 f"/engineers/suggestions?ticket_id={b['id']}"):
        assert c.get(BASE+path).status_code == 404, path
    for path in ("/notifications", "/operations/incidents", "/reports/operations", "/admin/users"):
        assert c.get(BASE+path).status_code == 403, path
    assert post(c, "/tickets/"+a["id"]+"/triage", {"version": 1}, csrf).status_code == 403
    # Customer B must also be unable to read all variants of customer A data.
    signin(c, "a@test.local")
    for path in (f"/attachments/{hidden_attachment}", f"/attachments/{hidden_attachment}?thumb=true", f"/acts/{hidden_act}"):
        response = c.get(BASE+path)
        assert response.status_code == 404
        missing = c.get(BASE+path.replace(hidden_attachment, "f"*32).replace(hidden_act, "f"*32))
        assert response.json()["message"] == missing.json()["message"]


def test_provision_account_and_admin_protection(env):
    c, Session, _ = env
    csrf = signin(c, "admin@test.local")
    org_id = c.get(BASE+"/admin/organizations").json()[0]["id"]
    data = {"email": "new@test.local", "name": "New User", "role": "manager",
            "org_id": org_id, "password": "test-pass"}
    assert post(c, "/admin/users", {**data, "role": "admin"}, csrf).status_code == 422
    result = post(c, "/admin/users", data, csrf)
    assert result.status_code == 201, result.text
    assert patch(c, "/admin/users/"+uid(Session, "admin@test.local")+"/access",
                 {"active": False, "password": "test-pass"}).status_code == 403
    assert c.post(BASE+"/auth/password/reset", json={"token": result.json()["token"],
                 "new_password": "new-password-2026"}).status_code == 200
    assert c.post(BASE+"/auth/login", json={"email": data["email"], "password": "new-password-2026"}).status_code == 200
    assert c.get(BASE+"/tickets").json() == []
