"""Tests for database migrations and migration runner."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
MIGRATIONS_DIR = REPO_ROOT / "db" / "migrations"
MIGRATE_SCRIPT = REPO_ROOT / "infra" / "scripts" / "migrate.sh"


def test_migration_files_exist_and_ordered() -> None:
    files = sorted(p.name for p in MIGRATIONS_DIR.glob("*.sql"))
    assert files == [
        "0001_init.sql",
        "0002_signals_metadata_posteriors.sql",
        "0003_alert_rules_backtest_jobs.sql",
    ]


def test_no_grant_all_in_migrations() -> None:
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        sql = path.read_text(encoding="utf-8")
        assert not re.search(r"\bGRANT\s+ALL\b", sql, re.IGNORECASE), (
            f"Found forbidden GRANT ALL in {path.name}"
        )


def test_0001_init_hypertables_composite_pks() -> None:
    sql = (MIGRATIONS_DIR / "0001_init.sql").read_text(encoding="utf-8")
    assert "PRIMARY KEY (event_id, published_at)" in sql
    assert "PRIMARY KEY (signal_id, timestamp)" in sql
    assert "PRIMARY KEY (symbol, exchange, timestamp)" in sql
    assert "create_hypertable" in sql


def test_0002_signals_metadata_and_posteriors() -> None:
    sql = (MIGRATIONS_DIR / "0002_signals_metadata_posteriors.sql").read_text(
        encoding="utf-8"
    )
    assert "ALTER TABLE signals ADD COLUMN IF NOT EXISTS metadata JSONB DEFAULT '{}'" in sql
    assert "CREATE TABLE IF NOT EXISTS curve_posteriors" in sql


def test_0003_alert_rules_backtest_jobs_and_roles() -> None:
    sql = (MIGRATIONS_DIR / "0003_alert_rules_backtest_jobs.sql").read_text(
        encoding="utf-8"
    )
    assert "CREATE TABLE IF NOT EXISTS alert_rules" in sql
    assert "ADD COLUMN IF NOT EXISTS job_id UUID UNIQUE" in sql
    assert "ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'SUCCEEDED'" in sql
    assert "ADD COLUMN IF NOT EXISTS created_by TEXT" in sql
    assert "crypto_risk_app" in sql
    assert "crypto_risk_research" in sql
    assert "default_transaction_read_only = on" in sql


def test_migrate_script_is_executable_and_tracks_schema_migrations() -> None:
    assert MIGRATE_SCRIPT.exists()
    assert os.access(MIGRATE_SCRIPT, os.X_OK)
    content = MIGRATE_SCRIPT.read_text(encoding="utf-8")
    assert "schema_migrations" in content
    assert "ON_ERROR_STOP=1" in content


@pytest.mark.integration
def test_migrations_idempotent_and_research_role_readonly() -> None:
    """Run migrate.sh twice against DATABASE_URL and verify crypto_risk_research cannot INSERT."""
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        pytest.skip("DATABASE_URL not set; skipping live TimescaleDB integration test")

    # Run twice to verify idempotency
    for _ in range(2):
        res = subprocess.run(
            [str(MIGRATE_SCRIPT)],
            env={**os.environ, "DATABASE_URL": database_url},
            capture_output=True,
            text=True,
            check=False,
        )
        assert res.returncode == 0, f"migrate.sh failed: {res.stderr}"

    # Verify crypto_risk_research cannot INSERT INTO signals
    insert_attempt = subprocess.run(
        [
            "psql",
            database_url,
            "-v",
            "ON_ERROR_STOP=1",
            "-c",
            (
                "BEGIN; SET LOCAL ROLE crypto_risk_research; "
                "INSERT INTO signals (timestamp, curve, break_prob_1y, break_prob_5y, confidence, model_version) "
                "VALUES (NOW(), 'secp256k1', 0.01, 0.05, 0.9, 'v1'); COMMIT;"
            ),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert insert_attempt.returncode != 0, "crypto_risk_research should not be able to INSERT INTO signals"
