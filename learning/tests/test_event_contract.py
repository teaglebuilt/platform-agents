"""The agent.execution.completed contract and the harness that produces it."""

import copy
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator, FormatChecker

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((ROOT / "learning/contracts/event.schema.json").read_text())
FIXTURE = json.loads((Path(__file__).parent / "fixtures/event.failed-assert.json").read_text())
BUILD_EVENT = ROOT / ".taskfiles/learning/build-event.sh"

validator = Draft202012Validator(SCHEMA, format_checker=FormatChecker())


def errors(event: dict) -> list[str]:
    return [e.message for e in validator.iter_errors(event)]


def test_schema_is_valid():
    Draft202012Validator.check_schema(SCHEMA)


def test_fixture_is_valid():
    assert errors(FIXTURE) == []


def test_pass_requires_verifier_and_evidence():
    event = copy.deepcopy(FIXTURE)
    event["verification"] = {"status": "passed", "verifier": None, "evidence_uri": None}
    assert errors(event)

    event["verification"] = {
        "status": "passed",
        "verifier": "n8n-disposable-workflow-check",
        "evidence_uri": "s3://evals/runs/x/outcome.json",
    }
    assert errors(event) == []


@pytest.mark.parametrize(
    "path, value",
    [
        (("evaluation", "status"), "ok"),
        (("failed_stage",), "deploy"),
        (("task_state",), "TASK_STATE_WORKING"),
        (("agent_revision", "kind"), "branch"),
        (("eval_set_sha256",), "abc"),
        (("trace_id",), "not-a-trace-id"),
    ],
)
def test_rejects_out_of_contract_values(path, value):
    event = copy.deepcopy(FIXTURE)
    target = event
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    assert errors(event)


def test_experiment_is_optional_and_checked():
    event = copy.deepcopy(FIXTURE)
    event["experiment"] = None
    assert errors(event) == []

    event["experiment"] = {"id": "00000000-0000-4000-8000-0000000000e1", "arm": "candidate", "trial": 2}
    assert errors(event) == []

    for bad in ({**event["experiment"], "arm": "control"}, {**event["experiment"], "trial": 0}):
        event["experiment"] = bad
        assert errors(event)


def test_rejects_unknown_fields():
    event = copy.deepcopy(FIXTURE)
    event["self_reported_success"] = True
    assert errors(event)


@pytest.fixture
def partial_run(tmp_path: Path) -> Path:
    """A RUN_DIR where invoke failed before any A2A task came back."""
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    # invoke.sh snapshots the compiled eval set before calling the agent.
    (run_dir / "eval_set.json").write_text('{"eval_set_id": "x", "eval_cases": []}\n')
    (run_dir / "run.json").write_text(
        json.dumps(
            {
                "run_id": "00000000-0000-4000-8000-000000000003",
                "agent": "solutions-architect",
                "namespace": "ai",
                "eval_suite": "solutions-architect",
                "eval_case": "qdrant-architecture",
                "started_at": "2026-12-04T16:21:00Z",
            }
        )
    )
    return run_dir


@pytest.mark.skipif(not shutil.which("jq") or not shutil.which("uuidgen"), reason="needs jq and uuidgen")
def test_build_event_records_failed_invoke_as_missing_not_passed(partial_run: Path):
    subprocess.run(
        [str(BUILD_EVENT), str(partial_run)],
        env={
            **os.environ,
            "EVALS_DIR": str(ROOT / "agents/solutions-architect/evals"),
            "FAILED_STAGE": "invoke",
        },
        check=True,
        capture_output=True,
    )
    event = json.loads((partial_run / "event.json").read_text())

    assert errors(event) == []
    assert event["failed_stage"] == "invoke"
    assert event["evaluation"] == {"status": "missing", "metrics": []}
    assert event["verification"]["status"] == "unknown"
    assert event["context_id"] is None and event["trace_id"] is None


@pytest.mark.skipif(not shutil.which("jq") or not shutil.which("uuidgen"), reason="needs jq and uuidgen")
def test_build_event_carries_experiment_from_run_json(partial_run: Path):
    run = json.loads((partial_run / "run.json").read_text())
    run["experiment"] = {"id": "00000000-0000-4000-8000-0000000000e1", "arm": "baseline", "trial": 3}
    (partial_run / "run.json").write_text(json.dumps(run))
    subprocess.run(
        [str(BUILD_EVENT), str(partial_run)],
        env={**os.environ, "EVALS_DIR": str(ROOT / "agents/solutions-architect/evals")},
        check=True,
        capture_output=True,
    )
    event = json.loads((partial_run / "event.json").read_text())

    assert errors(event) == []
    assert event["experiment"] == run["experiment"]
