"""Plain-English rule names and the pairwise shift conflicts the rules imply."""

from __future__ import annotations

from collections.abc import Iterator

from .config import Problem, Shift, fmt_hours

OVERLAP = "overlap"
REST = "rest"
CONSECUTIVE_OVERNIGHTS = "consecutive_overnights"
MAX_OVERNIGHTS = "max_overnights"
MAX_PER_DAY = "max_per_day"
MAX_HOURS = "max_hours"


def rule_text(problem: Problem, rule: str) -> str:
    """Short name of a rule, used in sentences like 'allowed after the rest rule'."""
    r = problem.rules
    return {
        OVERLAP: "one-shift-at-a-time rule",
        REST: f"{fmt_hours(r.min_rest_hours * 60)} h rest rule",
        CONSECUTIVE_OVERNIGHTS: "no back-to-back overnights rule",
        MAX_OVERNIGHTS: f"max {r.max_overnights_per_week} overnights per week rule",
        MAX_PER_DAY: f"max {r.max_shifts_per_day} shift(s) per day rule",
        MAX_HOURS: "max hours rule",
    }[rule]


def pair_rule(problem: Problem, a: Shift, b: Shift) -> str | None:
    """Return the rule that stops one person from working both shifts, if any."""
    first, second = (a, b) if (a.start, a.end) <= (b.start, b.end) else (b, a)
    if first.start < second.end and second.start < first.end:
        return OVERLAP
    rest = round(problem.rules.min_rest_hours * 60)
    if rest > 0 and second.start - first.end < rest:
        return REST
    if (
        problem.rules.no_consecutive_overnights
        and problem.is_overnight(first)
        and problem.is_overnight(second)
        and abs(first.day - second.day) == 1
    ):
        return CONSECUTIVE_OVERNIGHTS
    return None


def conflicting_pairs(problem: Problem) -> Iterator[tuple[int, int, str]]:
    """Yield (i, j, rule) for every pair of shifts no one person may work together."""
    shifts = problem.shifts
    for i in range(len(shifts)):
        for j in range(i + 1, len(shifts)):
            rule = pair_rule(problem, shifts[i], shifts[j])
            if rule is not None:
                yield i, j, rule
