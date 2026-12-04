"""Apply learning/migrations in order and manage the webhook signing key.

    uv run python learning/migrate.py up          # DATABASE_URL: owner role
    uv run python learning/migrate.py status
    uv run python learning/migrate.py set-key     # + LEARNING_WEBHOOK_SECRET [LEARNING_WEBHOOK_KEY_ID]

Each file runs once; its sha256 is recorded, and an applied file that changed
afterwards is an error rather than a silent re-run.
"""

import hashlib
import os
import sys
from pathlib import Path

import psycopg

MIGRATIONS = Path(__file__).parent / "migrations"
LEDGER = """
CREATE SCHEMA IF NOT EXISTS agent_learning;
CREATE TABLE IF NOT EXISTS agent_learning.schema_migrations (
  name       TEXT PRIMARY KEY,
  sha256     TEXT NOT NULL,
  applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


def connect() -> psycopg.Connection:
    dsn = os.environ.get("DATABASE_URL")
    if not dsn:
        sys.exit("DATABASE_URL is required")
    return psycopg.connect(dsn, autocommit=True)


def migrations() -> list[tuple[str, str, str]]:
    out = []
    for path in sorted(MIGRATIONS.glob("*.sql")):
        sql = path.read_text()
        out.append((path.name, hashlib.sha256(sql.encode()).hexdigest(), sql))
    return out


def applied(conn: psycopg.Connection) -> dict[str, str]:
    conn.execute(LEDGER)
    return dict(conn.execute("SELECT name, sha256 FROM agent_learning.schema_migrations").fetchall())


def check_drift(done: dict[str, str]) -> None:
    for name, sha, _ in migrations():
        if name in done and done[name] != sha:
            sys.exit(f"{name} changed after it was applied; add a new migration instead")


def up() -> None:
    with connect() as conn:
        done = applied(conn)
        check_drift(done)
        for name, sha, sql in migrations():
            if name in done:
                continue
            print(f"applying {name}")
            conn.execute(sql)
            conn.execute(
                "INSERT INTO agent_learning.schema_migrations (name, sha256) VALUES (%s, %s)",
                (name, sha),
            )
        print("up to date")


def status() -> None:
    with connect() as conn:
        done = applied(conn)
        check_drift(done)
        for name, _, _ in migrations():
            print(f"{'applied' if name in done else 'pending'}  {name}")


def set_key() -> None:
    secret = os.environ.get("LEARNING_WEBHOOK_SECRET", "")
    if len(secret) < 32:
        sys.exit("LEARNING_WEBHOOK_SECRET must be at least 32 characters")
    key_id = os.environ.get("LEARNING_WEBHOOK_KEY_ID", "primary")
    with connect() as conn:
        conn.execute("SELECT agent_learning.set_webhook_key(%s, %s)", (key_id, secret))
    print(f"webhook key '{key_id}' set")


if __name__ == "__main__":
    commands = {"up": up, "status": status, "set-key": set_key}
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        sys.exit(f"usage: migrate.py {{{'|'.join(commands)}}}")
    commands[sys.argv[1]]()
