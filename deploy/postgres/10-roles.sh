#!/usr/bin/env bash
# Runs only during initialization of a fresh PostgreSQL data volume.
set -euo pipefail
export FP_OWNER_PASSWORD="$(cat /run/secrets/db_owner_password)"
export FP_RUNTIME_PASSWORD="$(cat /run/secrets/db_runtime_password)"
export FP_BACKUP_PASSWORD="$(cat /run/secrets/db_backup_password)"
for secret in "$FP_OWNER_PASSWORD" "$FP_RUNTIME_PASSWORD" "$FP_BACKUP_PASSWORD"; do
  test "${#secret}" -ge 24 || { echo 'Database role password must have at least 24 characters' >&2; exit 1; }
done
test "$FP_OWNER_PASSWORD" != "$FP_RUNTIME_PASSWORD"
test "$FP_OWNER_PASSWORD" != "$FP_BACKUP_PASSWORD"
test "$FP_RUNTIME_PASSWORD" != "$FP_BACKUP_PASSWORD"
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv owner_password FP_OWNER_PASSWORD
\getenv runtime_password FP_RUNTIME_PASSWORD
\getenv backup_password FP_BACKUP_PASSWORD
CREATE ROLE fp_owner LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :'owner_password';
CREATE ROLE fp_runtime LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :'runtime_password';
CREATE ROLE fp_backup LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION PASSWORD :'backup_password';
ALTER DATABASE fieldpulse OWNER TO fp_owner;
REVOKE ALL ON DATABASE fieldpulse FROM PUBLIC;
GRANT CONNECT ON DATABASE fieldpulse TO fp_runtime, fp_backup;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO fp_runtime, fp_backup;
ALTER DEFAULT PRIVILEGES FOR ROLE fp_owner IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO fp_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE fp_owner IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO fp_runtime;
ALTER DEFAULT PRIVILEGES FOR ROLE fp_owner IN SCHEMA public GRANT SELECT ON TABLES TO fp_backup;
ALTER DEFAULT PRIVILEGES FOR ROLE fp_owner IN SCHEMA public GRANT SELECT ON SEQUENCES TO fp_backup;
SQL
unset FP_OWNER_PASSWORD FP_RUNTIME_PASSWORD FP_BACKUP_PASSWORD
