"""Re-check actual object and act access on restored seed data."""
import json
from urllib.error import HTTPError
from sqlalchemy import select
from app.db import SessionLocal
from app.models import Attachment, Act, Ticket, User
from scripts.smoke import Browser, ROOT


def media(browser, attachment_id, thumb=False):
    path = ROOT+"/api/v1/attachments/"+attachment_id+("?thumb=true" if thumb else "")
    try:
        with browser.opener.open(path, timeout=25) as response:
            return response.status, response.read()
    except HTTPError as error:
        return error.code, b""


def main():
    with SessionLocal() as db:
        org = db.scalar(select(User.org_id).where(User.email=="client-a@fieldpulse.local"))
        t, a, act = db.execute(select(Ticket, Attachment, Act).join(
            Attachment, Attachment.ticket_id==Ticket.id).join(Act, Act.ticket_id==Ticket.id)
            .where(Ticket.org_id==org).limit(1)).one()
        ids = t.id, a.id, act.id
        expected = a.checksum
        engineer_email = db.get(User,t.assignee_id).email
    a_client, b_client, engineer, staff = [Browser() for _ in range(4)]
    for browser, email in ((a_client,"client-a@fieldpulse.local"),(b_client,"client-b@fieldpulse.local"),
                           (engineer,engineer_email),(staff,"dispatcher@fieldpulse.local")):
        browser.login(email)
    ticket, attachment, act = ids
    from hashlib import sha256
    for browser in (a_client, engineer, staff):
        browser.request("GET", "/tickets/"+ticket)
        browser.request("GET", "/acts/"+act)
        status, data = media(browser,attachment)
        assert status == 200 and sha256(data).hexdigest()==expected
        status, thumb = media(browser, attachment, True)
        assert status == 200 and len(thumb)>0
    b_client.request("GET","/tickets/"+ticket,expected=404)
    b_client.request("GET","/acts/"+act,expected=404)
    assert media(b_client,attachment)[0]==404
    assert media(b_client,attachment,True)[0]==404
    print(json.dumps({"role_checks":True,"original_checksum":True,"thumbnail_read":True,"tenant_isolation":True}))


if __name__ == "__main__":
    main()
