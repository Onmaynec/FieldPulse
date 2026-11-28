#!/usr/bin/env bash
# Run only on a disposable Docker host. Own isolated Compose projects and volumes.
set -Eeuo pipefail
cd "$(dirname "$0")/.."
prefix="fp-recovery-${GITHUB_RUN_ID:-$$}-${GITHUB_RUN_ATTEMPT:-1}"
src="$prefix-src"
broken="$prefix-broken"
dst="$prefix-dst"
out="$PWD/recovery-artifacts"
scratch=$(mktemp -d)
archive="$scratch/backup.zip"
mkdir -p "$out"
# No archive is uploaded: it contains customer data. Only synthetic report JSON.
cleanup() {
  for name in "$src" "$broken" "$dst"; do
    docker compose -p "$name" down -v --remove-orphans || true
  done
  rm -rf "$scratch"
}
trap cleanup EXIT
wait_api() {
  for i in {1..60}; do
    if curl -fsS http://localhost:8000/health/ready >/dev/null; then return; fi
    sleep 2
  done
  return 1
}
docker compose -p "$src" up -d --build
wait_api
docker compose -p "$src" run --rm -T seed
docker compose -p "$src" exec -T api python scripts/smoke.py
docker compose -p "$src" exec -T api python -m scripts.recovery_concurrency
python -m scripts.failure_drill --project "$src" --report "$out/failures.json"
# Take a snapshot during activity. The workload is a short synthetic test, not AT-11.
docker compose -p "$src" exec -T api python scripts/load_profile.py --tickets 10 --photos-per-ticket 2 --duration-seconds 10 --realistic-photos --allow-writes > "$out/concurrent-writes.json" &
load_pid=$!
docker compose -p "$src" exec -T api python -m app.backup create /tmp/recovery.zip > "$out/backup.json"
wait "$load_pid"
docker cp "$(docker compose -p "$src" ps -q api):/tmp/recovery.zip" "$archive"
chmod 644 "$archive"
# Check independent failure and safe refusal of a repeat into a partial target.
docker compose -p "$broken" up -d postgres minio
docker compose -p "$broken" run --build --rm -T migrate
docker compose -p "$broken" run --build --rm -T --no-deps -v "$archive:/tmp/recovery.zip:ro" api \
  python -m scripts.restore_fault /tmp/recovery.zip > "$out/interrupted.json"
docker compose -p "$src" stop api worker monitor
# No service writers in the clean destination. PostgreSQL and S3 volumes are separate.
docker compose -p "$dst" up -d postgres minio
docker compose -p "$dst" run --build --rm -T migrate
docker compose -p "$dst" run --build --rm -T --no-deps -v "$archive:/tmp/recovery.zip:ro" api \
  python -m app.backup restore /tmp/recovery.zip --confirm-empty > "$out/restore.json"
docker compose -p "$dst" run --build --rm -T --no-deps -v "$archive:/tmp/recovery.zip:ro" api \
  python -m app.backup verify-restored /tmp/recovery.zip > "$out/verification.json"
# Start only API after verification, and re-check role boundaries on restored media.
docker compose -p "$dst" up -d api
wait_api
docker compose -p "$dst" exec -T api python -m scripts.restore_roles > "$out/roles.json"
