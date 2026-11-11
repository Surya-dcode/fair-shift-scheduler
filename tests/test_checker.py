"""The checker must catch broken rules, or passing it would mean nothing."""

from __future__ import annotations

from fairshift import check_schedule

from .conftest import problem_from

DAYS = ["Mon", "Tue"]


def small():
    return problem_from(
        {
            "rules": {"min_rest_hours": 10, "max_overnights_per_week": 1, "max_shifts_per_day": 1},
            "shifts": [
                {"days": DAYS, "type": "evening", "start": "15:00", "end": "23:00"},
                {"days": DAYS, "type": "overnight", "start": "23:00", "end": "07:00"},
                {"day": "Mon", "type": "late", "start": "20:00", "end": "23:30", "roles": {"lead": 1}},
            ],
            "people": [
                {"name": "Ana", "max_hours": 16, "roles": ["lead"]},
                {"name": "Ben", "max_hours": 40, "blocked": [{"day": "Tue", "start": "16:00", "end": "17:00"}]},
            ],
        }
    )


def test_valid_schedule_passes():
    p = small()
    ok = {
        "Mon-evening": ["Ben"],
        "Mon-late": ["Ana"],
        "Mon-overnight": [],
        "Tue-evening": [],
        "Tue-overnight": ["Ana"],
    }
    # Only the two empty shifts are reported.
    assert check_schedule(p, ok) == [
        "coverage: Mon overnight has 0 people, needs exactly 1",
        "coverage: Tue evening has 0 people, needs exactly 1",
    ]


def test_checker_catches_each_rule():
    p = small()
    bad = {
        "Mon-evening": ["Ana", "Ben"],
        "Mon-late": ["Ben"],
        "Mon-overnight": ["Ana"],
        "Tue-evening": ["Ben"],
        "Tue-overnight": ["Ana"],
    }
    text = "\n".join(check_schedule(p, bad))
    assert "coverage: Mon evening has 2 people, needs exactly 1" in text
    assert "roles: Mon late has 0 with role 'lead'" in text
    assert "availability: Ben works Tue evening but is blocked" in text
    assert "overlap: Ben works Mon evening and Mon late" in text
    assert "rest: Ana has 0 h between Mon evening and Mon overnight" in text
    assert "overnights: Ana works overnights on consecutive nights" in text
    assert "overnights: Ana works 2 overnights, the limit is 1" in text
    assert "per day: Ben works 2 shifts starting on day 0" in text
    assert "max hours: Ana works 24 h, the limit is 16 h" in text
