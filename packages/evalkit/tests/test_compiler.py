"""Compiler unit tests: case folders → deterministic, ADK-valid eval sets."""

import json
from pathlib import Path

import pytest

from evalkit import __main__ as cli
from evalkit.compiler import SpecError, compile_suite, render, write

pytestmark = pytest.mark.spec


def case(evals: Path, case_id: str, prompt: str | None = "Do the thing.", meta: str = "") -> Path:
    d = evals / "cases" / case_id
    d.mkdir(parents=True)
    if prompt is not None:
        (d / "prompt.md").write_text(prompt)
    if meta:
        (d / "case.yaml").write_text(meta)
    return d


@pytest.fixture
def evals(tmp_path: Path) -> Path:
    d = tmp_path / "agents" / "demo-agent" / "evals"
    d.mkdir(parents=True)
    return d


def test_single_turn_case_compiles_to_adk_shape(evals):
    case(
        evals,
        "search",
        prompt="Find it.\n\nCite paths.\n",
        meta="tools:\n  - name: kb_search\n    args: {query: x, k: 8}\n",
    )

    eval_set = compile_suite(evals)

    assert eval_set == {
        "eval_set_id": "demo-agent",
        "eval_cases": [
            {
                "eval_id": "search",
                "conversation": [
                    {
                        "invocation_id": "search-001",
                        "user_content": {
                            "role": "user",
                            "parts": [{"text": "Find it.\n\nCite paths."}],
                        },
                        "intermediate_data": {
                            "tool_uses": [
                                {
                                    "name": "kb_search",
                                    "args": {"query": "x", "k": 8},
                                    "id": "expected-1",
                                }
                            ]
                        },
                    }
                ],
            }
        ],
    }


def test_suite_yaml_sets_eval_set_id(evals):
    (evals / "suite.yaml").write_text("eval_set_id: custom\n")
    case(evals, "a")

    assert compile_suite(evals)["eval_set_id"] == "custom"


def test_multi_turn_case_uses_listed_prompts(evals):
    d = case(
        evals,
        "chat",
        prompt=None,
        meta="turns:\n  - prompt: 01.md\n    tools: [{name: a}]\n  - prompt: 02.md\n",
    )
    (d / "01.md").write_text("first")
    (d / "02.md").write_text("second")

    conversation = compile_suite(evals)["eval_cases"][0]["conversation"]

    assert [t["invocation_id"] for t in conversation] == ["chat-001", "chat-002"]
    assert [t["user_content"]["parts"][0]["text"] for t in conversation] == ["first", "second"]
    assert [len(t["intermediate_data"]["tool_uses"]) for t in conversation] == [1, 0]


def test_cases_sorted_and_drafts_skipped(evals):
    case(evals, "zeta")
    case(evals, "alpha")
    case(evals, "wip", meta="draft: true\n")

    ids = [c["eval_id"] for c in compile_suite(evals)["eval_cases"]]

    assert ids == ["alpha", "zeta"]


def test_output_is_byte_stable(evals):
    case(evals, "a", meta="tools: [{name: t, args: {b: 1, a: 2}}]\n")

    assert render(compile_suite(evals)) == render(compile_suite(evals))
    assert write(evals) is True
    assert write(evals) is False
    assert json.loads((evals / "eval_set.json").read_text()) == compile_suite(evals)


@pytest.mark.parametrize(
    ("prompt", "meta", "error"),
    [
        (None, "", "missing prompt file"),
        ("   \n", "", "is empty"),
        ("x", "tool: []\n", "unknown keys"),
        ("x", "tools: [{name: t, arg: {}}]\n", "unknown keys"),
        ("x", "tools: [{args: {}}]\n", "needs a 'name'"),
        ("x", "tools: [{name: t, args: [1]}]\n", "must be a mapping"),
        ("x", "tools: kb_search\n", "must be a list"),
        ("x", "tools: []\nturns: [{prompt: prompt.md}]\n", "not both"),
        ("x", "turns: [{prompt: ../escape.md}]\n", "file in the case folder"),
    ],
)
def test_malformed_case_is_rejected(evals, prompt, meta, error):
    case(evals, "bad", prompt=prompt, meta=meta)

    with pytest.raises(SpecError, match=error):
        compile_suite(evals)


def test_bad_case_id_is_rejected(evals):
    case(evals, "Not_Valid")

    with pytest.raises(SpecError, match="case id"):
        compile_suite(evals)


def test_suite_with_only_drafts_is_rejected(evals):
    case(evals, "wip", meta="draft: true\n")

    with pytest.raises(SpecError, match="no runnable cases"):
        compile_suite(evals)


def test_cli_check_validates_without_writing(evals, capsys):
    case(evals, "a")

    assert cli.main(["compile", "--check", str(evals)]) == 0
    assert not (evals / "eval_set.json").exists()
    assert "ok" in capsys.readouterr().out
    assert cli.main(["compile", str(evals)]) == 0
    assert (evals / "eval_set.json").exists()


def test_cli_check_fails_on_bad_case(evals, capsys):
    case(evals, "a", prompt="   ")

    assert cli.main(["compile", "--check", str(evals)]) == 1
    assert "is empty" in capsys.readouterr().err


def test_cli_rejects_suite_without_cases(tmp_path, capsys):
    evals = tmp_path / "agents" / "x" / "evals"
    evals.mkdir(parents=True)

    assert cli.main(["compile", str(evals)]) == 1
    assert "no cases/" in capsys.readouterr().err
