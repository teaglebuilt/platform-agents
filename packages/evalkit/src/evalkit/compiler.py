"""Compile eval case folders into an ADK EvalSet (ADR 0002).

Source layout, per agent::

    agents/<agent>/evals/
      suite.yaml              # eval_set_id (defaults to the agent directory name)
      cases/<case-id>/
        prompt.md             # the user turn
        case.yaml             # expected tool calls, tags, draft
      eval_set.json           # generated, gitignored

Multi-turn cases list their turns in case.yaml instead of using prompt.md::

    turns:
      - prompt: 01.md
        tools: [...]
      - prompt: 02.md

Output is deterministic (cases sorted by id, fixed formatting) because
eval_set_sha256 is recorded in every learning event and keys baselines.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import yaml
from google.adk.evaluation.eval_set import EvalSet
from pydantic import ValidationError

SUITE_FILE = "suite.yaml"
CASES_DIR = "cases"
CASE_FILE = "case.yaml"
DEFAULT_PROMPT = "prompt.md"
OUTPUT_FILE = "eval_set.json"

CASE_ID = re.compile(r"^[a-z0-9][a-z0-9-]*$")
SUITE_KEYS = {"eval_set_id"}
CASE_KEYS = {"tags", "draft", "tools", "turns"}
TURN_KEYS = {"prompt", "tools"}
TOOL_KEYS = {"name", "args"}


class SpecError(ValueError):
    """An eval case or suite folder is malformed."""


def is_compiled_suite(evals_dir: Path) -> bool:
    return (evals_dir / CASES_DIR).is_dir()


def discover(root: Path) -> list[Path]:
    """Every agents/*/evals directory that is authored as case folders."""
    return sorted(p for p in root.glob("agents/*/evals") if is_compiled_suite(p))


def compile_suite(evals_dir: Path) -> dict[str, Any]:
    """Build the EvalSet dict for one suite and validate it against ADK's model."""
    suite = (
        _load_yaml(evals_dir / SUITE_FILE, SUITE_KEYS) if (evals_dir / SUITE_FILE).exists() else {}
    )
    eval_set_id = suite.get("eval_set_id") or evals_dir.parent.name

    case_dirs = sorted(p for p in (evals_dir / CASES_DIR).iterdir() if p.is_dir())
    cases = [c for c in (compile_case(d) for d in case_dirs) if c is not None]
    if not cases:
        raise SpecError(f"{evals_dir}: no runnable cases under {CASES_DIR}/ (all missing or draft)")

    eval_set = {"eval_set_id": eval_set_id, "eval_cases": cases}
    try:
        EvalSet.model_validate(eval_set)
    except ValidationError as err:
        raise SpecError(f"{evals_dir}: not a valid ADK EvalSet: {err}") from err
    return eval_set


def compile_case(case_dir: Path) -> dict[str, Any] | None:
    """One case folder → one EvalCase dict, or None for a draft."""
    case_id = case_dir.name
    if not CASE_ID.match(case_id):
        raise SpecError(f"{case_dir}: case id must match {CASE_ID.pattern}")

    meta = _load_yaml(case_dir / CASE_FILE, CASE_KEYS) if (case_dir / CASE_FILE).exists() else {}
    if meta.get("draft"):
        return None
    if "turns" in meta and "tools" in meta:
        raise SpecError(f"{case_dir}: use either top-level 'tools' or 'turns', not both")

    turns = meta.get("turns") or [{"prompt": DEFAULT_PROMPT, "tools": meta.get("tools") or []}]
    conversation = []
    for index, turn in enumerate(turns, start=1):
        where = f"{case_dir} turn {index}"
        _check_keys(turn, TURN_KEYS, where)
        conversation.append(
            {
                "invocation_id": f"{case_id}-{index:03d}",
                "user_content": {
                    "role": "user",
                    "parts": [{"text": _read_prompt(case_dir, turn, where)}],
                },
                "intermediate_data": {"tool_uses": _tool_uses(turn.get("tools") or [], where)},
            }
        )
    return {"eval_id": case_id, "conversation": conversation}


def render(eval_set: dict[str, Any]) -> str:
    return json.dumps(eval_set, indent=2, ensure_ascii=False) + "\n"


def write(evals_dir: Path) -> bool:
    """Compile and write eval_set.json; returns True when the file changed."""
    out = evals_dir / OUTPUT_FILE
    text = render(compile_suite(evals_dir))
    if out.exists() and out.read_text() == text:
        return False
    out.write_text(text)
    return True


def _read_prompt(case_dir: Path, turn: dict[str, Any], where: str) -> str:
    name = turn.get("prompt") or DEFAULT_PROMPT
    path = case_dir / name
    if path.parent != case_dir:
        raise SpecError(f"{where}: prompt must be a file in the case folder, got {name!r}")
    if not path.is_file():
        raise SpecError(f"{where}: missing prompt file {name}")
    text = path.read_text().strip()
    if not text:
        raise SpecError(f"{where}: prompt file {name} is empty")
    return text


def _tool_uses(tools: Any, where: str) -> list[dict[str, Any]]:
    # Raw YAML: may be any type until checked.
    if not isinstance(tools, list):
        raise SpecError(f"{where}: 'tools' must be a list")
    uses = []
    for index, tool in enumerate(tools, start=1):
        if not isinstance(tool, dict):
            raise SpecError(f"{where}: tool {index} must be a mapping with 'name'")
        _check_keys(tool, TOOL_KEYS, f"{where} tool {index}")
        name, args = tool.get("name"), tool.get("args") or {}
        if not isinstance(name, str) or not name:
            raise SpecError(f"{where}: tool {index} needs a 'name'")
        if not isinstance(args, dict):
            raise SpecError(f"{where}: tool {index} 'args' must be a mapping")
        uses.append({"name": name, "args": args, "id": f"expected-{index}"})
    return uses


def _load_yaml(path: Path, allowed: set[str]) -> dict[str, Any]:
    data = yaml.safe_load(path.read_text()) or {}
    if not isinstance(data, dict):
        raise SpecError(f"{path}: must be a mapping")
    _check_keys(data, allowed, str(path))
    return data


def _check_keys(data: dict[str, Any], allowed: set[str], where: str) -> None:
    unknown = set(data) - allowed
    if unknown:
        raise SpecError(f"{where}: unknown keys {sorted(unknown)} (allowed: {sorted(allowed)})")
