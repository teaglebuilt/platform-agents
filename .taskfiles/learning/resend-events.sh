#!/usr/bin/env bash

set -euo pipefail
# Resend every run whose event was never accepted by the capture webhook.
#
# Usage:
#   LEARNING_WEBHOOK_URL=… LEARNING_WEBHOOK_SECRET=… resend-events.sh <RUNS_DIR> [--dry-run]
#
# A run counts as recorded when RUN_DIR/emit-response.txt says
# {"result":"inserted"|"duplicate"}. Everything else (never sent, 404, 503,
# connection refused) is resent as-is: same event.json, same event_id, so a
# resend of something that did land is answered "duplicate", never a second row.
# Rejected events (401/422) are listed but not resent; they need a fix first.

RUNS_DIR="${1:?RUNS_DIR required}"
DRY_RUN="${2:-}"
EMIT="$(dirname "$0")/emit-event.sh"

recorded=0 resent=0 failed=0 rejected=0
for event in "$RUNS_DIR"/*/event.json; do
  [[ -e "$event" ]] || continue
  run_dir="$(dirname "$event")"
  response="${run_dir}/emit-response.txt"

  if [[ -s "$response" ]] && jq -e '.result == "inserted" or .result == "duplicate"' "$response" >/dev/null 2>&1; then
    recorded=$((recorded + 1))
    continue
  fi
  if [[ -s "$response" ]] && jq -e '.error == "unauthorized" or .error == "rejected" or .error == "malformed"' "$response" >/dev/null 2>&1; then
    echo "REJECTED $(basename "$run_dir"): $(jq -c . "$response")" >&2
    rejected=$((rejected + 1))
    continue
  fi

  if [[ "$DRY_RUN" == "--dry-run" ]]; then
    echo "PENDING  $(basename "$run_dir")"
    resent=$((resent + 1))
    continue
  fi
  if "$EMIT" "$run_dir" >/dev/null 2>&1; then
    echo "SENT     $(basename "$run_dir"): $(jq -r .result "$response")"
    resent=$((resent + 1))
  else
    echo "FAILED   $(basename "$run_dir"): $(head -c 200 "$response" 2>/dev/null)" >&2
    failed=$((failed + 1))
  fi
done

verb=$([[ "$DRY_RUN" == "--dry-run" ]] && echo pending || echo resent)
echo "recorded=${recorded} ${verb}=${resent} failed=${failed} rejected=${rejected}"
[[ "$failed" -eq 0 ]]
