from __future__ import annotations

from fairshift import explain, load_config

from .conftest import EXAMPLES, problem_from


def _block(day: str, start: str, end: str) -> dict:
    return {"day": day, "start": start, "end": end, "label": "class"}


def test_rule_based_infeasibility_names_the_shift_and_rules():
    p = load_config(EXAMPLES / "infeasible_week.yaml")
    report = explain(p, time_limit=5)
    assert not report.feasible
    assert [i.shift_id for i in report.issues] == ["Tue-overnight"]
    issue = report.issues[0]
    assert issue.headline.startswith("Tue overnight needs 2 people; only 1 is available and allowed after")
    assert "rest rule" in issue.headline
    assert "back-to-back overnights" in issue.headline
    assert {n for n, _ in issue.unavailable} == {"Cleo", "Eli"}
    kinds = {r.kind for r in report.conflict}
    assert {"coverage", "rest", "consecutive_overnights"} <= kinds
    text = report.to_text()
    assert "Tue overnight needs 2 people" in text
    assert "Smallest set of requirements that cannot all hold" in text


def test_availability_infeasibility_names_blocked_people():
    days = ["Mon", "Tue", "Wed"]
    cfg = {
        "shifts": [{"days": days, "type": "overnight", "start": "23:00", "end": "07:00", "headcount": 2}],
        "rules": {"no_consecutive_overnights": False},
        "people": [
            {"name": "Ana", "max_hours": 40},
            {"name": "Ben", "max_hours": 40, "blocked": [_block("Tue", "20:00", "23:30")]},
            {"name": "Cleo", "max_hours": 40, "blocked": [_block("Wed", "05:00", "09:00")]},
        ],
    }
    report = explain(problem_from(cfg), time_limit=5)
    assert not report.feasible
    assert [i.shift_id for i in report.issues] == ["Tue-overnight"]
    issue = report.issues[0]
    assert issue.headline == "Tue overnight needs 2 people; only 1 is available."
    assert issue.can_work == ["Ana"]
    assert dict(issue.unavailable) == {
        "Ben": "blocked by class, Tue 20:00-23:30",
        "Cleo": "blocked by class, Wed 05:00-09:00",
    }
    assert [r.text for r in report.conflict] == ["Tue overnight needs 2 people"]


def test_missing_role_is_reported():
    cfg = {
        "shifts": [
            {"day": "Sat", "type": "day", "start": "09:00", "end": "17:00", "headcount": 2, "roles": {"lead": 1}},
        ],
        "people": [
            {"name": "Ana", "max_hours": 40},
            {"name": "Ben", "max_hours": 40},
            {"name": "Cleo", "max_hours": 40, "roles": ["lead"], "blocked": [_block("Sat", "08:00", "12:00")]},
        ],
    }
    report = explain(problem_from(cfg), time_limit=5)
    assert [(i.shift_id, i.role) for i in report.issues] == [("Sat-day", "lead")]
    assert report.issues[0].headline == "Sat day needs 1 person with role 'lead'; nobody is available."


def test_feasible_config_says_so(example_problem):
    assert explain(example_problem, time_limit=5).feasible
