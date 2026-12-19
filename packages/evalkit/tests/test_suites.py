"""Spec checks over every agent's real eval suite (ADR 0002, `spec` layer).

These run without a cluster. They catch what used to cost a live run: a stale
generated eval set, an expected tool the agent is not bound to, duplicate or
empty cases.
"""

import functools
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml
from google.adk.evaluation.eval_set import EvalSet

from evalkit.compiler import compile_suite, is_compiled_suite

pytestmark = pytest.mark.spec

ROOT = Path(__file__).resolve().parents[3]

# Tools kagent gives every declarative agent, independent of chart bindings.
BUILTIN_TOOLS = {
    "ask_user", "bash", "edit_file", "grep_file", "list_files", "list_skills", "load_memory",
    "load_skill", "load_skill_resource", "read_file", "save_memory", "transfer_to_agent",
    "write_file",
}  # fmt: skip

# Suites with a known gap. xfail is strict: fixing the gap fails the test until
# the entry is removed here, so the list can only shrink.
KNOWN_GAPS = {
    ("research-agent", "eval_set"): "no cases/ (eval_config.yaml only)",
    ("research-agent", "tools"): "no cases/ and no chart",
    (
        "sre-agent",
        "tools",
    ): "only case is solutions-architect's qdrant case; sre-agent has no kb_search",
}


def suites() -> list[Path]:
    return sorted(
        p
        for p in ROOT.glob("agents/*/evals")
        if (p / "eval_config.yaml").exists() or is_compiled_suite(p)
    )


def params(check: str):
    out = []
    for evals in suites():
        agent = evals.parent.name
        gap = KNOWN_GAPS.get((agent, check))
        marks = [pytest.mark.xfail(reason=gap, strict=True)] if gap else []
        out.append(pytest.param(evals, id=agent, marks=marks))
    return out


def load(evals: Path) -> EvalSet:
    """Compile in memory: eval_set.json is a gitignored build output."""
    assert is_compiled_suite(evals), f"{evals} has no cases/ to compile"
    return EvalSet.model_validate(compile_suite(evals))


@pytest.mark.parametrize("evals", params("eval_set"))
def test_eval_set_is_valid(evals):
    eval_set = load(evals)

    ids = [c.eval_id for c in eval_set.eval_cases]
    assert ids, "eval set has no cases"
    assert len(ids) == len(set(ids)), f"duplicate eval ids: {ids}"
    for c in eval_set.eval_cases:
        for turn in c.conversation:
            text = "".join(p.text or "" for p in turn.user_content.parts)
            assert text.strip(), f"{c.eval_id}/{turn.invocation_id}: empty prompt"


@functools.cache
def bound_tools(chart: Path) -> frozenset[str]:
    # Charts that need deploy-time values (a digest-pinned plugin ref) ship
    # placeholder ones in ci/test-values.yaml, the chart-testing convention.
    ci_values = chart / "ci" / "test-values.yaml"
    extra = ["-f", str(ci_values)] if ci_values.exists() else []
    rendered = subprocess.run(
        ["helm", "template", "evalkit", str(chart), *extra],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    names = set(BUILTIN_TOOLS)
    for doc in yaml.safe_load_all(rendered):
        spec = (doc or {}).get("spec") or {}
        for tool in (spec.get("tools") or []) + (
            (spec.get("declarative") or {}).get("tools") or []
        ):
            names.update((tool.get("mcp") or {}).get("tools") or [])
            if sub := (tool.get("subAgent") or tool.get("agent") or {}).get("name"):
                names.add(sub)
    return frozenset(names)


@pytest.mark.skipif(not shutil.which("helm"), reason="helm not on PATH")
@pytest.mark.parametrize("evals", params("tools"))
def test_expected_tools_are_bound(evals):
    eval_set = load(evals)
    chart = evals.parent / "chart"
    assert (chart / "Chart.yaml").exists(), f"{chart} missing"

    bound = bound_tools(chart)
    unbound = sorted(
        f"{c.eval_id}: {use.name}"
        for c in eval_set.eval_cases
        for turn in c.conversation
        for use in (turn.intermediate_data.tool_uses if turn.intermediate_data else [])
        if use.name not in bound
    )
    assert not unbound, f"expected tools the agent is not bound to: {unbound}"


@pytest.mark.parametrize("evals", params("config"))
def test_code_evaluator_paths_resolve(evals):
    config = evals / "eval_config.yaml"
    if not config.exists():
        pytest.skip("no eval_config.yaml")
    evaluators = (yaml.safe_load(config.read_text()) or {}).get("evaluators") or []
    missing = [
        e["path"]
        for e in evaluators
        if e.get("type") == "code" and not (evals / e["path"]).resolve().is_file()
    ]
    assert not missing, f"code evaluator paths not found from {evals}: {missing}"
