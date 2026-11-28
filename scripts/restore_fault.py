"""Inject an interrupted S3 transfer into a disposable restore target."""
import json
import sys
from pathlib import Path
from app import backup


class BrokenStorage:
    def __init__(self, wrapped):
        self.wrapped = wrapped
        self.attempts = 0

    def __getattr__(self, key):
        return getattr(self.wrapped, key)

    def upload_fileobj(self, *args, **kwargs):
        self.attempts += 1
        if self.attempts == 2:
            raise InterruptedError("Injected transfer failure")
        return self.wrapped.upload_fileobj(*args, **kwargs)


def main():
    path = Path(sys.argv[1])
    real = backup.client()
    fake = BrokenStorage(real)
    backup.client = lambda: fake
    try:
        backup.restore_archive(path)
    except InterruptedError:
        pass
    else:
        raise AssertionError("Fault must abort restoration")
    assert fake.attempts == 2
    real.head_object(Bucket=backup.BUCKET, Key=backup.RESTORE_MARKER)
    with backup.SessionLocal() as db:
        counts, _, _ = backup.inventory(db)
        assert not any(counts.values()), counts
    backup.client = lambda: real
    try:
        backup.restore_archive(path)
    except RuntimeError as exc:
        assert "EMPTY object-storage" in str(exc)
    else:
        raise AssertionError("Retry into failed target must be refused")
    print(json.dumps({"fault": "interrupted S3 transfer", "database_empty": True,
                      "marker_exists": True, "retry_refused": True}))


if __name__ == "__main__":
    main()
