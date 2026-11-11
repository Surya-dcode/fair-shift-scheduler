from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from fairshift import Problem, load_config, parse_config, solve

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"


def problem_from(data: dict) -> Problem:
    return parse_config(yaml.safe_dump(data, sort_keys=False))


def balanced_config(people: int = 4, max_hours: float = 40) -> dict:
    """Identical people, an early and an overnight shift each day."""
    days = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    return {
        "name": "Balanced",
        "rules": {"min_rest_hours": 8, "no_consecutive_overnights": True, "max_shifts_per_day": 1},
        "shifts": [
            {"days": days, "type": "early", "start": "07:00", "end": "15:00", "headcount": 1},
            {"days": days, "type": "overnight", "start": "23:00", "end": "07:00", "headcount": 1},
        ],
        "people": [{"name": n, "max_hours": max_hours} for n in ["Ada", "Bo", "Cy", "Di", "Ed", "Flo"][:people]],
    }


@pytest.fixture(scope="session")
def example_problem() -> Problem:
    return load_config(EXAMPLES / "observatory_week.yaml")


@pytest.fixture(scope="session")
def example_result(example_problem):
    result = solve(example_problem, time_limit=5, seed=0, workers=1)
    assert result.found, result.status
    return result
