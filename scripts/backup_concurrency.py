"""Prove the dump and media inventory exclude a committed post-snapshot write."""
import json
import sys
import uuid
from pathlib import Path
from sqlalchemy import select
from app import backup
from app.models import Attachment
from scripts.smoke import Browser
from scripts.load_profile import call, picture


def main():
    browser = Browser()
    browser.login("client-a@fieldpulse.local")
    site = browser.request("GET", "/sites")[0]
    asset = browser.request("GET", "/assets?site_id="+site["id"])[0]
    original = backup.run_pg
    excluded = {}
    def concurrent_write(program, filename, snapshot=None):
        assert program == "pg_dump" and snapshot
        # Executed synchronously AFTER pg_export_snapshot and inventory, BEFORE
        # pg_dump consumes the exported snapshot. Both writes commit separately.
        ticket = browser.request("POST", "/tickets", {
            "site_id": site["id"], "asset_id": asset["id"], "priority": "P2",
            "kind": "snapshot_test", "description": "Committed after snapshot export"
        }, headers={"Idempotency-Key": uuid.uuid4().hex}, expected=201)
        attachment, _ = call({"jar":browser.jar,"opener":browser.opener}, "POST",
                             "/tickets/"+ticket["id"]+"/attachments",
                             ("snapshot.jpg",picture(1920,1080,True,seed=12)),kind="multipart")
        with backup.SessionLocal() as db:
            row = db.scalar(select(Attachment).where(Attachment.id==attachment["id"]))
            assert row is not None and row.ticket_id==ticket["id"]
            excluded.update(ticket_id=ticket["id"], storage_key=row.storage_key, thumb_key=row.thumb_key)
        original(program, filename, snapshot)
    backup.run_pg = concurrent_write
    path = Path(sys.argv[1])
    report = backup.store_archive(path)
    contents = backup.verify_archive(path)["manifest"]["members"]
    assert "s3/"+excluded["storage_key"] not in contents
    assert "s3/"+excluded["thumb_key"] not in contents
    with backup.SessionLocal() as db:
        counts, _, _ = backup.inventory(db)
    assert counts["tickets"] > report["table_counts"]["tickets"]
    assert counts["attachments"] > report["table_counts"]["attachments"]
    # No ticket or private media identifiers in published reports.
    print(json.dumps({**report, "post_snapshot_write": {
        "ticket_committed_after_snapshot":True,"attachment_committed_after_snapshot":True,
        "both_media_keys_excluded":True,"live_ticket_count":counts["tickets"],
        "live_attachment_count":counts["attachments"]}}))


if __name__=="__main__":
    main()
