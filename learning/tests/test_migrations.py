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
import uuid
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


PASSED = {
    **FIXTURE,
    "event_id": "6f1d1c2e-9a51-4c1b-8f7e-2b8c3d4e5f60",
    "run_id": "0b6f7c1d-3e2a-4f5b-9c8d-7e6f5a4b3c21",
    "context_id": "passed-context",
    "failed_stage": None,
    "evaluation": {
        "status": "passed",
        "metrics": [{"name": "tool_contract", "score": 1.0, "status": "PASSED"}],
    },
}


def test_ingest_records_agentevals_pass_with_score_evidence(cur):
    assert ingest(cur, PASSED) is True
    cur.execute("SELECT verdict, verifier, evidence_uri FROM agent_learning.feedback")
    assert cur.fetchall() == [
        ("passed", "agentevals", "sha256:" + PASSED["artifacts"]["score_sha256"])
    ]


def test_ingest_rejects_pass_without_score(cur):
    event = {**PASSED, "artifacts": {**PASSED["artifacts"], "score_sha256": None}}
    with pytest.raises(psycopg.errors.CheckViolation):
        ingest(cur, event)


def run_event(passed: bool = True, **overrides) -> dict:
    """A distinct event: fresh event, run and context IDs, scored pass or assert fail."""
    base = PASSED if passed else FIXTURE
    return {
        **base,
        "event_id": str(uuid.uuid4()),
        "run_id": str(uuid.uuid4()),
        "context_id": str(uuid.uuid4()),
        **overrides,
    }


def test_ingest_records_experiment_trial(cur):
    exp = str(uuid.uuid4())
    ingest(cur, run_event(experiment={"id": exp, "arm": "candidate", "trial": 2}))
    ingest(cur, run_event())
    cur.execute(
        "SELECT experiment_id::text, experiment_arm, trial FROM agent_learning.executions"
        " ORDER BY experiment_id NULLS LAST"
    )
    assert cur.fetchall() == [(exp, "candidate", 2), (None, None, None)]


def test_scored_executions_exclude_harness_failures(cur):
    ingest(cur, run_event(passed=True))
    ingest(cur, run_event(passed=False))
    ingest(cur, run_event(passed=False, failed_stage="invoke", evaluation={"status": "missing", "metrics": []}))
    cur.execute("SELECT passed FROM agent_learning.scored_executions ORDER BY passed")
    assert cur.fetchall() == [(False,), (True,)]


def test_revision_pass_rates_weight_cases_equally(cur):
    for case, results in {"a": [True, True], "b": [True, False]}.items():
        for ok in results:
            ingest(cur, run_event(passed=ok, eval_case=case))
    cur.execute(
        "SELECT cases, trials, min_trials_per_case, pass_at_1, pass_hat_k"
        " FROM agent_learning.revision_pass_rates"
    )
    assert cur.fetchall() == [(2, 4, 2, 0.75, 0.5)]


BASELINE_REV = {"kind": "source_git", "value": "a" * 40, "dirty": False}
CANDIDATE_REV = {"kind": "source_git", "value": "b" * 40, "dirty": False}


def run_arm(cur, exp: str, arm: str, passes_per_case: dict[str, int], trials: int, **overrides):
    revision = BASELINE_REV if arm == "baseline" else CANDIDATE_REV
    for case, passes in passes_per_case.items():
        for trial in range(1, trials + 1):
            ingest(
                cur,
                run_event(
                    passed=trial <= passes,
                    eval_case=case,
                    agent_revision=revision,
                    experiment={"id": exp, "arm": arm, "trial": trial},
                    **overrides,
                ),
            )


def verdict(cur, exp: str) -> str:
    cur.execute("SELECT verdict FROM agent_learning.experiment_comparison WHERE experiment_id = %s", (exp,))
    return cur.fetchone()[0]


def test_experiment_improved_when_intervals_separate(cur):
    exp = str(uuid.uuid4())
    run_arm(cur, exp, "baseline", {"a": 1, "b": 1}, trials=5)
    run_arm(cur, exp, "candidate", {"a": 5, "b": 5}, trials=5)
    assert verdict(cur, exp) == "improved"
    cur.execute(
        "SELECT baseline_pass_at_1, candidate_pass_at_1, pass_hat_k_delta"
        " FROM agent_learning.experiment_comparison"
    )
    assert cur.fetchone() == (0.2, 1.0, 1.0)


def test_experiment_inconclusive_when_intervals_overlap(cur):
    exp = str(uuid.uuid4())
    run_arm(cur, exp, "baseline", {"a": 3, "b": 3}, trials=5)
    run_arm(cur, exp, "candidate", {"a": 4, "b": 4}, trials=5)
    assert verdict(cur, exp) == "inconclusive"


def test_experiment_regressed(cur):
    exp = str(uuid.uuid4())
    run_arm(cur, exp, "baseline", {"a": 5, "b": 5}, trials=5)
    run_arm(cur, exp, "candidate", {"a": 0, "b": 1}, trials=5)
    assert verdict(cur, exp) == "regressed"


def test_experiment_invalid_when_eval_set_differs(cur):
    exp = str(uuid.uuid4())
    run_arm(cur, exp, "baseline", {"a": 0, "b": 0}, trials=5)
    run_arm(cur, exp, "candidate", {"a": 5, "b": 5}, trials=5, eval_set_sha256="f" * 64)
    assert verdict(cur, exp) == "invalid"


def test_experiment_invalid_with_dirty_revision(cur):
    exp = str(uuid.uuid4())
    run_arm(cur, exp, "baseline", {"a": 0, "b": 0}, trials=5)
    run_arm(cur, exp, "candidate", {"a": 5, "b": 5}, trials=5)
    cur.execute("UPDATE agent_learning.executions SET agent_revision_dirty = true WHERE experiment_arm = 'candidate'")
    assert verdict(cur, exp) == "invalid"


def test_experiment_needs_three_trials_per_case(cur):
    exp = str(uuid.uuid4())
    run_arm(cur, exp, "baseline", {"a": 0, "b": 0}, trials=2)
    run_arm(cur, exp, "candidate", {"a": 2, "b": 2}, trials=2)
    assert verdict(cur, exp) == "insufficient_trials"


def test_experiment_counts_harness_failures_outside_pass_rate(cur):
    exp = str(uuid.uuid4())
    run_arm(cur, exp, "baseline", {"a": 0}, trials=3)
    ingest(
        cur,
        run_event(
            passed=False,
            eval_case="a",
            agent_revision=BASELINE_REV,
            failed_stage="export",
            evaluation={"status": "missing", "metrics": []},
            experiment={"id": exp, "arm": "baseline", "trial": 4},
        ),
    )
    cur.execute("SELECT trials, harness_failures FROM agent_learning.experiment_arms")
    assert cur.fetchall() == [(3, 1)]


def test_reader_role_reads_reports_only(cur):
    cur.execute("DROP ROLE IF EXISTS agent_learning_reader")
    cur.execute("CREATE ROLE agent_learning_reader")
    # 0004 grants only when the role exists, so re-apply every migration now that it does.
    cur.execute("DROP SCHEMA agent_learning CASCADE")
    cur.execute("DROP EXTENSION IF EXISTS pgcrypto")
    for migration in sorted((ROOT / "learning/migrations").glob("*.sql")):
        cur.execute(migration.read_text())
    ingest(cur, run_event())
    cur.execute("SET ROLE agent_learning_reader")
    try:
        cur.execute("SELECT count(*) FROM agent_learning.revision_pass_rates")
        assert cur.fetchone()[0] == 1
        cur.execute("SELECT count(*) FROM agent_learning.experiment_comparison")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            cur.execute("SELECT secret FROM agent_learning.webhook_keys")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            cur.execute("SELECT payload FROM agent_learning.ingested_events")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            ingest(cur, run_event())
    finally:
        cur.execute("RESET ROLE")
        cur.execute("DROP OWNED BY agent_learning_reader")
        cur.execute("DROP ROLE agent_learning_reader")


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
