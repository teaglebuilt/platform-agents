#!/usr/bin/env bash

set -euo pipefail
# Score a trace on the agentevals server (POST /api/evaluate), so the run and its
# metrics land in agentevals' run history, and write score.json beside the trace
# in the same shape as `agentevals run --output json`.
#
# Usage:
#   ROOT_DIR=<repo> EVALS_DIR=agents/<suite>/evals AGENTEVALS_URL=http://... \
#   [EVAL_NAMESPACE=ai] [EVALKIT_SERVER_PATH=/opt/evalkit] \
#     score-server.sh <trace.otlp.json>
#
# Code evaluators must live under packages/evalkit/src/evalkit/evaluators; their
# paths are rewritten to the server mount published by publish-evaluators.sh.
# The published ConfigMap's hash must match this checkout, or scoring refuses.

TRACE="${1:?trace file required}"
ROOT_DIR="${ROOT_DIR:?ROOT_DIR required}"
EVALS_DIR="${EVALS_DIR:?EVALS_DIR required}"
AGENTEVALS_URL="${AGENTEVALS_URL:?AGENTEVALS_URL required}"
EVAL_NAMESPACE="${EVAL_NAMESPACE:-ai}"
SERVER_PATH="${EVALKIT_SERVER_PATH:-/opt/evalkit}"
here="$(cd "$(dirname "$0")" && pwd)"

trace="$(cd "$(dirname "$TRACE")" && pwd)/$(basename "$TRACE")"
run_dir="$(dirname "$trace")"
score_out="${run_dir}/score.json"
eval_set="${EVALS_DIR}/eval_set.json"
# invoke snapshots the eval set it ran with; score against that one.
[[ -f "${run_dir}/eval_set.json" ]] && eval_set="${run_dir}/eval_set.json"

evaluators_dir="${ROOT_DIR}/packages/evalkit/src/evalkit/evaluators"
sdk_dir="$(uv run --project "$ROOT_DIR" --frozen python -c \
  'import agentevals_evaluator_sdk, os; print(os.path.dirname(agentevals_evaluator_sdk.__file__))')"
local_hash="$(python3 "${here}/evaluators-hash.py" "$evaluators_dir" "$sdk_dir")"
published_hash="$(kubectl get configmap agentevals-evalkit-evaluators -n "$EVAL_NAMESPACE" \
  -o jsonpath='{.metadata.annotations.evals\.teaglebuilt\.dev/evaluators-sha256}' 2>/dev/null || true)"
if [[ "$published_hash" != "$local_hash" ]]; then
  echo "server evaluators (${published_hash:-none}) differ from this checkout (${local_hash})." >&2
  echo "Run: task evals:publish-evaluators" >&2
  exit 1
fi

config="$(EVALUATORS_DIR="$evaluators_dir" SERVER_PATH="$SERVER_PATH" \
  uv run --project "$ROOT_DIR" --frozen python - "${EVALS_DIR}/eval_config.yaml" <<'PY'
import json, os, pathlib, sys, yaml

config_path = pathlib.Path(sys.argv[1]).resolve()
local = pathlib.Path(os.environ["EVALUATORS_DIR"]).resolve()
server = pathlib.PurePosixPath(os.environ["SERVER_PATH"]) / "evalkit" / "evaluators"
data = yaml.safe_load(config_path.read_text())
for ev in data.get("evaluators", []):
    if ev.get("type") != "code":
        continue
    path = (config_path.parent / ev["path"]).resolve()
    if path.parent != local:
        sys.exit(f"evaluator {ev['name']}: {path} is not in {local}; the server cannot run it")
    ev["path"] = str(server / path.name)
print(json.dumps(data))
PY
)"

response="$(curl -sS --fail-with-body --max-time 300 \
  -F "trace_files=@${trace};type=application/json" \
  -F "eval_set_file=@${eval_set};filename=eval_set.json;type=application/json" \
  -F "config=${config}" \
  "${AGENTEVALS_URL%/}/api/evaluate")" || {
  echo "agentevals /api/evaluate failed:" >&2
  printf '%s\n' "$response" >&2
  exit 1
}

# Same shape as `agentevals run --output json`, plus the server's run_id.
jq '.data | {
  run_id: .runId,
  errors: (.errors // []),
  traces: [(.traceResults // [])[] | {
    trace_id: .traceId,
    num_invocations: .numInvocations,
    conversion_warnings: (.conversionWarnings // []),
    metrics: [(.metricResults // [])[] | {
      metric_name: .metricName,
      score: .score,
      eval_status: .evalStatus,
      per_invocation_scores: (.perInvocationScores // []),
      duration_ms: .durationMs,
      error: .error
    } + (if .details then {details: .details} else {} end)]
  }]
}' <<<"$response" | tee "$score_out"

run_id="$(jq -r '.run_id // empty' "$score_out")"
echo "Score: ${score_out}"
if [[ -n "$run_id" ]]; then echo "agentevals run_id: ${run_id}"; fi
