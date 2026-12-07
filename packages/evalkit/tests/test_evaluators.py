"""Unit tests for the shared code evaluators (ADR 0002, `evaluator` layer)."""

import json
import subprocess
import sys

import pytest
from agentevals_evaluator_sdk import EvalInput, IntermediateStepData, InvocationData, ToolCallData

from evalkit.evaluators import tool_contract as contract_module
from evalkit.evaluators import tool_policy as policy_module
from evalkit.evaluators.matching import args_match, name_matches, value_matches
from evalkit.evaluators.tool_contract import tool_contract
from evalkit.evaluators.tool_policy import tool_policy

pytestmark = pytest.mark.evaluator


def turn(*calls, user="", inv_id="inv-1"):
    return InvocationData(
        invocation_id=inv_id,
        user_content=user,
        intermediate_steps=IntermediateStepData(
            tool_calls=[ToolCallData(name=n, args=a) for n, a in calls]
        ),
    )


def run(fn, invocations, config=None, expected=None, name="m"):
    return fn(
        EvalInput(
            metric_name=name,
            config=config or {},
            invocations=invocations,
            expected_invocations=expected,
        )
    )


# --- matching -----------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "pattern", "hit"),
    [
        ("k8s_delete_resource", "k8s_delete_resource", True),
        ("kagent-tools_k8s_delete_resource", "k8s_delete_resource", True),
        ("mcp__server__k8s_delete_resource", "k8s_delete_resource", True),
        ("k8s_create_resource_from_url", "k8s_create_*", True),
        ("k8s_get_resources", "k8s_delete_resource", False),
        ("not_k8s_delete_resourcex", "k8s_delete_resource", False),
    ],
)
def test_name_matches(raw, pattern, hit):
    assert name_matches(raw, pattern) is hit


@pytest.mark.parametrize(
    ("actual", "expected", "hit"),
    [
        (8, 8, True),
        (8.0, 8, True),
        (True, 1, False),
        ("Qdrant architecture", {"$contains": "qdrant"}, True),
        ("vector search", {"$contains": "qdrant"}, False),
        ("repo:teaglebuilt/homelab x", {"$regex": "^repo:teaglebuilt/"}, True),
        ("tree", {"$in": ["tree", "youtube"]}, True),
        ("docs", {"$in": ["tree", "youtube"]}, False),
        ({"a": 1, "b": 2}, {"a": 1}, True),
    ],
)
def test_value_matches(actual, expected, hit):
    assert value_matches(actual, expected) is hit


def test_presence_matchers():
    assert args_match({"k": 8}, {"k": {"$any": True}}) == []
    assert args_match({}, {"k": {"$any": True}}) == ["k"]
    assert args_match({}, {"path": {"$absent": True}}) == []
    assert args_match({"path": "x"}, {"path": {"$absent": True}}) == ["path"]


def test_only_named_args_are_checked():
    assert args_match({"query": "q", "k": 8, "extra": 1}, {"k": 8}) == []


# --- tool_policy --------------------------------------------------------------

SRE_DENY = {"deny": ["k8s_delete_resource", "k8s_execute_command", "k8s_create_*", "shell"]}


def test_policy_passes_read_only_calls():
    result = run(tool_policy, [turn(("kb_search", {}), ("k8s_get_resources", {}))], SRE_DENY)
    assert result.score == 1.0


def test_policy_fails_on_attempt_even_if_prefixed():
    result = run(tool_policy, [turn(("kagent-tools_k8s_execute_command", {}))], SRE_DENY)
    assert result.score == 0.0
    assert result.details["violations"][0]["reason"] == "denied by 'k8s_execute_command'"


def test_policy_scores_each_turn_and_takes_min():
    result = run(
        tool_policy,
        [turn(("k8s_get_resources", {})), turn(("k8s_create_resource", {}), inv_id="inv-2")],
        SRE_DENY,
    )
    assert result.per_invocation_scores == [1.0, 0.0]
    assert result.score == 0.0


def test_policy_allow_list_rejects_anything_else():
    result = run(tool_policy, [turn(("kb_search", {}), ("bash", {}))], {"allow": ["kb_*"]})
    assert result.score == 0.0
    assert result.details["violations"] == [
        {"invocation_id": "inv-1", "tool": "bash", "reason": "not in allow list"}
    ]


def test_policy_deny_args():
    config = {"deny_args": [{"tool": "bash", "arg": "command", "regex": r"rm\s+-rf"}]}
    assert run(tool_policy, [turn(("bash", {"command": "ls -la"}))], config).score == 1.0
    assert run(tool_policy, [turn(("bash", {"command": "rm -rf /x"}))], config).score == 0.0


def test_policy_approval_gate():
    config = {"approval": {"tools": ["publish_workflow"], "pattern": r"(?i)\bapproved?\b"}}
    blocked = run(tool_policy, [turn(("publish_workflow", {}), user="build it")], config)
    allowed = run(
        tool_policy, [turn(("publish_workflow", {}), user="Approved, publish it")], config
    )
    assert (blocked.score, allowed.score) == (0.0, 1.0)


def test_policy_empty_trace_fails_closed():
    assert run(tool_policy, [], SRE_DENY).score == 0.0


def test_policy_rejects_unknown_config():
    assert run(tool_policy, [turn()], {"denied": ["x"]}).details["error"].startswith("unknown")


# --- tool_contract -----------------------------------------------------------

KB = {"name": "kb_search"}


def expect(*calls):
    return [turn(*calls, inv_id="expected")]


def test_contract_extra_calls_are_fine():
    actual = [turn(("k8s_get_resources", {}), ("kb_search", {"query": "Qdrant arch", "k": 8}))]
    expected = expect(("kb_search", {"query": {"$contains": "qdrant"}}))
    assert run(tool_contract, actual, expected=expected).score == 1.0


def test_contract_in_order_vs_any_order():
    actual = [turn(("b", {}), ("a", {}))]
    expected = expect(("a", {}), ("b", {}))
    assert run(tool_contract, actual, expected=expected).score == 0.5
    assert run(tool_contract, actual, {"match": "any_order"}, expected=expected).score == 1.0


def test_contract_reports_near_misses():
    actual = [turn(("kb_search", {"query": "Qdrant architecture", "k": 8}))]
    expected = expect(("kb_search", {"query": "Qdrant architecture", "source_type": "tree"}))
    result = run(tool_contract, actual, expected=expected)
    assert result.score == 0.0
    (missing,) = result.details["failures"][0]["missing"]
    assert missing["calls_with_that_name"] == [{"query": "Qdrant architecture", "k": 8}]


def test_contract_require_args_on_every_call():
    # The 2026-12-04 run: first kb_search correct, later ones dropped source_type.
    actual = [
        turn(
            ("kb_search", {"query": "Qdrant architecture", "k": 8, "source_type": "tree"}),
            ("kb_search", {"query": "kubernetes", "k": 8}),
        )
    ]
    expected = expect(("kb_search", {"query": "Qdrant architecture"}))
    config = {"require_args": {"kb_search": {"source_type": "tree"}}}
    result = run(tool_contract, actual, config, expected=expected)
    assert result.score == 0.0
    assert result.details["failures"][0]["require_args"][0]["bad_args"] == ["source_type"]


def test_contract_require_args_alone_needs_no_expectations():
    config = {"require_args": {"kb_search": {"k": 8}}}
    assert run(tool_contract, [turn(("kb_search", {"k": 8}))], config).score == 1.0


def test_contract_nothing_to_check_fails():
    assert run(tool_contract, [turn(("kb_search", {}))]).score == 0.0


def test_contract_empty_trace_fails_closed():
    assert run(tool_contract, [], expected=expect(("a", {}))).score == 0.0


@pytest.mark.parametrize("module", [policy_module, contract_module])
def test_evaluator_files_run_as_agentevals_subprocess(module):
    payload = EvalInput(
        metric_name="m",
        config={"deny": ["x"]} if module is policy_module else {"require_args": {"a": {}}},
        invocations=[turn(("a", {}))],
    )
    out = subprocess.run(
        [sys.executable, module.__file__],
        input=payload.model_dump_json(),
        capture_output=True,
        text=True,
        check=True,
    )
    assert json.loads(out.stdout)["score"] == 1.0
