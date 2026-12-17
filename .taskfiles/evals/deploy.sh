#!/usr/bin/env bash

set -euo pipefail
# Deploy one agent chart for an eval run with a chosen model and harness runtime.
#
# Usage:
#   EVAL_NAMESPACE=ai MODEL_CONFIG=<ModelConfig> HARNESS=<kagent|claude> \
#   [COMPACTION_TOKENS=150000] [READY_TIMEOUT=300s] \
#     deploy.sh <agent> <chart-dir>
#
# Harness resolution (the CR the Agent's harnessRef points at):
#   kagent + llmd-vllm-config -> kagent (the shared harness; its summarizer is vLLM)
#   kagent + any other model  -> kagent-<ModelConfig>, cloned from `kagent` with the
#                                compaction summarizer set to that same ModelConfig,
#                                so the model under test is the only model in the run
#   claude + Anthropic model  -> claude (the Claude runtime compacts with its own model)
#   claude + non-Anthropic    -> refused
#
# invoke.sh records the model and harness actually deployed, read back from the cluster.

AGENT="${1:?agent name required}"
CHART_DIR="${2:?chart dir required}"

EVAL_NAMESPACE="${EVAL_NAMESPACE:-ai}"
MODEL_CONFIG="${MODEL_CONFIG:?MODEL_CONFIG required}"
HARNESS="${HARNESS:-kagent}"
COMPACTION_TOKENS="${COMPACTION_TOKENS:-150000}"
READY_TIMEOUT="${READY_TIMEOUT:-300s}"
BASE_HARNESS=kagent
VLLM_CONFIG=llmd-vllm-config

ns=(-n "$EVAL_NAMESPACE")

provider="$(kubectl get modelconfig "$MODEL_CONFIG" "${ns[@]}" -o jsonpath='{.spec.provider}')" || {
  echo "ModelConfig ${MODEL_CONFIG} not found in namespace ${EVAL_NAMESPACE}" >&2
  exit 1
}

case "$HARNESS" in
  kagent)
    if [[ "$MODEL_CONFIG" == "$VLLM_CONFIG" ]]; then
      harness_name="$BASE_HARNESS"
    else
      harness_name="${BASE_HARNESS}-${MODEL_CONFIG}"
      # Clone the live base harness so runtime image, substrate, memory and env
      # stay identical; only the summarizer model and its token budget change.
      kubectl get harness "$BASE_HARNESS" "${ns[@]}" -o json \
        | jq --arg name "$harness_name" --arg model "$MODEL_CONFIG" --argjson tokens "$COMPACTION_TOKENS" '
            {apiVersion, kind,
             metadata: {name: $name, namespace: .metadata.namespace,
                        labels: {"app.kubernetes.io/part-of": "evals",
                                 "evals.teaglebuilt.dev/base-harness": .metadata.name}},
             spec: (.spec
               | .kagent.compaction.summarizer.modelConfigRef.name = $model
               | .kagent.compaction.tokenThreshold = $tokens)}' \
        | kubectl apply "${ns[@]}" -f -
    fi
    ;;
  claude)
    if [[ "$provider" != "Anthropic" ]]; then
      echo "HARNESS=claude needs an Anthropic ModelConfig; ${MODEL_CONFIG} is ${provider}" >&2
      exit 1
    fi
    harness_name=claude
    ;;
  *)
    echo "HARNESS must be kagent or claude, got: ${HARNESS}" >&2
    exit 1
    ;;
esac

kubectl get harness "$harness_name" "${ns[@]}" >/dev/null

echo "MODEL_CONFIG=${MODEL_CONFIG} (${provider}) HARNESS=${HARNESS} -> Harness ${harness_name}"
# Stays in place until the next evals:deploy or platform deploy restores the chart's values.
helm template "$AGENT" "$CHART_DIR" \
  --namespace "$EVAL_NAMESPACE" \
  --set model.name="$MODEL_CONFIG" \
  --set harness="$harness_name" \
  | kubectl apply "${ns[@]}" -f -
kubectl wait "agent/${AGENT}" "${ns[@]}" --for=condition=Ready --timeout="$READY_TIMEOUT"
