"""Apply learning/migrations to a throwaway Postgres and exercise ingest_event.

Skipped unless LEARNING_TEST_DATABASE_URL points at a disposable database the
test may drop and recreate the agent_learning schema in. Never point it at a
shared database.
"""

import hashlib
import hmac
import http.server
import json
import os
import subprocess
import threading
import time
from pathlib import Path

import pytest

psycopg = pytest.importorskip("psycopg")
DSN = os.environ.get("LEARNING_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="LEARNING_TEST_DATABASE_URL not set")

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = json.loads((Path(__file__).parent / "fixtures/event.failed-assert.json").read_text())


@pytest.fixture
def cur():
    with psycopg.connect(DSN, autocommit=True) as conn, conn.cursor() as cur:
        cur.execute("DROP SCHEMA IF EXISTS agent_learning CASCADE")
        cur.execute("DROP EXTENSION IF EXISTS pgcrypto")
        for migration in sorted((ROOT / "learning/migrations").glob("*.sql")):
            cur.execute(migration.read_text())
        yield cur
        cur.execute("DROP SCHEMA IF EXISTS agent_learning CASCADE")


def ingest(cur, event: dict) -> bool:
    cur.execute("SELECT agent_learning.ingest_event(%s::jsonb)", (json.dumps(event),))
    return cur.fetchone()[0]


def test_ingest_is_idempotent(cur):
    assert ingest(cur, FIXTURE) is True
    assert ingest(cur, FIXTURE) is False
    cur.execute("SELECT count(*) FROM agent_learning.executions")
    assert cur.fetchone()[0] == 1


def test_ingest_records_agentevals_verdict_only(cur):
    ingest(cur, FIXTURE)
    cur.execute("SELECT source, verdict FROM agent_learning.feedback")
    assert cur.fetchall() == [("agentevals", "failed")]


def test_feedback_pass_requires_evidence(cur):
    ingest(cur, FIXTURE)
    with pytest.raises(psycopg.errors.CheckViolation):
        cur.execute(
            "INSERT INTO agent_learning.feedback"
            " (feedback_id, run_id, source, category, severity, verdict)"
            " VALUES (gen_random_uuid(), %s, 'human', 'outcome', 'low', 'passed')",
            (FIXTURE["run_id"],),
        )


def test_rejects_unknown_schema_version(cur):
    with pytest.raises(psycopg.errors.RaiseException):
        ingest(cur, {**FIXTURE, "schema_version": 2})


SECRET = "test-webhook-secret-0123456789abcdef"


def sign(body: str, ts: int, secret: str = SECRET) -> str:
    return "sha256=" + hmac.new(secret.encode(), f"{ts}.{body}".encode(), hashlib.sha256).hexdigest()


@pytest.fixture
def signed(cur):
    cur.execute("SELECT agent_learning.set_webhook_key('primary', %s)", (SECRET,))
    return cur


def ingest_signed(cur, body: str, ts: int, sig: str) -> str:
    cur.execute("SELECT agent_learning.ingest_signed(%s, %s, %s)", (body, str(ts), sig))
    return cur.fetchone()[0]


def test_signed_ingest_accepts_exact_bytes(signed):
    body = json.dumps(FIXTURE, separators=(",", ":"))
    ts = int(time.time())
    assert ingest_signed(signed, body, ts, sign(body, ts)) == "inserted"
    assert ingest_signed(signed, body, ts, sign(body, ts)) == "duplicate"


def test_signed_ingest_rejects_tampered_body(signed):
    body = json.dumps(FIXTURE, separators=(",", ":"))
    ts = int(time.time())
    tampered = body.replace('"failed"', '"passed"', 1)
    with pytest.raises(psycopg.errors.InvalidAuthorizationSpecification):
        ingest_signed(signed, tampered, ts, sign(body, ts))


def test_signed_ingest_rejects_stale_timestamp(signed):
    body = json.dumps(FIXTURE, separators=(",", ":"))
    ts = int(time.time()) - 3600
    with pytest.raises(psycopg.errors.InvalidParameterValue):
        ingest_signed(signed, body, ts, sign(body, ts))


def test_ingest_role_can_only_call_signed_path(cur):
    cur.execute("DROP ROLE IF EXISTS agent_learning_ingest")
    cur.execute("CREATE ROLE agent_learning_ingest")
    # The migration grants only when the role already exists; mirror that grant.
    cur.execute("GRANT USAGE ON SCHEMA agent_learning TO agent_learning_ingest")
    cur.execute(
        "GRANT EXECUTE ON FUNCTION agent_learning.ingest_signed(TEXT, TEXT, TEXT, INTEGER)"
        " TO agent_learning_ingest"
    )
    cur.execute("SELECT agent_learning.set_webhook_key('primary', %s)", (SECRET,))
    cur.execute("SET ROLE agent_learning_ingest")
    try:
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            cur.execute("SELECT secret FROM agent_learning.webhook_keys")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            ingest(cur, FIXTURE)
        body = json.dumps(FIXTURE, separators=(",", ":"))
        ts = int(time.time())
        assert ingest_signed(cur, body, ts, sign(body, ts)) == "inserted"
    finally:
        cur.execute("RESET ROLE")
        cur.execute("DROP OWNED BY agent_learning_ingest")
        cur.execute("DROP ROLE agent_learning_ingest")


def test_emitter_signature_verifies_in_postgres(signed, tmp_path):
    """emit-event.sh and ingest_signed agree on the signed bytes."""
    captured = {}

    class Capture(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            captured["body"] = self.rfile.read(int(self.headers["Content-Length"])).decode()
            captured["headers"] = dict(self.headers)
            self.send_response(200)
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Capture)
    threading.Thread(target=server.handle_request, daemon=True).start()
    (tmp_path / "event.json").write_text(json.dumps(FIXTURE, indent=2))
    subprocess.run(
        [str(ROOT / ".taskfiles/learning/emit-event.sh"), str(tmp_path)],
        env={
            **os.environ,
            "LEARNING_WEBHOOK_URL": f"http://127.0.0.1:{server.server_port}/",
            "LEARNING_WEBHOOK_SECRET": SECRET,
        },
        check=True,
        capture_output=True,
    )
    server.server_close()

    headers = {k.lower(): v for k, v in captured["headers"].items()}
    assert headers["x-learning-event-id"] == FIXTURE["event_id"]
    result = ingest_signed(
        signed, captured["body"], int(headers["x-learning-timestamp"]), headers["x-learning-signature"]
    )
    assert result == "inserted"


def test_migrate_up_is_idempotent(cur, monkeypatch, capsys):
    import importlib.util

    spec = importlib.util.spec_from_file_location("migrate", ROOT / "learning/migrate.py")
    migrate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migrate)
    cur.execute("DROP SCHEMA IF EXISTS agent_learning CASCADE")
    monkeypatch.setenv("DATABASE_URL", DSN)

    migrate.up()
    migrate.up()
    out = capsys.readouterr().out
    assert out.count("applying 0001_agent_learning.sql") == 1
    cur.execute("SELECT count(*) FROM agent_learning.schema_migrations")
    assert cur.fetchone()[0] == len(list((ROOT / "learning/migrations").glob("*.sql")))
