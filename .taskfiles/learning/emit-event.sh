#!/usr/bin/env bash

set -euo pipefail
# POST RUN_DIR/event.json to the n8n agent-learning-capture webhook, HMAC-signed.
#
# Usage:
#   LEARNING_WEBHOOK_URL=… LEARNING_WEBHOOK_SECRET=… emit-event.sh <RUN_DIR>
#
# Signature: X-Learning-Signature: sha256=hex(HMAC_SHA256(secret, "<timestamp>.<body>"))
# with X-Learning-Timestamp: <unix seconds>. The receiver rejects stale timestamps
# and replays by event_id (X-Learning-Event-Id). Only transient failures (5xx, 429,
# connection refused) are retried; 401/422 mean the event or key is wrong.

RUN_DIR="${1:?RUN_DIR required}"
LEARNING_WEBHOOK_URL="${LEARNING_WEBHOOK_URL:?LEARNING_WEBHOOK_URL required}"
LEARNING_WEBHOOK_SECRET="${LEARNING_WEBHOOK_SECRET:?LEARNING_WEBHOOK_SECRET required}"

event="${RUN_DIR}/event.json"
if [[ ! -s "$event" ]]; then
  echo "missing ${event}; run learning:event first" >&2
  exit 1
fi

# Sign the exact bytes sent: compact JSON, no trailing newline.
body="$(jq -c . "$event")"
event_id="$(jq -r .event_id <<<"$body")"
ts="$(date +%s)"
sig="$(printf '%s.%s' "$ts" "$body" \
  | openssl dgst -sha256 -hmac "$LEARNING_WEBHOOK_SECRET" -hex \
  | awk '{print $NF}')"

printf '%s' "$body" | curl -sS --fail-with-body \
  --max-time 30 --retry 3 --retry-delay 2 --retry-connrefused \
  -H 'Content-Type: application/json' \
  -H "X-Learning-Event-Id: ${event_id}" \
  -H "X-Learning-Timestamp: ${ts}" \
  -H "X-Learning-Signature: sha256=${sig}" \
  --data-binary @- \
  "$LEARNING_WEBHOOK_URL" >"${RUN_DIR}/emit-response.txt"

echo "Emitted ${event_id} -> ${LEARNING_WEBHOOK_URL}"
