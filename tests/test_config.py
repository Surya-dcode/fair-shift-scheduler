from __future__ import annotations

import pytest

from fairshift import ConfigError, parse_config
from fairshift.config import MINUTES_PER_DAY

from .conftest import problem_from

BASE_SHIFT = {"day": "Mon", "type": "early", "start": "07:00", "end": "13:00"}
BASE_PERSON = {"name": "Ana", "max_hours": 20}


def errors_for(data: dict) -> list[str]:
    with pytest.raises(ConfigError) as info:
        problem_from(data)
    return info.value.messages


def test_example_loads(example_problem):
    p = example_problem
    assert len(p.people) == 12
    assert len(p.shifts) == 21
    assert p.shift_types == ["early", "evening", "overnight"]
    tue_night = p.shift("Tue-overnight")
    assert tue_night.label == "Tue overnight"
    assert tue_night.duration == 8 * 60
    assert dict(tue_night.roles) == {"senior": 1}


def test_unquoted_times_are_read_as_clock_times():
    text = """
shifts:
  - {day: Mon, type: overnight, start: 23:00, end: 7:00}
people:
  - {name: Ana, max_hours: 20}
"""
    shift = parse_config(text).shifts[0]
    assert shift.start == 23 * 60
    assert shift.end == MINUTES_PER_DAY + 7 * 60


def test_days_list_expands_to_one_shift_per_day():
    p = problem_from({"shifts": [{**BASE_SHIFT, "day": None, "days": ["Mon", "wednesday"]}], "people": [BASE_PERSON]})
    assert [s.id for s in p.shifts] == ["Mon-early", "Wed-early"]


def test_dated_shifts_get_dated_labels_and_weekly_blocks_apply():
    p = problem_from(
        {
            "shifts": [{"date": "2026-03-03", "type": "early", "start": "07:00", "end": "13:00"}],
            "people": [{**BASE_PERSON, "blocked": [{"day": "Tue", "start": "08:00", "end": "09:00"}]}],
        }
    )
    shift = p.shifts[0]
    assert shift.label == "Tue Mar 3 early"
    assert p.people[0].availability_reason(shift).startswith("blocked")


def test_negative_max_hours_names_the_person_and_field():
    msgs = errors_for({"shifts": [BASE_SHIFT], "people": [{"name": "Ana", "max_hours": -5}]})
    assert msgs == ["people[0] (Ana).max_hours: Input should be greater than 0"]


def test_bad_time_is_readable():
    msgs = errors_for({"shifts": [{**BASE_SHIFT, "start": "25:00"}], "people": [BASE_PERSON]})
    assert msgs == ["shifts[0].start: '25:00' is not a valid time (use HH:MM, for example \"07:30\")"]


def test_unknown_day_is_readable():
    msgs = errors_for({"shifts": [{**BASE_SHIFT, "day": "Funday"}], "people": [BASE_PERSON]})
    assert msgs == ["shifts[0].day: 'Funday' is not a day name (use Mon, Tue, ... Sun)"]


def test_misspelled_field_is_flagged():
    msgs = errors_for({"shifts": [BASE_SHIFT], "people": [{"name": "Ana", "max_hour": 20}]})
    assert "people[0] (Ana).max_hour: unknown field (check the spelling)" in msgs
    assert "people[0] (Ana).max_hours: this field is required" in msgs


def test_duplicate_names_and_ids():
    msgs = errors_for({"shifts": [BASE_SHIFT, BASE_SHIFT], "people": [BASE_PERSON, BASE_PERSON]})
    assert any("duplicate name 'Ana'" in m for m in msgs)
    assert any("shift id 'Mon-early' is used twice" in m for m in msgs)


def test_role_minimums_cannot_exceed_headcount():
    msgs = errors_for({"shifts": [{**BASE_SHIFT, "headcount": 1, "roles": {"lead": 2}}], "people": [BASE_PERSON]})
    assert msgs == ["shifts[0]: role minimums add up to more than the headcount (1)"]


def test_day_and_date_cannot_be_mixed():
    shifts = [BASE_SHIFT, {"date": "2026-03-03", "type": "day", "start": "09:00", "end": "17:00"}]
    msgs = errors_for({"shifts": shifts, "people": [BASE_PERSON]})
    assert any("not a mix" in m for m in msgs)


def test_min_above_max_hours():
    msgs = errors_for({"shifts": [BASE_SHIFT], "people": [{**BASE_PERSON, "min_hours": 30}]})
    assert msgs == ["people[0] (Ana): min_hours (30) is more than max_hours (20)"]


def test_yaml_syntax_error_reports_the_line():
    with pytest.raises(ConfigError) as info:
        parse_config("people:\n  - name: Ana\n   max_hours: 3\n")
    assert "YAML syntax error at line 3" in info.value.messages[0]


def test_missing_sections():
    with pytest.raises(ConfigError) as info:
        parse_config("people: []\n")
    msgs = info.value.messages
    assert any(m.startswith("people:") for m in msgs)
    assert "shifts: this field is required" in msgs


def test_warns_about_roles_nobody_has():
    p = problem_from({"shifts": [{**BASE_SHIFT, "roles": {"lead": 1}}], "people": [BASE_PERSON]})
    assert p.warnings == ["Mon early: needs role 'lead', which nobody has"]
