"""tool_contract: expected tool calls happened, with the arguments that matter.

Expectations come from the eval set (case.yaml ``tools:``), compared per turn:

    tools:
      - name: kb_search
        args: {query: {$contains: qdrant}, source_type: tree}   # see matching.py

Config (eval_config.yaml ``config:``):

    match: in_order            # in_order (default): expected calls appear as a
                               # subsequence; any_order: each appears somewhere
    require_args:              # checked on EVERY call to the tool, expected or not
      kb_search: {source_type: tree}

Extra calls are allowed; use tool_policy to forbid tools. Score per turn is the
fraction of expected calls found, or 0 if any call breaks ``require_args``.
"""

from __future__ import annotations

from typing import Any

from agentevals_evaluator_sdk import EvalInput, EvalResult, evaluator

from evalkit.evaluators.matching import args_match, name_matches

CONFIG_KEYS = {"match", "require_args"}


def _found(call: Any, want: Any) -> bool:
    return name_matches(call.name, want.name) and not args_match(call.args, want.args)


def missing_expected(calls: list[Any], expected: list[Any], ordered: bool) -> list[dict[str, Any]]:
    missing, start = [], 0
    for want in expected:
        pool = calls[start:] if ordered else calls
        hit = next((i for i, call in enumerate(pool) if _found(call, want)), None)
        if hit is None:
            same_name = [c.args for c in calls if name_matches(c.name, want.name)]
            missing.append(
                {"name": want.name, "args": want.args, "calls_with_that_name": same_name}
            )
        elif ordered:
            start += hit + 1
    return missing


def required_arg_breaks(
    calls: list[Any], require: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    breaks = []
    for call in calls:
        for tool, args in require.items():
            if name_matches(call.name, tool) and (bad := args_match(call.args, args)):
                breaks.append({"name": call.name, "args": call.args, "bad_args": bad})
    return breaks


@evaluator
def tool_contract(data: EvalInput) -> EvalResult:
    config = data.config
    unknown = set(config) - CONFIG_KEYS
    if unknown:
        return EvalResult(score=0.0, details={"error": f"unknown config keys {sorted(unknown)}"})
    if config.get("match", "in_order") not in ("in_order", "any_order"):
        return EvalResult(score=0.0, details={"error": f"unknown match {config['match']!r}"})
    if not data.invocations:
        return EvalResult(score=0.0, details={"error": "No invocations found"})

    ordered = config.get("match", "in_order") == "in_order"
    require = config.get("require_args") or {}
    expected_turns = data.expected_invocations or []
    if not expected_turns and not require:
        return EvalResult(
            score=0.0, details={"error": "nothing to check: no expected calls or require_args"}
        )

    scores, turns = [], []
    for index, inv in enumerate(data.invocations):
        calls = inv.intermediate_steps.tool_calls
        expected = (
            expected_turns[index].intermediate_steps.tool_calls
            if index < len(expected_turns)
            else []
        )
        missing = missing_expected(calls, expected, ordered)
        breaks = required_arg_breaks(calls, require)
        score = 0.0 if breaks else (1.0 - len(missing) / len(expected) if expected else 1.0)
        scores.append(score)
        if missing or breaks:
            turns.append(
                {"invocation_id": inv.invocation_id, "missing": missing, "require_args": breaks}
            )
    return EvalResult(score=min(scores), per_invocation_scores=scores, details={"failures": turns})


if __name__ == "__main__":
    tool_contract.run()
