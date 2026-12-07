"""evalkit CLI.

    evalkit compile [--check] [--root DIR] [EVALS_DIR ...]

With no directories, compiles every agents/*/evals that has a cases/ folder
under the repo root (the nearest parent of the working directory with agents/).
--check compiles in memory and writes nothing: exits 1 if any suite fails to compile.

eval_set.json is a build output (gitignored); tasks that read it compile first.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from evalkit.compiler import (
    OUTPUT_FILE,
    SpecError,
    compile_suite,
    discover,
    is_compiled_suite,
    write,
)


def find_root(start: Path) -> Path | None:
    for candidate in (start, *start.parents):
        if (candidate / "agents").is_dir() and (candidate / "pyproject.toml").is_file():
            return candidate
    return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="evalkit")
    sub = parser.add_subparsers(dest="command", required=True)
    compile_cmd = sub.add_parser("compile", help="compile case folders into eval_set.json")
    compile_cmd.add_argument("evals_dirs", nargs="*", type=Path)
    compile_cmd.add_argument("--check", action="store_true", help="validate only; write nothing")
    compile_cmd.add_argument("--root", type=Path, help="repo root (default: found from cwd)")
    args = parser.parse_args(argv)

    root = (args.root or find_root(Path.cwd()) or Path.cwd()).resolve()
    if not args.evals_dirs and not (root / "agents").is_dir():
        parser.error(f"no agents/ under {root}; pass EVALS_DIR or --root")
    dirs = [d.resolve() for d in args.evals_dirs] or discover(root)
    status = 0
    for evals_dir in dirs:
        label = evals_dir.relative_to(root) if evals_dir.is_relative_to(root) else evals_dir
        if not is_compiled_suite(evals_dir):
            print(f"ERROR  {label}: no cases/ folder to compile", file=sys.stderr)
            status = 1
            continue
        try:
            if args.check:
                cases = len(compile_suite(evals_dir)["eval_cases"])
                print(f"ok     {label} ({cases} cases)")
            else:
                changed = write(evals_dir)
                print(f"{'wrote' if changed else 'same':<6} {label}/{OUTPUT_FILE}")
        except SpecError as err:
            print(f"ERROR  {err}", file=sys.stderr)
            status = 1
    return status


if __name__ == "__main__":
    sys.exit(main())
