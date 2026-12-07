#!/usr/bin/env bash

set -euo pipefail
# Run a command with LEARNING_WEBHOOK_SECRET set, reading it from Secret
# data/agent-learning-webhook when it isn't already exported.
#
# Usage: LEARNING_KUBE_CONTEXT=application with-webhook-secret.sh <cmd> [args…]

if [[ -z "${LEARNING_WEBHOOK_SECRET:-}" ]]; then
  LEARNING_WEBHOOK_SECRET="$(kubectl --context "${LEARNING_KUBE_CONTEXT:-application}" -n data \
    get secret agent-learning-webhook -o jsonpath='{.data.secret}' | base64 -d)"
fi
export LEARNING_WEBHOOK_SECRET
exec "$@"
