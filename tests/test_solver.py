from __future__ import annotations

import itertools

from fairshift import check_schedule, solve
from fairshift.checker import shifts_by_person
from fairshift.fairness import fairness_report
from fairshift.report import person_summaries

from .conftest import balanced_config, problem_from


def test_example_meets_every_hard_rule(example_problem, example_result):
    assert check_schedule(example_problem, example_result.assignments) == []


def test_example_rules_spot_checks(example_problem, example_result):
    """A few rules re-checked here by hand, separate from both the model and the checker."""
    p, a = example_problem, example_result.assignments
    for shift in p.shifts:
        assert len(a[shift.id]) == shift.headcount
        if shift.type == "overnight":
            assert any("senior" in p.person(n).roles for n in a[shift.id])
    for name, shifts in shifts_by_person(p, a).items():
        nights = [s.day for s in shifts if s.type == "overnight"]
        assert len(nights) <= 2
        assert all(b - a_ > 1 for a_, b in itertools.pairwise(nights))
        for first, second in itertools.pairwise(shifts):
            assert second.start - first.end >= 8 * 60, (name, first.id, second.id)
        assert sum(s.duration for s in shifts) <= p.person(name).max_minutes
    # Imani is only free on weekends and weekday nights.
    imani = {s.id for s in shifts_by_person(p, a)["Imani"]}
    assert not any(sid.endswith("early") and sid[:3] in {"Mon", "Tue", "Wed", "Thu", "Fri"} for sid in imani)


def test_balanced_instance_spreads_stay_small():
    p = problem_from(balanced_config())
    result = solve(p, time_limit=5)
    assert check_schedule(p, result.assignments) == []
    reports = {r.metric: r for r in fairness_report(p, result.assignments)}
    # 14 eight-hour shifts over 4 identical people: 3 or 4 shifts each.
    assert reports["hours"].spread <= 8
    assert reports["early"].spread <= 1
    assert reports["overnight"].spread <= 1


def test_less_availability_is_not_counted_as_unfair():
    cfg = balanced_config()
    # Di is free only on weekends.
    cfg["people"][3]["available"] = [{"days": ["Sat", "Sun"], "start": "00:00", "end": "24:00"}]
    p = problem_from(cfg)
    result = solve(p, time_limit=5)
    assert check_schedule(p, result.assignments) == []
    hours = next(r for r in fairness_report(p, result.assignments) if r.metric == "hours")
    assert hours.share["Di"] < hours.share["Ada"]
    # Everyone lands within one shift of their fair share.
    for name in hours.people:
        assert abs(hours.actual[name] - hours.share[name]) <= 8, name


def _one_day(prefs: dict[str, dict]) -> dict:
    return {
        "rules": {"max_shifts_per_day": 1},
        "shifts": [
            {"day": "Mon", "type": "early", "start": "07:00", "end": "15:00"},
            {"day": "Mon", "type": "evening", "start": "15:00", "end": "23:00"},
        ],
        "people": [{"name": n, "max_hours": 8, **pref} for n, pref in prefs.items()],
    }


def test_preferences_are_honored_when_free():
    p = problem_from(_one_day({"Ana": {"prefers": {"types": ["evening"]}}, "Ben": {}}))
    assert solve(p, time_limit=2).assignments == {"Mon-early": ["Ben"], "Mon-evening": ["Ana"]}
    p = problem_from(_one_day({"Ana": {"prefers": {"types": ["early"]}}, "Ben": {}}))
    assert solve(p, time_limit=2).assignments == {"Mon-early": ["Ana"], "Mon-evening": ["Ben"]}


def test_avoided_day_and_type_are_honored_when_free():
    p = problem_from(_one_day({"Ana": {}, "Ben": {"avoids": {"types": ["evening"]}}}))
    assert solve(p, time_limit=2).assignments["Mon-evening"] == ["Ana"]


def test_example_honors_avoids(example_problem, example_result):
    summary = {s.name: s for s in person_summaries(example_problem, example_result.assignments)}
    assert summary["Greta"].counts["overnight"] == 0  # Greta avoids overnights
    assert summary["Kavya"].counts["early"] == 0  # Kavya avoids early shifts


def test_previous_week_is_kept_when_free():
    cfg = _one_day({"Ana": {}, "Ben": {}})
    cfg["previous_week"] = [{"person": "Ben", "day": "Mon", "type": "evening"}]
    p = problem_from(cfg)
    assert solve(p, time_limit=2).assignments["Mon-evening"] == ["Ben"]


def test_min_hours_is_met_when_possible():
    cfg = balanced_config(people=3)
    cfg["people"][0]["min_hours"] = 40
    p = problem_from(cfg)
    result = solve(p, time_limit=5)
    hours = {s.name: s.hours for s in person_summaries(p, result.assignments)}
    assert hours["Ada"] >= 40


def test_results_are_deterministic_with_fixed_seed(example_problem):
    first = solve(example_problem, time_limit=2, seed=7, workers=1)
    second = solve(example_problem, time_limit=2, seed=7, workers=1)
    assert first.found
    assert first.assignments == second.assignments
    assert first.objective == second.objective


def test_infeasible_status():
    cfg = _one_day({"Ana": {}})
    p = problem_from(cfg)
    assert solve(p, time_limit=2).status == "infeasible"
