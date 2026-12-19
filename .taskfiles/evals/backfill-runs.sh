#!/usr/bin/env bash

set -euo pipefail
# Score every captured trace under RUNS_DIR on the agentevals server so each one
# becomes a durable run in run history.
#
# Usage:
#   ROOT_DIR=… AGENTEVALS_URL=… EVAL_NAMESPACE=… backfill-runs.sh <RUNS_DIR> [--dry-run] [--force]
#
# A run dir is already in run history when its score.json carries a run_id, which
# only the server scorer writes; those are skipped unless --force. Locally scored
# runs have no run_id, so they are the ones this picks up. SUITE comes from the
# run dir name minus its trailing -<id> segment.
#
# NOTE: score-server.sh rewrites score.json beside the trace, so a local score is
# replaced by the server's. The trace itself is never modified.

RUNS_DIR="${1:?RUNS_DIR required}"
shift || true
DRY_RUN=false
FORCE=false
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=true ;;
    --force)   FORCE=true ;;
    *) echo "unknown argument: $arg" >&2; exit 2 ;;
  esac
done

: "${ROOT_DIR:?ROOT_DIR required}"
: "${AGENTEVALS_URL:?AGENTEVALS_URL required}"
SCORE_SERVER="$(dirname "$0")/score-server.sh"

done_already=0 backfilled=0 skipped=0 failed=0
for trace in "$RUNS_DIR"/*/trace.otlp.json; do
  [[ -e "$trace" ]] || continue
  run_dir="$(dirname "$trace")"
  name="$(basename "$run_dir")"
  suite="${name%-*}"
  score="${run_dir}/score.json"
  evals_dir="${ROOT_DIR}/agents/${suite}/evals"

  if [[ "$FORCE" != true && -s "$score" ]] && jq -e '.run_id // empty' "$score" >/dev/null 2>&1; then
    done_already=$((done_already + 1))
    continue
  fi
  if [[ ! -f "${evals_dir}/eval_set.json" ]]; then
    echo "SKIP ${name}: no eval_set.json for suite '${suite}' (run: task evals:compile)" >&2
    skipped=$((skipped + 1))
    continue
  fi
  if [[ "$DRY_RUN" == true ]]; then
    echo "WOULD BACKFILL ${name} (suite=${suite})"
    backfilled=$((backfilled + 1))
    continue
  fi

  echo "BACKFILL ${name} (suite=${suite})"
  if ROOT_DIR="$ROOT_DIR" \
     EVALS_DIR="$evals_dir" \
     AGENTEVALS_URL="$AGENTEVALS_URL" \
     EVAL_NAMESPACE="${EVAL_NAMESPACE:-ai}" \
     "$SCORE_SERVER" "$trace" >/dev/null 2>"${run_dir}/backfill.err"; then
    run_id="$(jq -r '.run_id // empty' "$score" 2>/dev/null || true)"
    if [[ -n "$run_id" ]]; then
      rm -f "${run_dir}/backfill.err"
      echo "  run_id=${run_id}"
      backfilled=$((backfilled + 1))
    else
      echo "  no run_id returned; see ${run_dir}/backfill.err" >&2
      failed=$((failed + 1))
    fi
  else
    echo "  FAILED; see ${run_dir}/backfill.err" >&2
    failed=$((failed + 1))
  fi
done

echo "backfilled=${backfilled} already=${done_already} skipped=${skipped} failed=${failed}"
[[ "$failed" -eq 0 ]]
