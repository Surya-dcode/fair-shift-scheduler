"""Command line: fairshift solve | check | explain."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from . import __version__
from .checker import check_schedule
from .config import ConfigError, Problem, load_config
from .explain import explain
from .fairness import capacity
from .report import write_outputs
from .solver import solve

EXIT_OK = 0
EXIT_CONFIG = 1
EXIT_INFEASIBLE = 2
EXIT_NO_SOLUTION = 3


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="fairshift", description="Build fair weekly shift schedules.")
    p.add_argument("--version", action="version", version=f"fairshift {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("solve", help="build a schedule and write CSV, summary and HTML")
    s.add_argument("config")
    s.add_argument("--out", default="out", help="output folder (default: out)")
    s.add_argument("--time-limit", type=float, default=10.0, help="seconds (default: 10)")
    s.add_argument("--seed", type=int, default=0, help="random seed (default: 0)")
    s.add_argument(
        "--workers",
        type=int,
        default=1,
        help="solver threads (default: 1, which makes results repeatable)",
    )

    c = sub.add_parser("check", help="validate the config without solving")
    c.add_argument("config")

    e = sub.add_parser("explain", help="explain why no schedule exists")
    e.add_argument("config")
    e.add_argument("--time-limit", type=float, default=10.0, help="seconds per solver call (default: 10)")
    return p


def _load(path: str) -> Problem | None:
    try:
        problem = load_config(path)
    except ConfigError as exc:
        print(f"Config errors in {path}:", file=sys.stderr)
        for msg in exc.messages:
            print(f"  - {msg}", file=sys.stderr)
        return None
    for w in problem.warnings:
        print(f"warning: {w}", file=sys.stderr)
    return problem


def cmd_check(args: argparse.Namespace) -> int:
    problem = _load(args.config)
    if problem is None:
        return EXIT_CONFIG
    need = sum(s.duration * s.headcount for s in problem.shifts) / 60
    can = sum(capacity(problem, p, "hours") for p in problem.people)
    print(f"{args.config}: OK")
    print(f"  {len(problem.people)} people, {len(problem.shifts)} shifts, types: {', '.join(problem.shift_types)}")
    print(f"  demand {need:g} person-hours, rough capacity {can:.0f} person-hours")
    short = []
    for s in problem.shifts:
        n = sum(1 for p in problem.people if problem.static_reason(p, s) is None)
        if n < s.headcount:
            short.append(f"{s.label} needs {s.headcount}, only {n} available")
    for msg in short:
        print(f"  warning: {msg}")
    if short:
        print("  Run `fairshift explain` for details.")
    return EXIT_OK


def cmd_solve(args: argparse.Namespace) -> int:
    problem = _load(args.config)
    if problem is None:
        return EXIT_CONFIG
    result = solve(problem, time_limit=args.time_limit, seed=args.seed, workers=args.workers)
    if result.status == "infeasible":
        print("No schedule meets every hard rule. Analysis:\n")
        print(explain(problem, time_limit=args.time_limit).to_text())
        return EXIT_INFEASIBLE
    if not result.found:
        print(
            f"No schedule found within {args.time_limit:g} s (status: {result.status}). "
            "Try a longer --time-limit, or run `fairshift explain`."
        )
        return EXIT_NO_SOLUTION
    violations = check_schedule(problem, result.assignments)
    paths = write_outputs(problem, result, args.out, violations)
    print(paths["report"].read_text(encoding="utf-8"), end="")
    print("\nWrote " + ", ".join(str(p) for p in paths.values()))
    return EXIT_OK if not violations else EXIT_NO_SOLUTION


def cmd_explain(args: argparse.Namespace) -> int:
    problem = _load(args.config)
    if problem is None:
        return EXIT_CONFIG
    report = explain(problem, time_limit=args.time_limit)
    print(report.to_text())
    return EXIT_OK if report.feasible else EXIT_INFEASIBLE


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    handler = {"solve": cmd_solve, "check": cmd_check, "explain": cmd_explain}[args.command]
    return handler(args)


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
