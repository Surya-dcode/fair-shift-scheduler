"""Write the schedule, per-person summary, fairness report and HTML calendar."""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass
from pathlib import Path

from .config import DAY_NAMES, Problem, clock
from .fairness import HOURS, MetricReport, fairness_report
from .html_calendar import render_html
from .solver import SolveResult


@dataclass
class PersonSummary:
    name: str
    hours: float
    max_hours: float
    min_hours: float
    fair_share_hours: float
    counts: dict[str, int]
    preferred: int
    avoided: int
    shifts: list[str]

    @property
    def total_shifts(self) -> int:
        return sum(self.counts.values())


def person_summaries(problem: Problem, assignments: dict[str, list[str]]) -> list[PersonSummary]:
    reports = {r.metric: r for r in fairness_report(problem, assignments)}
    hours_report = reports[HOURS]
    out = []
    for p in problem.people:
        mine = [s for s in problem.shifts if p.name in assignments.get(s.id, [])]
        counts = {t: sum(1 for s in mine if s.type == t) for t in problem.shift_types}
        preferred = sum(1 for s in mine if p.preference_score(s) > 0)
        avoided = sum(1 for s in mine if s.type in p.avoids_types or s.weekday in p.avoids_days)
        out.append(
            PersonSummary(
                name=p.name,
                hours=sum(s.duration for s in mine) / 60,
                max_hours=p.max_minutes / 60,
                min_hours=p.min_minutes / 60,
                fair_share_hours=hours_report.share[p.name],
                counts=counts,
                preferred=preferred,
                avoided=avoided,
                shifts=[s.label for s in mine],
            )
        )
    return out


def preference_totals(problem: Problem, assignments: dict[str, list[str]]) -> dict[str, int]:
    """Count preferred and avoided assignments, and how many preferred slots were possible."""
    preferred = avoided = 0
    for s in problem.shifts:
        for name in assignments.get(s.id, []):
            p = problem.person(name)
            preferred += p.preference_score(s) > 0
            avoided += s.type in p.avoids_types or s.weekday in p.avoids_days
    with_prefs = sum(1 for p in problem.people if p.prefers_types or p.prefers_days)
    with_avoids = sum(1 for p in problem.people if p.avoids_types or p.avoids_days)
    return {
        "preferred_assignments": preferred,
        "avoided_assignments": avoided,
        "people_with_preferences": with_prefs,
        "people_with_avoids": with_avoids,
    }


def write_schedule_csv(problem: Problem, assignments: dict[str, list[str]], path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["shift_id", "day", "date", "start", "end", "type", "hours", "person"])
        for s in problem.shifts:
            for name in assignments.get(s.id, []):
                w.writerow(
                    [
                        s.id,
                        DAY_NAMES[s.weekday],
                        s.date.isoformat() if s.date else "",
                        clock(s.start),
                        clock(s.end),
                        s.type,
                        f"{s.duration / 60:g}",
                        name,
                    ]
                )


def write_summary_csv(problem: Problem, summaries: list[PersonSummary], path: Path) -> None:
    types = problem.shift_types
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(
            ["person", "hours", "fair_share_hours", "max_hours", "min_hours", "shifts", *types, "preferred", "avoided"]
        )
        for s in summaries:
            w.writerow(
                [
                    s.name,
                    f"{s.hours:g}",
                    f"{s.fair_share_hours:.1f}",
                    f"{s.max_hours:g}",
                    f"{s.min_hours:g}",
                    s.total_shifts,
                ]
                + [s.counts[t] for t in types]
                + [s.preferred, s.avoided]
            )


def _unit(unit: str, value: float) -> str:
    return unit[:-1] if abs(value - 1) < 1e-9 and unit.endswith("s") else unit


def render_text(
    problem: Problem,
    result: SolveResult,
    summaries: list[PersonSummary],
    reports: list[MetricReport],
    violations: list[str],
) -> str:
    types = problem.shift_types
    lines = [f"{problem.name}", ""]
    status = {
        "optimal": "optimal (proven best for the given weights)",
        "feasible": "feasible (best found within the time limit, not proven optimal)",
    }.get(result.status, result.status)
    lines.append(f"Status: {status}.")
    lines.append(
        f"{len(problem.people)} people, {len(problem.shifts)} shifts, "
        f"{sum(s.headcount for s in problem.shifts)} slots, "
        f"{sum(s.duration * s.headcount for s in problem.shifts) / 60:g} person-hours."
    )
    lines.append("Hard rules: all met." if not violations else f"Hard rules: {len(violations)} broken (see below).")
    lines.append("")

    lines.append("Schedule")
    width = max(len(s.label) for s in problem.shifts)
    for s in problem.shifts:
        names = ", ".join(result.assignments.get(s.id, [])) or "-"
        lines.append(f"  {s.label:<{width}}  {s.time_range}  {names}")
    lines.append("")

    lines.append("People")
    name_w = max(4, *(len(s.name) for s in summaries))
    header = f"  {'name':<{name_w}}  hours  share   max  " + "  ".join(f"{t:>{max(len(t), 3)}}" for t in types)
    header += "  pref  avoid"
    lines.append(header)
    for s in summaries:
        row = f"  {s.name:<{name_w}}  {s.hours:>5g}  {s.fair_share_hours:>5.1f}  {s.max_hours:>4g}  "
        row += "  ".join(f"{s.counts[t]:>{max(len(t), 3)}}" for t in types)
        row += f"  {s.preferred:>4}  {s.avoided:>5}"
        lines.append(row)
    lines.append("")

    lines.append("Fairness (people who can work the metric; share = fair share given availability)")
    for r in reports:
        lines.append(
            f"  {r.metric:<10} min {r.min:g}, max {r.max:g}, spread {r.spread:g} {_unit(r.unit, r.spread)}; "
            f"actual/share {r.ratio_min:.2f} to {r.ratio_max:.2f}; "
            f"spread from share {r.deviation_spread:.1f}; Gini {r.gini_raw:.3f} ({r.gini_normalized:.3f} normalized)"
        )
    totals = preference_totals(problem, result.assignments)
    lines.append(
        f"  preferences: {totals['preferred_assignments']} preferred assignments, "
        f"{totals['avoided_assignments']} avoided assignments"
    )
    if violations:
        lines += ["", "Broken hard rules"] + [f"  - {v}" for v in violations]
    return "\n".join(lines) + "\n"


def write_outputs(problem: Problem, result: SolveResult, out_dir: str | Path, violations: list[str]) -> dict[str, Path]:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    summaries = person_summaries(problem, result.assignments)
    reports = fairness_report(problem, result.assignments)
    paths = {
        "schedule": out / "schedule.csv",
        "summary": out / "summary.csv",
        "fairness": out / "fairness.json",
        "report": out / "report.txt",
        "html": out / "schedule.html",
    }
    write_schedule_csv(problem, result.assignments, paths["schedule"])
    write_summary_csv(problem, summaries, paths["summary"])
    fairness = {
        "status": result.status,
        "metrics": [r.as_dict() for r in reports],
        "preferences": preference_totals(problem, result.assignments),
        "hard_rule_violations": violations,
    }
    paths["fairness"].write_text(json.dumps(fairness, indent=2) + "\n", encoding="utf-8")
    text = render_text(problem, result, summaries, reports, violations)
    paths["report"].write_text(text, encoding="utf-8")
    paths["html"].write_text(render_html(problem, result, summaries, reports), encoding="utf-8")
    return paths
