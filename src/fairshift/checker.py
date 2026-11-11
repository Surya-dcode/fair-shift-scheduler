"""Check a finished schedule against every hard rule.

This module does not use the solver model. It reads the schedule as plain
data and tests each rule directly, so it can catch a bug in the model.
"""

from __future__ import annotations

import itertools
from collections import Counter, defaultdict

from .config import Problem, Shift, fmt_hours


def check_schedule(problem: Problem, assignments: dict[str, list[str]]) -> list[str]:
    """Return one line per broken hard rule. An empty list means the schedule is valid."""
    out: list[str] = []
    out += check_coverage(problem, assignments)
    out += check_roles(problem, assignments)
    out += check_availability(problem, assignments)
    out += check_overlap(problem, assignments)
    out += check_rest(problem, assignments)
    out += check_consecutive_overnights(problem, assignments)
    out += check_max_overnights(problem, assignments)
    out += check_max_per_day(problem, assignments)
    out += check_max_hours(problem, assignments)
    return out


def shifts_by_person(problem: Problem, assignments: dict[str, list[str]]) -> dict[str, list[Shift]]:
    by_id = {s.id: s for s in problem.shifts}
    out: dict[str, list[Shift]] = defaultdict(list)
    for sid, names in assignments.items():
        for name in names:
            out[name].append(by_id[sid])
    for shifts in out.values():
        shifts.sort(key=lambda s: (s.start, s.end))
    return out


def check_coverage(problem: Problem, assignments: dict[str, list[str]]) -> list[str]:
    out = []
    known_people = {p.name for p in problem.people}
    known_shifts = {s.id for s in problem.shifts}
    for sid in assignments:
        if sid not in known_shifts:
            out.append(f"coverage: unknown shift '{sid}' in schedule")
    for s in problem.shifts:
        names = assignments.get(s.id, [])
        if len(names) != s.headcount:
            out.append(f"coverage: {s.label} has {len(names)} people, needs exactly {s.headcount}")
        for name, n in Counter(names).items():
            if n > 1:
                out.append(f"coverage: {name} is listed {n} times on {s.label}")
            if name not in known_people:
                out.append(f"coverage: unknown person '{name}' on {s.label}")
    return out


def check_roles(problem: Problem, assignments: dict[str, list[str]]) -> list[str]:
    out = []
    roles = {p.name: p.roles for p in problem.people}
    for s in problem.shifts:
        names = assignments.get(s.id, [])
        for role, need in s.roles:
            have = sum(1 for n in names if role in roles.get(n, ()))
            if have < need:
                out.append(f"roles: {s.label} has {have} with role '{role}', needs {need}")
    return out


def check_availability(problem: Problem, assignments: dict[str, list[str]]) -> list[str]:
    out = []
    for name, shifts in shifts_by_person(problem, assignments).items():
        person = next((p for p in problem.people if p.name == name), None)
        if person is None:
            continue
        for s in shifts:
            for block in person.blocked:
                if block.start < s.end and s.start < block.end:
                    out.append(f"availability: {name} works {s.label} but is blocked by {block.label}")
            if person.available is not None:
                inside = any(w.start <= s.start and s.end <= w.end for w in person.available)
                if not inside:
                    out.append(f"availability: {name} works {s.label} outside their available hours")
    return out


def check_overlap(problem: Problem, assignments: dict[str, list[str]]) -> list[str]:
    out = []
    for name, shifts in shifts_by_person(problem, assignments).items():
        for i, a in enumerate(shifts):
            for b in shifts[i + 1 :]:
                if a.start < b.end and b.start < a.end:
                    out.append(f"overlap: {name} works {a.label} and {b.label}, which overlap")
    return out


def check_rest(problem: Problem, assignments: dict[str, list[str]]) -> list[str]:
    rest = problem.rules.min_rest_hours * 60
    if rest <= 0:
        return []
    out = []
    for name, shifts in shifts_by_person(problem, assignments).items():
        for a, b in itertools.pairwise(shifts):
            gap = b.start - a.end
            if 0 <= gap < rest:
                out.append(
                    f"rest: {name} has {fmt_hours(gap)} h between {a.label} and {b.label}, needs {fmt_hours(rest)} h"
                )
    return out


def check_consecutive_overnights(problem: Problem, assignments: dict[str, list[str]]) -> list[str]:
    if not problem.rules.no_consecutive_overnights:
        return []
    out = []
    night_types = set(problem.rules.overnight_types)
    for name, shifts in shifts_by_person(problem, assignments).items():
        nights = sorted({s.day for s in shifts if s.type in night_types})
        for d1, d2 in itertools.pairwise(nights):
            if d2 - d1 == 1:
                out.append(f"overnights: {name} works overnights on consecutive nights (days {d1} and {d2})")
    return out


def check_max_overnights(problem: Problem, assignments: dict[str, list[str]]) -> list[str]:
    cap = problem.rules.max_overnights_per_week
    if cap is None:
        return []
    out = []
    night_types = set(problem.rules.overnight_types)
    for name, shifts in shifts_by_person(problem, assignments).items():
        n = sum(1 for s in shifts if s.type in night_types)
        if n > cap:
            out.append(f"overnights: {name} works {n} overnights, the limit is {cap}")
    return out


def check_max_per_day(problem: Problem, assignments: dict[str, list[str]]) -> list[str]:
    cap = problem.rules.max_shifts_per_day
    out = []
    for name, shifts in shifts_by_person(problem, assignments).items():
        for day, n in Counter(s.day for s in shifts).items():
            if n > cap:
                out.append(f"per day: {name} works {n} shifts starting on day {day}, the limit is {cap}")
    return out


def check_max_hours(problem: Problem, assignments: dict[str, list[str]]) -> list[str]:
    out = []
    limits = {p.name: p.max_minutes for p in problem.people}
    for name, shifts in shifts_by_person(problem, assignments).items():
        total = sum(s.end - s.start for s in shifts)
        if name in limits and total > limits[name]:
            out.append(f"max hours: {name} works {fmt_hours(total)} h, the limit is {fmt_hours(limits[name])} h")
    return out
