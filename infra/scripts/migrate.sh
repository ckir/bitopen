#!/usr/bin/env bash
set -euo pipefail

# Idempotent TimescaleDB/PostgreSQL migration runner.
# Tracks applied migrations in the `schema_migrations` table.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../.." && pwd)"
MIGRATIONS_DIR="${MIGRATIONS_DIR:-${REPO_ROOT}/db/migrations}"
DATABASE_URL="${DATABASE_URL:-}"

if [[ -z "${DATABASE_URL}" ]]; then
  PGHOST="${PGHOST:-localhost}"
  PGPORT="${PGPORT:-5432}"
  PGDATABASE="${PGDATABASE:-crypto_risk}"
  PGUSER="${PGUSER:-postgres}"
  PSQL_CONN=(-h "${PGHOST}" -p "${PGPORT}" -U "${PGUSER}" -d "${PGDATABASE}")
else
  PSQL_CONN=("${DATABASE_URL}")
fi

if [[ ! -d "${MIGRATIONS_DIR}" ]]; then
  echo "Migrations directory not found: ${MIGRATIONS_DIR}" >&2
  exit 1
fi

psql_exec() {
  psql "${PSQL_CONN[@]}" -v ON_ERROR_STOP=1 -X -q "$@"
}

# Ensure schema_migrations tracking table exists
psql_exec <<'SQL'
CREATE TABLE IF NOT EXISTS schema_migrations (
  version    TEXT PRIMARY KEY,
  applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
SQL

shopt -s nullglob
migration_files=("${MIGRATIONS_DIR}"/*.sql)
shopt -u nullglob

if [[ ${#migration_files[@]} -eq 0 ]]; then
  echo "No migration files found in ${MIGRATIONS_DIR}"
  exit 0
fi

# Sort lexicographically
IFS=$'\n' sorted_files=($(sort <<<"${migration_files[*]}"))
unset IFS

for file in "${sorted_files[@]}"; do
  version="$(basename "${file}")"
  already_applied="$(psql_exec -t -A -c "SELECT 1 FROM schema_migrations WHERE version = '${version}' LIMIT 1;")"

  if [[ "${already_applied}" == "1" ]]; then
    echo "Skipping already applied migration: ${version}"
    continue
  fi

  echo "Applying migration: ${version}"
  psql_exec -f "${file}"
  psql_exec -c "INSERT INTO schema_migrations (version) VALUES ('${version}') ON CONFLICT (version) DO NOTHING;"
done

echo "All migrations up to date."
