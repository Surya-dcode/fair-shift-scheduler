"""Say why no schedule exists, in terms a scheduler can act on.

Three passes, from cheapest to most detailed:

1. Static check per shift: who could ever work it, given availability, roles
   and max hours.
2. Relaxation: keep every rule, but let coverage fall short. The shifts that
   stay short are the ones that cannot be filled. For each one we list who is
   available and which rule stops each of the others in the best attempt.
3. Conflict set: each requirement gets an assumption literal and CP-SAT
   returns a set that cannot hold together, which we shrink until it is minimal.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from . import rules as R
from .checker import shifts_by_person
from .config import Problem, Shift, fmt_hours
from .fairness import capacity
from .solver import Requirement, conflicting_requirements, solve_relaxed


@dataclass
class ShiftIssue:
    shift_id: str
    label: str
    needed: int
    possible: int
    role: str | None = None
    can_work: list[str] = field(default_factory=list)
    unavailable: list[tuple[str, str]] = field(default_factory=list)
    blocked_by_rules: list[tuple[str, str]] = field(default_factory=list)
    rules_named: list[str] = field(default_factory=list)

    @property
    def headline(self) -> str:
        who = "person" if self.needed == 1 else "people"
        need = f"{self.label} needs {self.needed} {who}"
        if self.role:
            need += f" with role '{self.role}'"
        count = "nobody" if self.possible == 0 else f"only {self.possible}"
        verb = "is" if self.possible <= 1 else "are"
        if self.rules_named:
            rules = _join([f"the {r}" for r in self.rules_named])
            return f"{need}; {count} {verb} available and allowed after {rules}."
        return f"{need}; {count} {verb} available."


@dataclass
class Explanation:
    feasible: bool
    issues: list[ShiftIssue] = field(default_factory=list)
    conflict: list[Requirement] = field(default_factory=list)
    capacity_note: str | None = None

    def to_text(self) -> str:
        if self.feasible:
            return "A schedule exists that meets every hard rule. Run `fairshift solve` to build it."
        lines = ["No schedule meets every hard rule.", ""]
        if self.capacity_note:
            lines += [self.capacity_note, ""]
        if self.issues:
            lines.append("Shifts that cannot be filled")
            for issue in self.issues:
                lines.append(f"  - {issue.headline}")
                if issue.can_work:
                    lines.append(f"      can work it: {', '.join(issue.can_work)}")
                if issue.unavailable:
                    lines.append("      not available: " + "; ".join(f"{n} ({r})" for n, r in issue.unavailable))
                if issue.blocked_by_rules:
                    stopped = "; ".join(f"{n} ({r})" for n, r in issue.blocked_by_rules)
                    lines.append(f"      stopped by a rule: {stopped}")
            lines.append("")
        if self.conflict:
            lines.append("Smallest set of requirements that cannot all hold")
            lines += [f"  - {req.text}" for req in self.conflict]
            lines.append("")
        lines.append(
            "To fix it, make one more person available for a listed shift, lower its headcount, "
            "or relax one of the listed rules."
        )
        return "\n".join(lines)


def _join(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def explain(problem: Problem, time_limit: float = 10.0) -> Explanation:
    relaxed = solve_relaxed(problem, time_limit=time_limit)
    if relaxed is None:
        return Explanation(feasible=False, capacity_note="The solver could not finish the analysis in time.")
    assignments, shortfall, role_shortfall = relaxed
    if not shortfall and not role_shortfall:
        return Explanation(feasible=True)

    by_person = shifts_by_person(problem, assignments)
    issues = []
    for s in problem.shifts:
        if s.id in shortfall:
            issues.append(_issue(problem, s, assignments, by_person, None))
        for role, _ in s.roles:
            if (s.id, role) in role_shortfall:
                issues.append(_issue(problem, s, assignments, by_person, role))

    conflict = conflicting_requirements(problem, time_limit=time_limit) or []
    return Explanation(feasible=False, issues=issues, conflict=conflict, capacity_note=_capacity_note(problem))


def _capacity_note(problem: Problem) -> str | None:
    need = sum(s.duration * s.headcount for s in problem.shifts) / 60
    can = sum(capacity(problem, p, "hours") for p in problem.people)
    if can < need:
        return (
            f"The week needs {need:.0f} person-hours, but the team can give at most about {can:.0f} "
            "(max hours and availability combined)."
        )
    return None


def _issue(
    problem: Problem,
    s: Shift,
    assignments: dict[str, list[str]],
    by_person: dict[str, list[Shift]],
    role: str | None,
) -> ShiftIssue:
    assigned = assignments.get(s.id, [])
    if role is None:
        needed, possible = s.headcount, len(assigned)
        candidates = problem.people
    else:
        needed = dict(s.roles)[role]
        possible = sum(1 for n in assigned if role in problem.person(n).roles)
        candidates = [p for p in problem.people if role in p.roles]

    issue = ShiftIssue(s.id, s.label, needed, possible, role=role)
    named: list[str] = []
    for p in candidates:
        reason = problem.static_reason(p, s)
        if reason:
            issue.unavailable.append((p.name, reason))
            continue
        if p.name in assigned:
            issue.can_work.append(p.name)
            continue
        rule, why = _rule_block(problem, p.name, s, by_person.get(p.name, []))
        if rule is None:
            # Free in the best attempt, but taking this shift would leave another uncovered.
            issue.can_work.append(p.name)
            continue
        issue.blocked_by_rules.append((p.name, why))
        text = R.rule_text(problem, rule)
        if text not in named:
            named.append(text)
    issue.rules_named = named
    if role is None and not named:
        issue.possible = len(issue.can_work)
    return issue


def _rule_block(problem: Problem, name: str, s: Shift, mine: list[Shift]) -> tuple[str | None, str]:
    """Which rule stops `name` from also taking shift `s`, given their other shifts."""
    for other in mine:
        rule = R.pair_rule(problem, s, other)
        if rule == R.OVERLAP:
            return rule, f"works {other.label}, which overlaps"
        if rule == R.REST:
            return rule, f"works {other.label}; needs {fmt_hours(problem.rules.min_rest_hours * 60)} h rest"
        if rule == R.CONSECUTIVE_OVERNIGHTS:
            return rule, f"works {other.label}; no back-to-back overnights"
    person = problem.person(name)
    hours = sum(o.duration for o in mine)
    if hours + s.duration > person.max_minutes:
        return R.MAX_HOURS, f"already at {fmt_hours(hours)} of max {fmt_hours(person.max_minutes)} h"
    cap = problem.rules.max_overnights_per_week
    if cap is not None and problem.is_overnight(s):
        nights = sum(1 for o in mine if problem.is_overnight(o))
        if nights >= cap:
            return R.MAX_OVERNIGHTS, f"already has {nights} overnights"
    same_day = sum(1 for o in mine if o.day == s.day)
    if same_day >= problem.rules.max_shifts_per_day:
        return R.MAX_PER_DAY, f"already works {same_day} shift(s) that day"
    return None, ""
