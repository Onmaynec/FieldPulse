"""Opt-in backup scheduler; rotate only after a verified successful archive."""
import argparse
import fcntl
import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from .backup import store_archive, verify_archive

PATTERN = re.compile(r"fieldpulse-[0-9]{8}T[0-9]{12}Z\.zip")


def rotate(directory, keep):
    if not 1 <= keep <= 365:
        raise ValueError("Retention must be 1..365")
    valid = []
    for path in sorted(directory.iterdir(), reverse=True):
        if path.is_symlink() or not path.is_file() or not PATTERN.fullmatch(path.name):
            continue
        try:
            verify_archive(path)
        except Exception:
            # Retain unverified archives for operator inspection.
            continue
        valid.append(path)
    for path in valid[keep:]:
        path.unlink()
    return len(valid[keep:])


def cycle(directory, keep):
    if not 1 <= keep <= 365:
        raise ValueError("Retention must be 1..365")
    directory.mkdir(parents=True, exist_ok=True)
    with (directory / ".scheduler.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"state": "busy"}
        name = datetime.now(timezone.utc).strftime("fieldpulse-%Y%m%dT%H%M%S%fZ.zip")
        report = store_archive(directory / name)
        verify_archive(directory / name)
        return {"state": "ok", **report, "rotated": rotate(directory, keep)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--directory", type=Path, default=Path(os.getenv("BACKUP_DIRECTORY", "/backups")))
    parser.add_argument("--keep", type=int, default=int(os.getenv("BACKUP_KEEP", "7")))
    parser.add_argument("--interval", type=int, default=int(os.getenv("BACKUP_INTERVAL_SECONDS", "86400")))
    args = parser.parse_args()
    if not 1 <= args.keep <= 365 or args.interval < 60:
        parser.error("Require keep 1..365 and interval >= 60 seconds")
    while True:
        try:
            print(json.dumps(cycle(args.directory, args.keep), ensure_ascii=False), flush=True)
        except Exception as error:
            print(json.dumps({"state": "error", "error_type": type(error).__name__}), flush=True)
            if args.once:
                raise
        if args.once:
            return
        time.sleep(args.interval)


if __name__ == "__main__":
    main()
