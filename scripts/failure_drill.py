"""Fault injection against the disposable recovery Compose project only."""
import argparse
import json
import subprocess
import time
from pathlib import Path
from scripts.probe import probe, check_url, check_compose
from scripts.smoke import Browser, jpeg_data, ROOT
from scripts.recovery_concurrency import setup, work, action


def wait_for(check, label, seconds=150):
    end = time.monotonic()+seconds
    while time.monotonic() < end:
        try:
            if check():
                return
        except Exception:
            pass
        time.sleep(2)
    raise AssertionError("Timeout: "+label)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", required=True)
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    if not args.project.startswith("fp-recovery-"):
        parser.error("Only disposable recovery project names are allowed")
    command = ["docker","compose","-p",args.project]
    report = {}
    def compose(*params):
        subprocess.run(command+list(params),check=True,timeout=120)
    def measure(name):
        report[name]=probe(ROOT, True, args.project)
        args.report.write_text(json.dumps(report,indent=2),encoding="utf8")
        return report[name]["checks"]
    def ready(path="/health/ready"):
        return check_url(ROOT,path)["ok"]

    _, staff, ticket, choice, _ = setup()
    engineer = Browser()
    engineer.login("engineer%d@fieldpulse.local" % int(choice["name"].split()[-1]))
    t = work(staff,ticket,choice,engineer)
    pending = action(t, photos=[{"name":"before.jpg","data":jpeg_data()},
                              {"name":"after.jpg","data":jpeg_data()}])
    payload = {"actions":[pending]}
    path = "/tickets/"+t["id"]
    compose("stop","minio")
    try:
        checks=measure("s3_stopped")
        assert not checks["s3_via_api"]["ok"] and checks["postgres_via_api"]["ok"]
        engineer.request("POST","/mobile/sync",payload,expected=503)
        assert engineer.request("GET",path+"/worklogs")==[]
        assert engineer.request("GET",path+"/attachments")==[]
    finally:
        compose("start","minio")
    wait_for(lambda:ready("/health/storage"),"S3 recovery")
    assert engineer.request("POST","/mobile/sync",payload)["results"][0]["status"]=="applied"
    assert engineer.request("POST","/mobile/sync",payload)["results"][0]["status"]=="duplicate"
    assert len(engineer.request("GET",path+"/worklogs"))==1
    assert len(engineer.request("GET",path+"/attachments"))==2
    report["s3_retry"]={"applied_once":True,"attachments":2}

    compose("stop","api")
    try:
        assert not measure("api_stopped")["api"]["ok"]
    finally:
        compose("start","api")
    wait_for(ready,"API recovery")
    compose("stop","postgres")
    try:
        checks=measure("postgres_stopped")
        assert checks["api"]["ok"] and not checks["postgres_via_api"]["ok"]
    finally:
        compose("start","postgres")
    wait_for(ready,"database recovery")
    wait_for(lambda:staff.request("GET","/reports/worker-health")["state"]=="healthy","worker recovered after database")
    wait_for(lambda:not staff.request("GET","/operations/incidents?active_only=true"),"previous incident cleared")
    compose("stop","worker")
    try:
        assert not measure("worker_stopped")["host_worker"]["ok"]
        wait_for(lambda:bool(staff.request("GET","/operations/incidents?active_only=true")),"watchdog noticed worker")
        incident=staff.request("GET","/operations/incidents?active_only=true")[0]
        ack=staff.request("POST","/operations/incidents/"+incident["id"]+"/ack",{})
        assert ack["acknowledged"] and not ack["recovered_at"]
    finally:
        compose("start","worker")
    wait_for(lambda:any(x["id"]==incident["id"] and x["recovered_at"] for x in
                        staff.request("GET","/operations/incidents")),"watchdog recovery")
    report["worker_incident"]={"opened":True,"acknowledged":True,"recovered":True}
    compose("stop","monitor")
    try:
        assert not measure("monitor_stopped")["host_monitor"]["ok"]
    finally:
        compose("start","monitor")
    wait_for(lambda:check_compose(args.project)["monitor"]["ok"],"monitor restarted")
    wait_for(lambda:probe(ROOT,True,args.project)["ok"],"all probes recovered")
    measure("recovered")
    print("Fault drill completed")


if __name__ == "__main__":
    main()
