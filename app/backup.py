"""Checked PostgreSQL snapshot + immutable, referenced S3 media."""
import argparse
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from contextlib import contextmanager

from sqlalchemy import func, select, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from .db import DATABASE_URL, Base, engine, SessionLocal
from .media import BUCKET, client, bucket_ready
from .models import Attachment

FORMAT = "fieldpulse-backup-1"  # Legacy read compatibility.
FORMAT_V2 = "fieldpulse-backup-2"
MAX_MEMBER = 16 * 1024**3
MAX_MANIFEST = 64 * 1024**2
RESTORE_MARKER = "_fieldpulse/restore-incomplete.json"


def digest(blob):
    return hashlib.sha256(blob).hexdigest()


def copy_hash(src, dest=None):
    hasher = hashlib.sha256()
    size = 0
    for chunk in iter(lambda: src.read(1024 * 1024), b""):
        size += len(chunk)
        if size > MAX_MEMBER:
            raise ValueError("Backup member exceeds safety limit")
        hasher.update(chunk)
        if dest is not None:
            dest.write(chunk)
    return {"sha256": hasher.hexdigest(), "bytes": size}


def checksum_file(path):
    with open(path, "rb") as stream:
        return copy_hash(stream)


def checksum_archive_entry(archive, name):
    with archive.open(name) as src:
        return copy_hash(src)


def pg_command(program, filename, snapshot=None):
    url = make_url(DATABASE_URL)
    if url.get_backend_name() != "postgresql":
        raise RuntimeError("Backup/restore requires PostgreSQL")
    cmd = [program, "--host", url.host or "localhost",
           "--port", str(url.port or 5432), "--username", url.username or "fieldpulse",
           "--dbname", url.database]
    env = {**os.environ, "PGPASSWORD": url.password or ""}
    if program == "pg_dump":
        cmd += ["--format=custom", "--no-owner", "--no-acl", "--file", str(filename)]
        if snapshot:
            cmd += ["--snapshot", snapshot]
    else:
        cmd += ["--clean", "--if-exists", "--no-owner", "--no-acl",
                "--single-transaction", "--exit-on-error", str(filename)]
    return cmd, env


def run_pg(program, filename, snapshot=None):
    cmd, env = pg_command(program, filename, snapshot)
    subprocess.run(cmd, env=env, check=True, capture_output=True,
                   timeout=int(os.getenv("BACKUP_PG_TIMEOUT_SECONDS", "1800")))


def inventory(db):
    counts = {table.name: db.scalar(select(func.count()).select_from(table))
              for table in Base.metadata.sorted_tables}
    revision = db.execute(text("SELECT version_num FROM alembic_version")).scalar_one()
    media = {}
    for key, thumb, checksum, size in db.execute(select(
        Attachment.storage_key, Attachment.thumb_key, Attachment.checksum, Attachment.size)):
        for name, expected in ((key, {"sha256": checksum, "bytes": size}), (thumb, None)):
            if name in media or not name.startswith("tickets/") or ".." in name.split("/") or "\\" in name:
                raise ValueError("Invalid or duplicate attachment key")
            media[name] = expected
    return counts, revision, media


@contextmanager
def snapshot_inventory():
    """The exact same MVCC snapshot is used by pg_dump and attachment inventory."""
    if engine.dialect.name != "postgresql":
        raise RuntimeError("Backup requires PostgreSQL")
    with engine.connect().execution_options(isolation_level="REPEATABLE READ") as conn:
        with conn.begin():
            conn.execute(text("SET TRANSACTION READ ONLY"))
            exported = conn.execute(text("SELECT pg_export_snapshot()")).scalar_one()
            with Session(bind=conn) as db:
                yield exported, inventory(db)


def storage_hash(s3, key, dest=None):
    stream = s3.get_object(Bucket=BUCKET, Key=key)["Body"]
    try:
        return copy_hash(stream, dest)
    finally:
        stream.close()


def store_archive(out):
    clock = time.monotonic()
    target = Path(out).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise FileExistsError("Refusing to overwrite existing backup: " + str(target))
    s3 = client()
    bucket_ready(s3)
    # Do not accept a source marked as an incomplete restore.
    if any(item["Key"] == RESTORE_MARKER for item in
           s3.list_objects_v2(Bucket=BUCKET, Prefix=RESTORE_MARKER).get("Contents", [])):
        raise RuntimeError("Source contains an incomplete restore marker")
    with tempfile.TemporaryDirectory() as tmp:
        pg = Path(tmp) / "database.dump"
        with snapshot_inventory() as (snapshot, (counts, revision, media)):
            created_at = datetime.now(timezone.utc).isoformat()
            run_pg("pg_dump", pg, snapshot)
        names = {}
        staging = target.with_name(target.name + ".partial")
        # Never overwrite another process's partial archive.
        fd = os.open(staging, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        try:
            with zipfile.ZipFile(staging, "w", compression=zipfile.ZIP_STORED,
                                 allowZip64=True) as z:
                z.write(pg, "postgres/database.dump")
                names["postgres/database.dump"] = checksum_file(pg)
                # Objects are immutable in the application; only snapshot references
                # are included, not orphan/in-flight uploads.
                for key, expected in sorted(media.items()):
                    path = "s3/" + key
                    with z.open(path, "w", force_zip64=True) as dest:
                        actual = storage_hash(s3, key, dest)
                    if expected is not None and actual != expected:
                        raise ValueError("Attachment checksum/size disagrees with PostgreSQL: " + key)
                    names[path] = actual
                manifest = {"format": FORMAT_V2, "created_at": created_at, "bucket": BUCKET,
                            "schema_revision": revision, "table_counts": counts, "members": names}
                z.writestr("manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
            verify_archive(staging)
            with staging.open("rb") as stream:
                os.fsync(stream.fileno())
            # Hard link publishes atomically without overwriting an existing archive.
            os.link(staging, target)
            staging.unlink()
        except BaseException:
            staging.unlink(missing_ok=True)
            raise
    return {"path": str(target), "members": len(names), "s3_objects": len(names)-1,
            "schema_revision": revision, "table_counts": counts,
            "elapsed_seconds": round(time.monotonic()-clock, 3)}


def verify_archive(path):
    with zipfile.ZipFile(path, "r") as archive:
        entries = archive.infolist()
        entry_names = [item.filename for item in entries]
        if len(entry_names) != len(set(entry_names)):
            raise ValueError("Archive contains repeated filenames")
        if "manifest.json" not in entry_names:
            raise ValueError("Backup manifest is missing")
        if archive.getinfo("manifest.json").file_size > MAX_MANIFEST:
            raise ValueError("Manifest exceeds safety limit")
        manifest = json.loads(archive.read("manifest.json"))
        if manifest.get("format") not in (FORMAT, FORMAT_V2):
            raise ValueError("Unsupported backup format")
        members = manifest.get("members")
        if not isinstance(members, dict) or "postgres/database.dump" not in members:
            raise ValueError("Invalid backup manifest")
        if set(entry_names) != set(members) | {"manifest.json"}:
            raise ValueError("Archive and manifest list different entries")
        if manifest["format"] == FORMAT_V2:
            counts = manifest.get("table_counts")
            if (not isinstance(counts, dict) or not counts or
                not isinstance(manifest.get("schema_revision"), str) or
                any(type(v) is not int or v < 0 for v in counts.values())):
                raise ValueError("Invalid database inventory")
        for item in entries:
            if item.filename == "manifest.json":
                continue
            if (item.file_size > MAX_MEMBER or item.filename.startswith("/")
                or "\\" in item.filename or ".." in item.filename.split("/")):
                raise ValueError("Unsafe backup entry")
            if item.filename != "postgres/database.dump" and not item.filename.startswith("s3/tickets/"):
                raise ValueError("Unexpected backup entry")
            expected = members[item.filename]
            observed = checksum_archive_entry(archive, item.filename)
            if not isinstance(expected, dict) or expected != observed:
                raise ValueError("Checksum mismatch: " + item.filename)
        return {"valid": True, "members": len(members), "s3_objects": len(members) - 1,
                "manifest": manifest}


def verify_restored(path):
    report = verify_archive(path)
    manifest = report["manifest"]
    s3 = client()
    with SessionLocal() as db:
        counts, revision, media = inventory(db)
    if manifest["format"] == FORMAT_V2:
        if counts != manifest["table_counts"] or revision != manifest["schema_revision"]:
            raise ValueError("Restored database inventory differs from archive")
        if set(media) != {name[3:] for name in manifest["members"] if name.startswith("s3/")}:
            raise ValueError("Restored attachment inventory differs from archive")
    for key, expected in media.items():
        if "s3/" + key not in manifest["members"]:
            raise ValueError("Restored database references missing archive member: " + key)
        archived = manifest["members"]["s3/" + key]
        if expected is not None and expected != archived:
            raise ValueError("Restored attachment metadata differs from archive: " + key)
    for name, expected in manifest["members"].items():
        if name.startswith("s3/") and storage_hash(s3, name[3:]) != expected:
            raise ValueError("Restored S3 checksum mismatch: " + name)
    listed = set()
    for part in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET):
        listed.update(item["Key"] for item in part.get("Contents", []))
    if listed - {RESTORE_MARKER} != {name[3:] for name in manifest["members"] if name.startswith("s3/")}:
        raise ValueError("Unexpected objects in restored bucket")
    return {"valid": True, "table_counts": counts, "schema_revision": revision,
            "s3_objects": report["s3_objects"], "legacy_archive": manifest["format"] == FORMAT}


def restore_archive(path):
    clock = time.monotonic()
    report = verify_archive(path)
    if report["manifest"]["bucket"] != BUCKET:
        raise ValueError("Backup bucket does not match target S3_BUCKET")
    if engine.dialect.name != "postgresql":
        raise RuntimeError("Restore requires PostgreSQL")
    # Serialize restore attempts, including the preflight, in this target.
    with engine.connect() as lock:
        lock.execute(text("SELECT pg_advisory_lock(861527031)"))
        try:
            with SessionLocal() as db:
                counts, target_revision, _ = inventory(db)
                if report["manifest"]["format"] == FORMAT_V2 and target_revision != report["manifest"]["schema_revision"]:
                    raise RuntimeError("Restore target schema revision must match the archive")
                if any(counts.values()):
                    raise RuntimeError("Restore only to an EMPTY migrated database (all application tables)")
            s3 = client()
            bucket_ready(s3)
            if s3.list_objects_v2(Bucket=BUCKET, MaxKeys=1).get("KeyCount", 0):
                raise RuntimeError("Restore only to an EMPTY object-storage bucket; discard failed isolated target")
            # The persistent marker also covers abrupt termination, not just Python exceptions.
            s3.put_object(Bucket=BUCKET, Key=RESTORE_MARKER, Body=json.dumps(
                {"state": "incomplete", "started_at": datetime.now(timezone.utc).isoformat()}).encode())
            try:
                with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(path) as archive:
                    dest = Path(tmp) / "database.dump"
                    with archive.open("postgres/database.dump") as src, dest.open("wb") as out:
                        shutil.copyfileobj(src, out, length=1024 * 1024)
                    # Media first. Failure here leaves the database empty. Never expose
                    # the target until the marker has been removed after verification.
                    for filename, expected in report["manifest"]["members"].items():
                        if filename.startswith("s3/"):
                            key = filename[3:]
                            with archive.open(filename) as obj:
                                s3.upload_fileobj(obj, BUCKET, key, ExtraArgs={"ContentType": "image/jpeg"})
                            if storage_hash(s3, key) != expected:
                                raise ValueError("Copy verification failed: " + key)
                    run_pg("pg_restore", dest)
                result = verify_restored(path)
                # A snapshot may contain a session or reset token that was
                # revoked afterwards. Never resurrect those capabilities.
                with SessionLocal() as db:
                    from .models import AuthSession, PasswordReset, User, now
                    from sqlalchemy import update
                    stamp = now()
                    db.execute(update(AuthSession).where(AuthSession.revoked_at.is_(None)).values(revoked_at=stamp))
                    db.execute(update(PasswordReset).where(PasswordReset.used_at.is_(None)).values(used_at=stamp))
                    db.execute(update(User).values(mfa_pending=None, mfa_pending_until=None))
                    db.commit()
                result["authentication_capabilities_revoked"] = True
                s3.delete_object(Bucket=BUCKET, Key=RESTORE_MARKER)
                return {**result, "elapsed_seconds": round(time.monotonic()-clock, 3)}
            except BaseException:
                # Intentionally leave the marker and partial target for diagnosis.
                # No automatic destructive cleanup or retry into a nonempty target.
                raise
        finally:
            lock.execute(text("SELECT pg_advisory_unlock(861527031)"))


def main():
    parser = argparse.ArgumentParser(description="FieldPulse backup and verification")
    parser.add_argument("action", choices=("create", "verify", "restore", "verify-restored"))
    parser.add_argument("archive", type=Path)
    parser.add_argument("--confirm-empty", action="store_true")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    started = time.monotonic()
    try:
        if args.action == "create":
            report = store_archive(args.archive)
        elif args.action == "verify":
            result = verify_archive(args.archive)
            report = {k: v for k, v in result.items() if k != "manifest"}
        elif args.action == "verify-restored":
            report = verify_restored(args.archive)
        else:
            if not args.confirm_empty:
                parser.error("restore requires --confirm-empty and a stopped API/worker/monitor")
            report = restore_archive(args.archive)
    except Exception as error:
        report = {"valid": False, "action": args.action, "error_type": type(error).__name__,
                  "elapsed_seconds": round(time.monotonic()-started, 3)}
        if args.report:
            args.report.write_text(json.dumps(report, indent=2), encoding="utf8")
        raise
    if args.report:
        args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
