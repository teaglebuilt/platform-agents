#!/usr/bin/env bash

set -euo pipefail
# Build RUN_DIR/event.json (learning/contracts/event.schema.json) from an eval run.
#
# Usage:
#   EVALS_DIR=agents/<suite>/evals [FAILED_STAGE=invoke|export|score|assert] \
#     build-event.sh <RUN_DIR>
#
# Works on partial runs: whatever is missing is recorded as null / "missing" /
# "unknown", never as a pass. verification.status is always "unknown" here;
# only an independent verifier may change it.

RUN_DIR="${1:?RUN_DIR required}"
EVALS_DIR="${EVALS_DIR:?EVALS_DIR required}"
FAILED_STAGE="${FAILED_STAGE:-}"

run_json="${RUN_DIR}/run.json"
if [[ ! -f "$run_json" ]]; then
  echo "missing ${run_json}; was this RUN_DIR created by evals:invoke?" >&2
  exit 1
fi

read_or_empty() { [[ -f "$1" ]] && tr -d '[:space:]' <"$1" || true; }
sha_or_empty() { [[ -s "$1" ]] && shasum -a 256 "$1" | awk '{print $1}' || true; }

context_id="$(read_or_empty "${RUN_DIR}/session-id")"
task_id="$(read_or_empty "${RUN_DIR}/task-id")"
task_state="$(read_or_empty "${RUN_DIR}/task-state")"
# The run's own snapshot (invoke.sh), else the suite's current compiled set.
eval_set_sha256="$(sha_or_empty "${RUN_DIR}/eval_set.json")"
[[ -n "$eval_set_sha256" ]] || eval_set_sha256="$(sha_or_empty "${EVALS_DIR}/eval_set.json")"

repo_dir="$(git -C "$EVALS_DIR" rev-parse --show-toplevel)"
git_sha="$(git -C "$repo_dir" rev-parse HEAD)"
dirty=false
[[ -n "$(git -C "$repo_dir" status --porcelain -- . ':!.eval-runs' 2>/dev/null)" ]] && dirty=true
repository="$(git -C "$repo_dir" remote get-url origin 2>/dev/null \
  | sed -E 's#^(git@github\.com:|https://github\.com/)##; s#\.git$##')"
repository="${repository:-$(basename "$repo_dir")}"

trace="${RUN_DIR}/trace.otlp.json"
trace_id=''
model=''
if [[ -s "$trace" ]]; then
  # Earliest span of the matched conversation, else earliest span overall.
  trace_id="$(jq -r --arg ctx "$context_id" '
      [.resourceSpans[]?.scopeSpans[]?.spans[]?] as $spans
      | ([$spans[] | select(any(.attributes[]?; .key == "gen_ai.conversation.id"
            and (.value.stringValue // "") == $ctx))] | sort_by(.startTimeUnixNano | tonumber) | .[0].traceId)
        // ($spans | sort_by(.startTimeUnixNano | tonumber) | .[0].traceId)
        // empty
    ' "$trace" | tr '[:upper:]' '[:lower:]')"
  [[ "$trace_id" =~ ^[0-9a-f]{32}$ ]] || trace_id=''
  model="$(jq -r '
      [.resourceSpans[]?.scopeSpans[]?.spans[]?.attributes[]?
        | select(.key == "gen_ai.response.model" or .key == "gen_ai.request.model")
        | .value.stringValue // empty] | .[0] // empty
    ' "$trace")"
fi

score="${RUN_DIR}/score.json"
if [[ -s "$score" ]] && jq -e . "$score" >/dev/null 2>&1; then
  evaluation="$(jq -c '
      [.traces[]?.metrics[]? | {name: .metric_name, score: .score, status: (.eval_status // "UNKNOWN")}] as $m
      | {
          status: (
            if ((.errors // []) | length) > 0 or ($m | length) == 0 then "error"
            elif all($m[]; .status == "PASSED") then "passed"
            else "failed" end),
          metrics: $m
        }
    ' "$score")"
else
  evaluation='{"status":"missing","metrics":[]}'
fi

jq -n \
  --slurpfile run "$run_json" \
  --arg event_id "$(uuidgen | tr '[:upper:]' '[:lower:]')" \
  --arg now "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  --arg repository "$repository" \
  --arg git_sha "$git_sha" \
  --argjson dirty "$dirty" \
  --arg model "$model" \
  --arg eval_set_sha256 "$eval_set_sha256" \
  --arg task_id "$task_id" \
  --arg context_id "$context_id" \
  --arg trace_id "$trace_id" \
  --arg task_state "$task_state" \
  --arg failed_stage "$FAILED_STAGE" \
  --argjson evaluation "$evaluation" \
  --arg run_dir "$(cd "$RUN_DIR" && pwd)" \
  --arg trace_sha256 "$(sha_or_empty "$trace")" \
  --arg score_sha256 "$(sha_or_empty "$score")" \
  'def nul: if . == "" then null else . end;
   $run[0] as $r
   | {
       schema_version: 1,
       event_id: $event_id,
       event_type: "agent.execution.completed",
       occurred_at: $now,
       run_id: $r.run_id,
       agent: $r.agent,
       namespace: $r.namespace,
       repository: $repository,
       agent_revision: {kind: "source_git", value: $git_sha, dirty: $dirty},
       model: ($model | nul),
       eval_suite: $r.eval_suite,
       eval_case: $r.eval_case,
       eval_set_sha256: $eval_set_sha256,
       started_at: $r.started_at,
       finished_at: $now,
       task_id: ($task_id | nul),
       context_id: ($context_id | nul),
       trace_id: ($trace_id | nul),
       task_state: ($task_state | nul),
       failed_stage: ($failed_stage | nul),
       evaluation: $evaluation,
       verification: {status: "unknown", verifier: null, evidence_uri: null},
       experiment: ($r.experiment // null),
       artifacts: {
         run_dir: $run_dir,
         trace_sha256: ($trace_sha256 | nul),
         score_sha256: ($score_sha256 | nul)
       }
     }' >"${RUN_DIR}/event.json"

echo "Event: ${RUN_DIR}/event.json"
jq -c '{run_id, agent, eval_case, failed_stage, evaluation: .evaluation.status, verification: .verification.status}' "${RUN_DIR}/event.json"
