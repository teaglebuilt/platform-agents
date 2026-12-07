"""resend-events.sh: only unrecorded runs are resent, as-is, and rejects are left alone."""

import http.server
import json
import os
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
RESEND = ROOT / ".taskfiles/learning/resend-events.sh"
FIXTURE = Path(__file__).parent / "fixtures/event.failed-assert.json"

pytestmark = pytest.mark.skipif(
    not all(shutil.which(t) for t in ("jq", "curl", "openssl")),
    reason="needs jq, curl and openssl",
)


@pytest.fixture
def webhook():
    """Capture webhook stub: answers like workflow A and records event ids."""
    received: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.rfile.read(int(self.headers["Content-Length"]))
            received.append(self.headers["X-Learning-Event-Id"])
            body = json.dumps({"result": "inserted"}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/webhook", received
    server.shutdown()


def make_run(runs: Path, name: str, response: dict | None) -> str:
    run = runs / name
    run.mkdir()
    event = json.loads(FIXTURE.read_text())
    event["event_id"] = f"00000000-0000-4000-8000-{len(list(runs.iterdir())):012d}"
    (run / "event.json").write_text(json.dumps(event))
    if response is not None:
        (run / "emit-response.txt").write_text(json.dumps(response))
    return event["event_id"]


def resend(runs: Path, url: str, *args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "LEARNING_WEBHOOK_URL": url, "LEARNING_WEBHOOK_SECRET": "x" * 32}
    return subprocess.run(
        [str(RESEND), str(runs), *args], env=env, capture_output=True, text=True, check=False
    )


def test_resends_only_unrecorded_runs(tmp_path, webhook):
    url, received = webhook
    make_run(tmp_path, "recorded", {"result": "inserted"})
    make_run(tmp_path, "duplicate", {"result": "duplicate"})
    never_sent = make_run(tmp_path, "never-sent", None)
    not_found = make_run(tmp_path, "not-found", {"code": 404, "message": "not registered"})
    make_run(tmp_path, "rejected", {"error": "rejected", "event_id": "x"})

    result = resend(tmp_path, url)

    assert result.returncode == 0, result.stderr
    assert sorted(received) == sorted([never_sent, not_found])
    assert "recorded=2 resent=2 failed=0 rejected=1" in result.stdout
    assert "REJECTED rejected" in result.stderr
    for name in ("never-sent", "not-found"):
        assert json.loads((tmp_path / name / "emit-response.txt").read_text()) == {
            "result": "inserted"
        }


def test_dry_run_sends_nothing(tmp_path, webhook):
    url, received = webhook
    make_run(tmp_path, "never-sent", None)

    result = resend(tmp_path, url, "--dry-run")

    assert result.returncode == 0, result.stderr
    assert received == []
    assert "PENDING  never-sent" in result.stdout


def test_unreachable_webhook_fails(tmp_path):
    make_run(tmp_path, "never-sent", None)

    result = resend(tmp_path, "http://127.0.0.1:9/webhook")

    assert result.returncode != 0
    assert "failed=1" in result.stdout
