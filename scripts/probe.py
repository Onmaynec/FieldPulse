"""Независимая проверка со стороны отдельного хоста; не использует БД приложения."""
import argparse
import json
import subprocess
import time
from datetime import datetime, timezone
from urllib.request import urlopen


def check_url(base, path, opener=urlopen):
    started = time.monotonic()
    try:
        with opener(base.rstrip("/") + path, timeout=8) as response:
            data = json.loads(response.read(4096))
            ok = response.status == 200 and data.get("status") == "ok"
    except Exception:
        ok = False
    return {"ok": ok, "elapsed_ms": round((time.monotonic()-started)*1000)}


def check_compose(project=None, runner=subprocess.run):
    try:
        runner(["docker", "info", "--format", "{{.ServerVersion}}"], check=True,
               capture_output=True, timeout=10)
    except Exception:
        return {"docker": {"ok": False}}
    result = {"docker": {"ok": True}}
    try:
        command = ["docker", "compose"]
        if project:
            command += ["-p", project]
        out = runner(command+["ps", "-a", "--format", "json"], check=True,
                     capture_output=True, text=True, timeout=10).stdout.strip()
        records = json.loads(out) if out.startswith("[") else [json.loads(line) for line in out.splitlines()]
        by_service = {row["Service"]: row for row in records}
        for service in ("postgres", "minio", "api", "worker", "monitor"):
            row = by_service.get(service, {})
            result[service] = {"ok": row.get("State") == "running" and
                               row.get("Health", "") in ("", "healthy")}
    except Exception:
        result["compose"] = {"ok": False}
    return result


def probe(url, compose=False, project=None):
    checks = {name: check_url(url, path) for name, path in (
        ("api", "/health/live"), ("postgres_via_api", "/health/ready"), ("s3_via_api", "/health/storage"))}
    if compose:
        checks.update({"host_"+k: v for k, v in check_compose(project).items()})
    return {"at": datetime.now(timezone.utc).isoformat(), "checks": checks,
            "ok": all(v["ok"] for v in checks.values())}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", required=True)
    parser.add_argument("--compose", action="store_true", help="Проверять Docker на текущем хосте")
    parser.add_argument("--project")
    parser.add_argument("--watch", type=int, default=0, help="Интервал в секундах, 0 — разовая проверка")
    args = parser.parse_args()
    if args.watch and args.watch < 10:
        parser.error("Минимальный интервал 10 секунд")
    while True:
        result = probe(args.url, args.compose, args.project)
        print(json.dumps(result, ensure_ascii=False), flush=True)
        if not args.watch:
            raise SystemExit(0 if result["ok"] else 1)
        time.sleep(args.watch)


if __name__ == "__main__":
    main()
