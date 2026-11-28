import asyncio
import io
import json
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import select, func

from app import backup, backup_scheduler, body_limit
from app.models import Worklog, Ticket
from conftest import create_ticket, post, signin
from scripts.probe import check_compose
from scripts.load_profile import picture


def assigned(env):
    client, Session, ids = env
    token = signin(client, "a@test.local")
    ticket = create_ticket(client, ids, token).json()
    token = signin(client, "dispatcher@test.local")
    ticket = post(client, "/tickets/"+ticket["id"]+"/assign", {
        "version": ticket["version"], "engineer_id": ids["engineer"]}, token).json()
    token = signin(client, "engineer@test.local")
    ticket = post(client, "/tickets/"+ticket["id"]+"/accept", {"version": ticket["version"]}, token).json()
    return token, ticket


def action(ticket, previous=None):
    result = {"uuid": str(uuid.uuid4()), "ticket_id": ticket["id"], "base_version": ticket["version"],
              "client_at": datetime.now(timezone.utc).isoformat(), "summary": "Recovery test"}
    if previous:
        result["previous_uuid"] = previous["uuid"]
    return result


def send(client, token, *actions):
    response = post(client, "/mobile/sync", {"actions": actions}, token)
    assert response.status_code == 200, response.text
    return response.json()["results"]


def test_explicit_chain_across_batches_and_lost_response(env):
    client, Session, _ = env
    token, ticket = assigned(env)
    first = action(ticket)
    second = action(ticket, first)
    third = action(ticket, second)
    assert send(client, token, first)[0]["status"] == "applied"
    # Simulate lost HTTP response: resending is safe and yields the committed version.
    assert send(client, token, first)[0]["status"] == "duplicate"
    assert send(client, token, second)[0]["status"] == "applied"
    assert send(client, token, second, third)[1]["status"] == "applied"
    with Session() as db:
        assert db.scalar(select(func.count(Worklog.id))) == 3
        assert db.get(Ticket, ticket["id"]).version == ticket["version"]+3


def test_chain_does_not_bypass_external_edit(env):
    client, Session, _ = env
    token, ticket = assigned(env)
    first = action(ticket)
    assert send(client, token, first)[0]["status"] == "applied"
    with Session() as db:
        t = db.get(Ticket, ticket["id"])
        t.version += 1
        db.commit()
    assert send(client, token, action(ticket, first))[0]["status"] == "conflict"


def test_unknown_predecessor_does_not_apply_even_with_current_version(env):
    client, _, _ = env
    token, ticket = assigned(env)
    assert send(client, token, action(ticket, {"uuid": str(uuid.uuid4())}))[0]["status"] == "conflict"


def test_partial_batch_retry_legacy_chain(env):
    client, _, _ = env
    token, ticket = assigned(env)
    first, second = action(ticket), action(ticket)
    assert send(client, token, first)[0]["status"] == "applied"
    assert [r["status"] for r in send(client, token, first, second)] == ["duplicate", "applied"]


def test_body_limit_content_length_and_actual_stream(env, monkeypatch):
    client, _, _ = env
    monkeypatch.setattr(body_limit, "SYNC_LIMIT", 50)
    result = client.post("/api/v1/mobile/sync", content=b"x"*51)
    assert result.status_code == 413
    assert result.json()["code"] == "BODY_TOO_LARGE"
    # Simulate a chunked request without trusting Content-Length.
    async def exercise():
        invoked = False
        async def app(scope, receive, send):
            nonlocal invoked
            invoked = True
        limiter = body_limit.BodyLimit(app)
        messages = iter([{"type":"http.request","body":b"x"*25,"more_body":True},
                         {"type":"http.request","body":b"y"*26,"more_body":False}])
        sent = []
        async def recv():
            return next(messages)
        async def emitter(event):
            sent.append(event)
        await limiter({"type":"http","path":"/api/v1/mobile/sync","method":"POST","headers":[]}, recv, emitter)
        assert not invoked and sent[0]["status"] == 413
    asyncio.run(exercise())


def test_disconnected_body_never_reaches_api():
    async def exercise():
        invoked = False
        async def app(scope, receive, send):
            nonlocal invoked
            invoked = True
        async def recv():
            return {"type":"http.disconnect"}
        async def emit(event):
            raise AssertionError("Disconnected client")
        await body_limit.BodyLimit(app)({"type":"http","path":"/api/v1/mobile/sync","method":"POST","headers":[]}, recv, emit)
        assert not invoked
    asyncio.run(exercise())


def write_archive(path, body=b"test", v2=True):
    files = {"postgres/database.dump": b"dump", "s3/tickets/test/image.jpg": body}
    manifest = {"format": backup.FORMAT_V2 if v2 else backup.FORMAT, "bucket": "fieldpulse",
                "schema_revision": "0006_sync_chain", "table_counts": {"tickets": 1},
                "members": {name: {"bytes":len(data), "sha256":backup.digest(data)} for name,data in files.items()}}
    with zipfile.ZipFile(path, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
        z.writestr("manifest.json", json.dumps(manifest))


def test_rotation_only_verified_owned_archives(tmp_path):
    older = tmp_path/"fieldpulse-20260101T000000000000Z.zip"
    newer = tmp_path/"fieldpulse-20260102T000000000000Z.zip"
    corrupt = tmp_path/"fieldpulse-20260103T000000000000Z.zip"
    manual = tmp_path/"manual.zip"
    for path in (older, newer, manual):
        write_archive(path)
    corrupt.write_bytes(b"corrupt")
    assert backup_scheduler.rotate(tmp_path, 1) == 1
    assert not older.exists()
    assert all(p.exists() for p in (newer, manual, corrupt))


def test_failed_backup_does_not_rotate(tmp_path, monkeypatch):
    older = tmp_path/"fieldpulse-20260101T000000000000Z.zip"
    write_archive(older)
    def fail(path):
        raise RuntimeError("S3 down")
    monkeypatch.setattr(backup_scheduler, "store_archive", fail)
    with pytest.raises(RuntimeError):
        backup_scheduler.cycle(tmp_path, 1)
    assert older.exists()


def test_archive_checksum_mismatch(tmp_path):
    path = tmp_path/"archive.zip"
    write_archive(path)
    assert backup.verify_archive(path)["valid"]
    with zipfile.ZipFile(path) as archive:
        manifest = archive.read("manifest.json")
        dump = archive.read("postgres/database.dump")
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("manifest.json", manifest)
        archive.writestr("postgres/database.dump", dump)
        archive.writestr("s3/tickets/test/image.jpg", b"corrupt")
    with pytest.raises(ValueError, match="Checksum mismatch"):
        backup.verify_archive(path)


def test_snapshot_command(monkeypatch, tmp_path):
    monkeypatch.setattr(backup, "DATABASE_URL", "postgresql://user:password@localhost/db")
    cmd, env = backup.pg_command("pg_dump", tmp_path/"dump", "000A-1")
    assert "--snapshot" in cmd and "000A-1" in cmd and "password" not in cmd
    cmd, _ = backup.pg_command("pg_restore", tmp_path/"dump")
    assert "--single-transaction" in cmd and "--exit-on-error" in cmd


def test_host_probe_handles_docker_outage():
    def fail(*args, **kwargs):
        raise TimeoutError
    assert check_compose(runner=fail) == {"docker":{"ok":False}}


def test_realistic_profile_photo():
    content = picture(1920, 1080, True, seed=1)
    assert 500_000 < len(content) < 10*1024**2
