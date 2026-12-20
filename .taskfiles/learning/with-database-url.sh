#!/usr/bin/env bash

set -euo pipefail
# Run a command with DATABASE_URL set to the agent_learning owner role. When it
# isn't already exported, port-forward svc/postgres-rw for the life of the
# command and build the URL from Secret data/pg-agent-learning-secret. The URL
# carries the password: it is never printed.
#
# Usage: LEARNING_KUBE_CONTEXT=application with-database-url.sh <cmd> [args…]

if [[ -n "${DATABASE_URL:-}" ]]; then
  exec "$@"
fi

ctx=(--context "${LEARNING_KUBE_CONTEXT:-application}" -n data)
secret="$(kubectl "${ctx[@]}" get secret pg-agent-learning-secret -o json)"
user="$(jq -r '.data.username | @base64d' <<<"$secret")"
password="$(jq -r '.data.password | @base64d | @uri' <<<"$secret")"

# A fresh forward per command: a shared one tends to exit after the first client.
log="$(mktemp)"
kubectl "${ctx[@]}" port-forward svc/postgres-rw :5432 >"$log" 2>&1 &
pf=$!
trap 'kill "$pf" 2>/dev/null || true; rm -f "$log"' EXIT

port=""
for _ in $(seq 1 50); do
  port="$(sed -nE 's/^Forwarding from 127\.0\.0\.1:([0-9]+) .*/\1/p' "$log" | head -1)"
  [[ -n "$port" ]] && break
  kill -0 "$pf" 2>/dev/null || break
  sleep 0.2
done
if [[ -z "$port" ]]; then
  echo "port-forward to svc/postgres-rw failed:" >&2
  cat "$log" >&2
  exit 1
fi

export DATABASE_URL="postgresql://${user}:${password}@127.0.0.1:${port}/agent_learning"
"$@"
