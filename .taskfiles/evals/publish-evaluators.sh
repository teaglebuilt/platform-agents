#!/usr/bin/env bash

set -euo pipefail
# Publish the evalkit code evaluators (and the evaluator SDK they import) to the
# agentevals server as ConfigMaps, then wait until the pod sees them.
#
# Usage: ROOT_DIR=<repo> [EVAL_NAMESPACE=ai] [AGENTEVALS_DEPLOYMENT=agentevals] \
#          [PUBLISH_TIMEOUT_SECS=180] publish-evaluators.sh
#
# The homelab agentevals release mounts these at /opt/evalkit (PYTHONPATH):
#   agentevals-evalkit-evaluators -> /opt/evalkit/evalkit/evaluators
#   agentevals-evaluator-sdk      -> /opt/evalkit/agentevals_evaluator_sdk
# Each ConfigMap carries the content hash that score-server.sh checks, so a run
# is never scored by evaluator code other than the code in this checkout.

ROOT_DIR="${ROOT_DIR:?ROOT_DIR required}"
EVAL_NAMESPACE="${EVAL_NAMESPACE:-ai}"
DEPLOYMENT="${AGENTEVALS_DEPLOYMENT:-agentevals}"
TIMEOUT_SECS="${PUBLISH_TIMEOUT_SECS:-180}"
here="$(cd "$(dirname "$0")" && pwd)"

evaluators_dir="${ROOT_DIR}/packages/evalkit/src/evalkit/evaluators"
# The SDK version pinned by uv.lock, so server and local scoring import the same one.
sdk_dir="$(uv run --project "$ROOT_DIR" --frozen python -c \
  'import agentevals_evaluator_sdk, os; print(os.path.dirname(agentevals_evaluator_sdk.__file__))')"
hash="$(python3 "${here}/evaluators-hash.py" "$evaluators_dir" "$sdk_dir")"

publish() {
  local name="$1" dir="$2" args=()
  for f in "$dir"/*.py; do args+=(--from-file="$f"); done
  kubectl create configmap "$name" -n "$EVAL_NAMESPACE" "${args[@]}" --dry-run=client -o json \
    | jq --arg hash "$hash" '
        .metadata.labels = {"app.kubernetes.io/part-of": "evals", "app.kubernetes.io/managed-by": "evals-publish"}
        | .metadata.annotations = {"evals.teaglebuilt.dev/evaluators-sha256": $hash}' \
    | kubectl apply -n "$EVAL_NAMESPACE" -f -
}

publish agentevals-evalkit-evaluators "$evaluators_dir"
publish agentevals-evaluator-sdk "$sdk_dir"
echo "published evaluators sha256=${hash}"

# The kubelet refreshes ConfigMap volumes within about a minute; wait for it.
hash_py="$(cat "${here}/evaluators-hash.py")"
deadline=$((SECONDS + TIMEOUT_SECS))
while :; do
  pod_hash="$(kubectl exec -n "$EVAL_NAMESPACE" "deploy/${DEPLOYMENT}" -- \
    python -c "$hash_py" /opt/evalkit/evalkit/evaluators /opt/evalkit/agentevals_evaluator_sdk 2>/dev/null || true)"
  if [[ "$pod_hash" == "$hash" ]]; then
    echo "agentevals pod has evaluators sha256=${hash}"
    exit 0
  fi
  if (( SECONDS >= deadline )); then
    echo "agentevals pod still has evaluators sha256=${pod_hash:-<none>} after ${TIMEOUT_SECS}s" >&2
    echo "Is the homelab agentevals release synced with the /opt/evalkit mounts?" >&2
    exit 1
  fi
  sleep 10
done
