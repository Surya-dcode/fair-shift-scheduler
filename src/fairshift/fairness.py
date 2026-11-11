"""Fair shares and fairness numbers.

Fairness here is relative to what each person can actually work. Someone who
is in class most mornings should not count as "under-scheduled" because they
did not get as many early shifts as a person who is free all week.

For each metric (total hours, and the count of each balanced shift type) every
person gets a capacity: the most they could take on their own, given their
availability, max hours and the overnight limits. The week's demand for that
metric is then split in proportion to capacity. That split is the person's
fair share. The solver minimizes the spread of (actual - fair share).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from .config import Person, Problem, Shift

HOURS = "hours"


def eligible(problem: Problem, person: Person, shift: Shift) -> bool:
    return problem.static_reason(person, shift) is None


def capacity(problem: Problem, person: Person, metric: str) -> float:
    """Upper estimate of how much of `metric` this person could take in the week.

    For hours this is in hours, for a shift type it is a number of shifts.
    """
    shifts = [s for s in problem.shifts if eligible(problem, person, s)]
    per_day = problem.rules.max_shifts_per_day
    if metric == HOURS:
        by_day: dict[int, list[int]] = defaultdict(list)
        for s in shifts:
            by_day[s.day].append(s.duration)
        minutes = sum(sum(sorted(d, reverse=True)[:per_day]) for d in by_day.values())
        return min(minutes, person.max_minutes) / 60

    if metric in person.avoids_types:
        return 0.0  # they asked not to work this type, so no share of it is owed to them
    typed = [s for s in shifts if s.type == metric]
    days = sorted({s.day for s in typed})
    count = sum(min(per_day, sum(1 for s in typed if s.day == d)) for d in days)
    if metric in problem.rules.overnight_types:
        if problem.rules.no_consecutive_overnights:
            picked, last = 0, None
            for d in days:  # greedy picks the most non-adjacent days
                if last is None or d - last > 1:
                    picked, last = picked + 1, d
            count = min(count, picked)
        if problem.rules.max_overnights_per_week is not None:
            count = min(count, problem.rules.max_overnights_per_week)
    if typed:
        shortest = min(s.duration for s in typed)
        count = min(count, person.max_minutes // shortest)
    return float(count)


def demand(problem: Problem, metric: str) -> float:
    if metric == HOURS:
        return sum(s.duration * s.headcount for s in problem.shifts) / 60
    return float(sum(s.headcount for s in problem.shifts if s.type == metric))


def metrics(problem: Problem) -> list[str]:
    types = {s.type for s in problem.shifts}
    return [HOURS] + [t for t in problem.fairness.balance_types if t in types]


def fair_shares(problem: Problem) -> dict[str, dict[str, float]]:
    """metric -> person -> fair share (hours or shifts)."""
    out: dict[str, dict[str, float]] = {}
    for metric in metrics(problem):
        caps = {p.name: capacity(problem, p, metric) for p in problem.people}
        total_cap = sum(caps.values())
        need = demand(problem, metric)
        out[metric] = {name: (need * cap / total_cap if total_cap else 0.0) for name, cap in caps.items()}
    return out


def gini(values: list[float]) -> float:
    """Gini coefficient: 0 means everyone equal, values near 1 mean very unequal."""
    vals = [v for v in values if v >= 0]
    n = len(vals)
    mean = sum(vals) / n if n else 0
    if n == 0 or mean == 0:
        return 0.0
    diff = sum(abs(a - b) for a in vals for b in vals)
    return diff / (2 * n * n * mean)


@dataclass
class MetricReport:
    metric: str
    unit: str
    actual: dict[str, float]
    share: dict[str, float]

    @property
    def people(self) -> list[str]:
        """People who could take part in this metric (fair share above zero)."""
        return [n for n, s in self.share.items() if s > 1e-9]

    @property
    def min(self) -> float:
        return min((self.actual[n] for n in self.people), default=0.0)

    @property
    def max(self) -> float:
        return max((self.actual[n] for n in self.people), default=0.0)

    @property
    def spread(self) -> float:
        return self.max - self.min

    def ratio(self, name: str) -> float:
        share = self.share[name]
        return self.actual[name] / share if share > 1e-9 else 0.0

    @property
    def deviation_spread(self) -> float:
        """Spread of (actual - fair share). Zero means everyone got exactly their share."""
        devs = [self.actual[n] - self.share[n] for n in self.people]
        return max(devs) - min(devs) if devs else 0.0

    @property
    def ratio_min(self) -> float:
        return min((self.ratio(n) for n in self.people), default=0.0)

    @property
    def ratio_max(self) -> float:
        return max((self.ratio(n) for n in self.people), default=0.0)

    @property
    def gini_raw(self) -> float:
        return gini([self.actual[n] for n in self.people])

    @property
    def gini_normalized(self) -> float:
        return gini([self.ratio(n) for n in self.people])

    def as_dict(self) -> dict:
        r = 2
        return {
            "metric": self.metric,
            "unit": self.unit,
            "min": round(self.min, r),
            "max": round(self.max, r),
            "spread": round(self.spread, r),
            "deviation_spread": round(self.deviation_spread, r),
            "share_ratio_min": round(self.ratio_min, r),
            "share_ratio_max": round(self.ratio_max, r),
            "gini": round(self.gini_raw, 3),
            "gini_normalized": round(self.gini_normalized, 3),
            "people": {
                n: {"actual": round(self.actual[n], r), "fair_share": round(self.share[n], r)} for n in self.actual
            },
        }


def fairness_report(problem: Problem, assignments: dict[str, list[str]]) -> list[MetricReport]:
    shares = fair_shares(problem)
    reports = []
    for metric in metrics(problem):
        actual = {p.name: 0.0 for p in problem.people}
        for s in problem.shifts:
            for name in assignments.get(s.id, []):
                if metric == HOURS:
                    actual[name] += s.duration / 60
                elif s.type == metric:
                    actual[name] += 1
        unit = "hours" if metric == HOURS else "shifts"
        reports.append(MetricReport(metric, unit, actual, shares[metric]))
    return reports
