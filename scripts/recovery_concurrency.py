"""Два реальных HTTP-сеанса на PostgreSQL: назначение, отмена, UUID и конфликт версий."""
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from scripts.smoke import Browser


def setup():
    client, staff = Browser(), Browser()
    client.login("client-a@fieldpulse.local")
    staff.login("dispatcher@fieldpulse.local")
    site = client.request("GET", "/sites")[0]
    asset = client.request("GET", "/assets?site_id="+site["id"])[0]
    def ticket():
        return client.request("POST", "/tickets", {
            "site_id": site["id"], "asset_id": asset["id"], "priority": "P2",
            "kind": "recovery", "description": "Recovery concurrency test"
        }, headers={"Idempotency-Key": uuid.uuid4().hex}, expected=201)
    t = ticket()
    choice = min((e for e in staff.request("GET", "/engineers/suggestions?ticket_id="+t["id"]) if e["eligible"]), key=lambda e: e["load"])
    return client, staff, t, choice, ticket


def race_call(browser, path, payload):
    try:
        browser.request("POST", path, payload)
        return 200
    except AssertionError as err:
        return err.args[0][2]


def work(staff, ticket, choice, engineer):
    path = "/tickets/"+ticket["id"]
    assigned = staff.request("POST", path+"/assign", {"version":ticket["version"],"engineer_id":choice["id"]})
    return engineer.request("POST", path+"/accept", {"version":assigned["version"]})


def action(ticket, key=None, photos=None):
    return {"uuid": key or str(uuid.uuid4()), "ticket_id": ticket["id"],
            "base_version": ticket["version"], "client_at": datetime.now(timezone.utc).isoformat(),
            "summary": "Recovery test", "photos": photos or []}


def main():
    _, staff, ticket, choice, create = setup()
    other = Browser()
    other.login("dispatcher@fieldpulse.local")
    path = "/tickets/"+ticket["id"]
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(race_call, staff, path+"/assign", {"version":ticket["version"],"engineer_id":choice["id"]}),
                pool.submit(race_call, other, path+"/cancel", {"version":ticket["version"]})]
        assert sorted(j.result() for j in jobs) == [200,409]
    current = staff.request("GET", path)
    assert current["version"] == ticket["version"]+1 and current["status"] in ("assigned","cancelled")
    engineer, device = Browser(), Browser()
    email = "engineer%d@fieldpulse.local" % int(choice["name"].split()[-1])
    engineer.login(email)
    device.login(email)
    # Use distinct tickets to exercise UUID uniqueness beyond a row lock.
    t1, t2 = work(staff, create(), choice, engineer), work(staff, create(), choice, engineer)
    key = str(uuid.uuid4())
    a, b = action(t1,key), action(t2,key)
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(x.request,"POST","/mobile/sync",{"actions":[payload]})
                for x,payload in ((engineer,a),(device,b))]
        result = [j.result()["results"][0] for j in jobs]
        assert sorted(r["status"] for r in result) == ["applied","conflict"], result
    assert sum(len(engineer.request("GET","/tickets/"+t["id"]+"/worklogs")) for t in (t1,t2)) == 1
    # Separate device submits stale version, not the authorized chain.
    t = work(staff, create(), choice, engineer)
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [pool.submit(x.request,"POST","/mobile/sync",{"actions":[action(t)]}) for x in (engineer,device)]
        result = [j.result()["results"][0] for j in jobs]
        assert sorted(r["status"] for r in result) == ["applied","conflict"], result
    print("OK: concurrent assign/cancel, cross-ticket UUID, independent devices")


if __name__ == "__main__":
    main()
